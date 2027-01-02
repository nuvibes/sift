# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
import time
from collections import deque
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from blake3 import blake3

from sift.kernel.jobs import JobContext
from sift.kernel.log import get_logger
from sift.slices.swap import last_words, receipt, transfer
from sift.slices.swap.added import AddedFacts
from sift.slices.swap.device import (
    Device,
)
from sift.slices.swap.frames import Chunk as Chunk
from sift.slices.swap.frames import Conn as Conn
from sift.slices.swap.frames import ProtocolError as ProtocolError
from sift.slices.swap.handshake import (
    _HEARD,
    _STATE_OF,
    _TELL,
    BUSY_MOST,
    CUT_CONTROL_CLOSED,
    CUT_OFF_NOTE,
    CUT_SEND_FAILED,
    CUT_SILENT,
    ENDED_BY_THEM,
    LOST,
    PACE_WINDOWS,
    REASON_DONE,
    STREAMS_CAP,
    STREAMS_START,
    STREAMS_WITHOUT_A_RISE,
    TREND_HOLDS,
    TREND_RESUMES,
    TREND_RISES,
    TREND_WINDOWS,
    WATCHDOG_SECONDS,
    rejoin_until,
)
from sift.slices.swap.last_words import PARTING_REASONS, LastWords
from sift.slices.swap.models import Diff, Offer
from sift.slices.swap.transfer import Prepared

if TYPE_CHECKING:
    from sift.slices.swap.guest import _BackSending
    from sift.slices.swap.host import _BackReceiving
    from sift.slices.swap.receiving import _Receiving
    from sift.slices.swap.sending import _Sending
    from sift.slices.swap.session import SwapSessions

log = get_logger(__name__)


class Watchdog:
    def __init__(
        self,
        seconds: float = WATCHDOG_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        busy_most: float = BUSY_MOST,
    ) -> None:
        self.seconds = seconds
        self.busy_most = busy_most
        self._clock = clock
        self._last = clock()
        self._moved = self._last
        self._busy: float | None = None

    def heard(self) -> None:
        self._last = self._moved = self._clock()

    def pinged(self) -> None:
        self._last = self._clock()

    def busy(self) -> None:
        self._busy = self._clock()

    def idle(self, seconds: float) -> bool:
        since = self._moved
        if self._busy is not None:
            since = max(since, min(self._busy, self._moved + self.busy_most))
        return self._clock() - since >= seconds

    def silent(self) -> bool:
        return self._clock() - self._last >= self.seconds


@dataclass
class Ladder:
    streams: int = STREAMS_START
    climbing: bool = True
    best: float | None = None
    rates: list[float] = field(default_factory=list)
    flat: int = 0

    def window(self, rate: float) -> int:
        self.rates = [*self.rates, rate][-TREND_WINDOWS:]
        trend = sorted(self.rates)[len(self.rates) // 2]
        if self.best is None:
            self.best = trend
            return self.streams
        rose = trend > 0 and trend >= self.best * (TREND_RISES if self.climbing else TREND_RESUMES)
        if rose:
            self.flat = 0
            self.climbing = True
        if self.climbing and trend >= self.best * TREND_HOLDS:
            if self.streams < STREAMS_CAP:
                self.streams += 1
                self.flat += 0 if rose else 1
            if self.flat >= STREAMS_WITHOUT_A_RISE or self.streams >= STREAMS_CAP:
                self.climbing = False
        self.best = max(self.best, trend)
        return self.streams


def _int_list(value: object, *, below: int) -> list[int]:
    if not isinstance(value, list):
        raise ProtocolError("a list that isn't one")
    out = []
    for one in value:
        if not isinstance(one, int) or isinstance(one, bool) or not 0 <= one < below:
            raise ProtocolError("an index out of range")
        out.append(one)
    return out


def _wanted_indexes(offer: Offer, diff: Diff) -> list[int]:
    by_key = {entry.key: n for n, entry in enumerate(offer.files)}
    out: list[int] = []
    seen: set[int] = set()
    for key in diff.wanted:
        if key not in by_key:
            raise ProtocolError("a diff asking for a file that wasn't offered")
        index = by_key[key]
        if index not in seen:
            seen.add(index)
            out.append(index)
    return out


@dataclass(eq=False)
class _Outgoing:
    index: int
    ready: Prepared
    count: int
    pool: set[int]
    landed: set[int] = field(default_factory=set)
    holders: int = 0
    retries: dict[int, int] = field(default_factory=dict)
    pieces: dict[int, bytes] = field(default_factory=dict)


@dataclass(eq=False)
class _Incoming:
    path: Path
    size: int
    digest: str
    count: int
    missing: set[int]
    attempts: dict[int, int] = field(default_factory=dict)
    checking: bool = False
    dropped: bool = False
    once: bool = False
    recorded: int = 0
    recorded_at: float = 0.0
    recording: asyncio.Lock = field(default_factory=asyncio.Lock)
    writing: asyncio.Lock = field(default_factory=asyncio.Lock)
    record: asyncio.Task[Any] | None = None
    pending: int = 0

    def is_dropped(self) -> bool:
        return self.dropped


_STEP_ORDER = {"waiting": 0, "connected": 1, "offered": 2, "transferring": 3}


class _Figures:
    back = False
    live: _Live

    def _start_figures(self) -> None:
        self.offer: Offer | None = None
        self.wanted: list[int] = []
        self.wanted_bytes = 0
        self.moved_bytes = 0
        self.unsaved_bytes = 0
        self.window_bytes = 0
        self.rate_bps: int | None = None
        self.pace_bps: int | None = None
        self._recent: deque[int] = deque(maxlen=PACE_WINDOWS)
        self._writing: asyncio.Future[Any] | None = None
        self.done_files: set[int] = set()
        self.failed_files: set[int] = set()
        self.transferring = False
        self.first_moved_at: int | None = None
        self.last_moved_at: int | None = None

    @property
    def resolved(self) -> bool:
        return len(self.done_files | self.failed_files) >= len(self.wanted)

    def moved(self, count: int) -> None:
        if count > 0:
            now = self.live.owner.now()
            if self.first_moved_at is None:
                self.first_moved_at = now
            self.last_moved_at = now
        self.moved_bytes += count
        self.unsaved_bytes += count
        self.window_bytes += count

    def roll(self, seconds: float) -> None:
        moved, self.window_bytes = self.window_bytes, 0
        self.rate_bps = int(moved * 8 / seconds)
        self._recent.append(self.rate_bps)
        pace = sum(self._recent) // len(self._recent)
        if pace > 0:
            self.pace_bps = pace

    async def flush(self) -> None:
        if self.unsaved_bytes:
            moved, self.unsaved_bytes = self.unsaved_bytes, 0
            write = asyncio.ensure_future(
                self.live.owner.store.add_sent(self.live.id, sent_bytes=moved, back=self.back)
            )
            self._writing = write
            await asyncio.shield(write)


class _Live(AddedFacts, _Figures):
    role = ""

    def __init__(self, owner: SwapSessions, session_id: str, secret: bytes) -> None:
        loop = asyncio.get_running_loop()
        self.live = self
        self._start_figures()
        self.owner = owner
        self.id = session_id
        self.short_id = session_id[-8:]
        self.cut_clock = 0.0
        self.started_at = owner.now()
        self.secret = secret
        self.job_id: str | None = None
        self.device: Device | None = None
        self.context: JobContext | None = None
        self.attached = asyncio.Event()
        self.code: str | None = None
        self.peer: str | None = None
        self.control: Conn | None = None
        self.ended = asyncio.Event()
        self.finished = asyncio.Event()
        self.reason: str | None = None
        self.watchdog = Watchdog(owner.watchdog_seconds, owner.clock)
        self.armed = False
        self.heard_them = False
        self.torn_down = False
        self.other_way: _BackSending | _BackReceiving | None = None
        self.step = "waiting"
        self._measuring = False
        self.tasks: set[asyncio.Task[Any]] = set()
        self.conns: set[Conn] = set()
        self._ending = asyncio.Lock()
        self.words = LastWords(self)
        self.connected: asyncio.Future[None] = loop.create_future()
        self.code_matched: asyncio.Future[None] = loop.create_future()
        self.peer_matched: asyncio.Future[None] = loop.create_future()
        self.session_key: bytes | None = None
        self.cut_at: int | None = None
        self.resumed = asyncio.Event()
        self._ping: asyncio.Task[Any] | None = None
        self._waiting_out = False
        self.moving_since: int | None = None
        self.cut_offs = 0
        self.retry_at: int | None = None
        self.cut_spans: list[tuple[int, int]] = []

    def spawn(self, work: Awaitable[Any], name: str) -> asyncio.Task[Any]:
        task: asyncio.Task[Any] = asyncio.ensure_future(work)
        task.set_name(f"swap.{name}.{self.short_id}")
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        if self.torn_down:
            task.cancel()
        return task

    async def until(self, future: asyncio.Future[Any]) -> bool:
        ender = asyncio.ensure_future(self.ended.wait())
        try:
            await asyncio.wait({future, ender}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            ender.cancel()
        return future.done() and not future.cancelled() and future.exception() is None

    @staticmethod
    def settle(future: asyncio.Future[Any], value: Any) -> None:
        if not future.done():
            future.set_result(value)

    def attach(self, device: Device, context: JobContext | None) -> None:
        self.device = device
        self.context = context
        self.attached.set()

    @property
    def expires(self) -> int:
        raise NotImplementedError  # pragma: no cover

    @property
    def waits_until(self) -> int:
        if self.cut_at is None:
            return self.expires
        return rejoin_until(
            joined=self.connected.done(),
            started_at=self.started_at,
            cut_at=self.cut_at,
            token_expires=self.expires,
        )

    def flows(self) -> list[_Figures]:
        return [self] if self.other_way is None else [self, self.other_way]

    @property
    def moving(self) -> bool:
        return any(flow.transferring for flow in self.flows())

    def sending_half(self) -> _Sending | None:
        return None  # pragma: no cover

    def receiving_half(self) -> _Receiving | None:
        return None  # pragma: no cover

    async def say(self, note: str) -> None:
        if self.context is not None:
            with contextlib.suppress(Exception):
                await self.context.set_note(note)

    async def advance(self, step: str) -> None:
        if _STEP_ORDER[step] <= _STEP_ORDER[self.step]:
            return
        self.step = step
        await self.owner.store.move(self.id, step)

    def start_measuring(self) -> None:
        if not self._measuring:
            self._measuring = True
            self.moving_since = self.owner.now()
            self.spawn(self.measure(), "measure")

    async def both_ways(self, sending: Awaitable[bool], receiving: Awaitable[bool]) -> bool:
        tasks = [self.spawn(sending, "send"), self.spawn(receiving, "receive")]
        await asyncio.wait(tasks, return_when=asyncio.FIRST_EXCEPTION)
        for task in tasks:
            if task.done() and not task.cancelled():
                error = task.exception()
                if error is not None:
                    raise error
        return all(task.done() and not task.cancelled() and task.result() for task in tasks)

    async def cut(self, why: str, error: BaseException | None = None) -> None:
        if self.ended.is_set() or self.cut_at is not None:
            return
        self.cut_at = self.owner.now()
        self.cut_clock = self.owner.clock()
        self.cut_offs += 1
        self.armed = False
        self.resumed.clear()
        self.retry_at = self.cut_at if self.role == "guest" else None
        # quirk: A write on a closed connection is no error in asyncio, only a warning in its log
        ping, self._ping = self._ping, None
        if ping is not None:
            ping.cancel()
        control, self.control = self.control, None
        if control is not None:
            control.close()
        for conn in list(self.conns):
            conn.close()
        # quirk: A read in asyncio can wait out a TLS shutdown that the other side never answers
        mine = asyncio.current_task()
        for task in self.streaming():
            if task is not mine and not task.done():
                task.cancel()
        await self.owner.store.cut_off(self.id, self.cut_at)
        await self.say(CUT_OFF_NOTE)
        log.info(
            "swap.cut_off",
            swap=self.short_id,
            role=self.role,
            why=why,
            error=None if error is None else type(error).__name__,
            cut_offs=self.cut_offs,
        )
        if not self._waiting_out:
            self._waiting_out = True
            self.spawn(self.wait_out_the_token(), "expiry")
        await self.on_cut()

    async def on_cut(self) -> None: ...

    def streaming(self) -> list[asyncio.Task[Any]]:
        return []  # pragma: no cover

    async def wait_out_the_token(self) -> None:
        while True:
            await asyncio.sleep(
                max(0.0, min(self.owner.retry_seconds, self.waits_until - self.owner.now()))
            )
            if self.cut_at is not None and self.all_across():
                if self.owner.clock() - self.cut_clock >= last_words.DONE_HEARD_SECONDS:
                    await self.end(REASON_DONE, tell=False)
                    return
            elif self.cut_at is not None and self.owner.now() >= self.waits_until:
                log.info("swap.token_ran_out", swap=self.short_id)
                await self.end(LOST, tell=False)
                return

    def all_across(self) -> bool:
        sending, receiving = self.sending_half(), self.receiving_half()
        return (sending is None or (sending.answered and sending.resolved)) and (
            receiving is None or receiving.said_done
        )

    async def no_longer_cut(self) -> None:
        await self.owner.store.rejoined(self.id)
        self.cut_at = None
        self.retry_at = None

    async def resume(self, control: Conn) -> None:
        if self.cut_at is not None:
            self.cut_spans.append((self.cut_at, self.owner.now()))
        await self.no_longer_cut()
        self.control = control
        self.conns.discard(control)
        self.watchdog.heard()
        self.armed = True
        if self._ping is not None:
            self._ping.cancel()
        self._ping = self.spawn(self.ping(control), "ping")
        await self.say(f"Swap with device {self.peer}")
        self.resumed.set()
        log.info("swap.rejoined", swap=self.short_id, role=self.role)

    async def say_again(self, conn: Conn) -> None:
        if self.code_matched.done():
            conn.open_up()
            await conn.send({"matched": 1})
        sending, receiving = self.sending_half(), self.receiving_half()
        if sending is not None and sending.offer is not None and not sending.diff_in.done():
            await conn.send(
                {
                    "offer": sending.offer.as_sent(
                        songs=sending.peer_songs, counts=sending.peer_counts
                    )
                }
            )
        if receiving is not None and receiving.diff is not None:
            await conn.send({"diff": receiving.diff.for_the_other_side().model_dump(mode="json")})
        if receiving is not None and receiving.said_done:
            await conn.send({"done": receiving.done_words()})
        if self.words.finishing:
            await conn.send({"bye": 1})

    async def send_control(self, message: Mapping[str, Any]) -> bool:
        while not self.ended.is_set():
            control = self.control
            if control is None:
                waiter = asyncio.ensure_future(self.resumed.wait())
                try:
                    if not await self.until(waiter):
                        return False
                finally:
                    waiter.cancel()
                continue
            try:
                await control.send(message)
                return True
            except (ConnectionError, OSError) as error:
                if control is self.control:
                    await self.cut(CUT_SEND_FAILED, error)
        return False

    async def end(self, reason: str, *, tell: bool = True) -> None:
        if reason not in _STATE_OF:
            raise ValueError(f"{reason!r} is not a reason a session ends for")
        async with self._ending:
            if self.reason is not None:
                return
            if self.words.finishing:
                reason = REASON_DONE
            self.reason = reason
        if tell and self.control is not None:
            await self.say_the_end(self.control)
        parting = reason in PARTING_REASONS and self.words.can_part()
        self.ended.set()
        try:
            if parting:
                await self.stop_carrying()
            else:
                await self.teardown()
                self.words.over.set()
            await self.add_the_rest()
            if parting:
                await self.words.part()
                await self.teardown()
        finally:
            self.words.over.set()
        await self.write_the_end(reason)

    async def say_the_end(self, conn: Conn) -> None:
        if self.reason in _TELL:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(conn.send({"end": _TELL[self.reason]}), 2.0)

    async def add_the_rest(self) -> None:
        receiving = self.receiving_half()
        if receiving is not None:
            await receiving.record_all()
            try:
                await receiving.land_the_rest()
            except Exception as error:
                log.warning(
                    "swap.land_after_end_failed", swap=self.short_id, error=type(error).__name__
                )

    async def write_the_end(self, reason: str) -> None:
        for flow in self.flows():
            if flow._writing is not None:
                with contextlib.suppress(Exception):
                    await flow._writing
            await flow.flush()
        sending = self.sending_half()
        if sending is not None and sending.answered:
            await self.owner.store.set_sent_files(
                self.id, len(sending.done_files), back=sending.back
            )
        await self.keep_receipt()
        await self.owner.store.end(
            self.id, state=_STATE_OF[reason], reason=reason, now=self.owner.now()
        )
        self.owner.forget(self)
        self.device = None
        self.finished.set()
        other = self.other_way
        if other is None:
            log.info(
                "swap.ended",
                swap=self.short_id,
                role=self.role,
                files=len(self.done_files),
                failed=len(self.failed_files),
                bytes=self.moved_bytes,
                reason=reason,
            )
            return
        log.info(
            "swap.ended",
            swap=self.short_id,
            role=self.role,
            files=len(self.done_files),
            failed=len(self.failed_files),
            bytes=self.moved_bytes,
            back_files=len(other.done_files),
            back_failed=len(other.failed_files),
            back_bytes=other.moved_bytes,
            reason=reason,
        )

    async def keep_receipt(self) -> None:
        try:
            await receipt.keep(
                self.owner.store.database, self.id, receipt.body_of(self), self.owner.now()
            )
        except Exception as error:
            log.warning("swap.receipt_not_kept", swap=self.short_id, error=type(error).__name__)
        sending = self.sending_half()
        if sending is None or sending.offer is None or not sending.done_files:
            return
        sent = [sending.offer.files[index].key for index in sorted(sending.done_files)]
        try:
            await self.owner.sent_whole(self.id, sent)
        except Exception as error:
            log.warning("swap.sent_not_kept", swap=self.short_id, error=type(error).__name__)

    async def teardown(self) -> None:
        self.torn_down = True
        if self.control is not None:
            self.control.close()
        await self._stop()

    async def stop_carrying(self) -> None:
        await self._stop(self.words.listener, self._ping)

    async def _stop(self, *kept: asyncio.Task[Any] | None) -> None:
        for conn in list(self.conns):
            conn.close()
        spared = (asyncio.current_task(), *kept)
        others = [task for task in list(self.tasks) if task not in spared and not task.done()]
        for task in others:
            task.cancel()
        if others:
            await asyncio.wait(others, timeout=5.0)

    async def watch(self) -> None:
        while True:
            await asyncio.sleep(min(0.5, self.watchdog.seconds / 4))
            if self.armed and self.watchdog.silent():
                log.info("swap.silent", swap=self.short_id)
                await self.cut(CUT_SILENT)
                continue
            if self.landing_now():
                self.watchdog.busy()
            if self.cut_at is not None:
                continue
            if self.waiting_on_them() and self.watchdog.idle(self.owner.idle_seconds):
                log.info("swap.idle", swap=self.short_id)
                await self.end(LOST)
                return

    def landing_now(self) -> bool:
        receiving = self.receiving_half()
        return receiving is not None and receiving.all_resolved.done() and not receiving.said_done

    def waiting_on_them(self) -> bool:
        if not self.connected.done() or not self.code_matched.done():
            return False
        receiving = self.receiving_half()
        return receiving is None or receiving.offer is None or receiving.taken.done()

    async def ping(self, control: Conn) -> None:
        while True:
            with contextlib.suppress(Exception):
                await control.send(self.ping_frame())
            await asyncio.sleep(self.owner.ping_seconds)

    async def measure(self) -> None:
        while True:
            await asyncio.sleep(self.owner.rate_window)
            flows = self.flows()
            for flow in flows:
                if flow.transferring:
                    flow.roll(self.owner.rate_window)
                await flow.flush()
            if self.rate_bps is not None:
                await self.owner.store.set_rate(self.id, self.rate_bps)
            wanted = sum(flow.wanted_bytes for flow in flows)
            if self.context is not None and wanted:
                with contextlib.suppress(Exception):
                    await self.context.report_progress(
                        min(0.99, sum(flow.moved_bytes for flow in flows) / wanted)
                    )
            await self.on_window()

    async def on_window(self) -> None: ...

    async def listen(self, conn: Conn) -> None:
        self.words.listener = asyncio.current_task()
        try:
            while True:
                frame = await conn.read()
                if isinstance(frame, Chunk):
                    raise ProtocolError("a chunk on the control connection")
                self.heard_them = True
                if "ping" in frame or "busy" in frame:
                    self._heard_ping(frame)
                    continue
                self.watchdog.heard()
                if "end" in frame:
                    heard = _HEARD.get(str(frame.get("end")), ENDED_BY_THEM)
                    if self.words.can_part():
                        self.words.ended_by_them(heard)
                        continue
                    await self.end(heard, tell=False)
                    return
                if not self.words.hear(frame):
                    await self.on_message(frame)
        except ProtocolError:
            await self.end(LOST)
        except (asyncio.IncompleteReadError, ConnectionError, OSError, TimeoutError) as error:
            if not self.ended.is_set() and not self.closing_is_expected() and conn is self.control:
                await self.cut(CUT_CONTROL_CLOSED, error)

    def _heard_ping(self, frame: Mapping[str, Any]) -> None:
        self.watchdog.pinged()
        if "busy" in frame:
            self.watchdog.busy()
        self.words.known = self.words.known or frame.get("last") == 1
        self.heard_added(frame.get("added"))

    async def on_message(self, frame: Mapping[str, Any]) -> None:
        sending, receiving = self.sending_half(), self.receiving_half()
        if frame.get("matched") == 1:
            self.settle(self.peer_matched, None)
        elif "offer" in frame and isinstance(frame["offer"], dict):
            if receiving is not None:
                self.settle(receiving.offer_in, frame["offer"])
        elif "diff" in frame and isinstance(frame["diff"], dict):
            if sending is not None:
                self.settle(sending.diff_in, frame["diff"])
        elif "done" in frame and sending is not None:
            said = frame["done"] if isinstance(frame["done"], dict) else {}
            self.heard_added(said.get("added", said.get("received")))
            self.settle(sending.done_in, None)

    async def matched_here(self) -> None:
        if self.code_matched.done():
            return
        self.settle(self.code_matched, None)
        if self.control is not None:
            self.control.open_up()
        self.spawn(self.send_control({"matched": 1}), "matched")

    def closing_is_expected(self) -> bool:
        if self.words.bye_in.is_set():
            return True
        sending, receiving = self.sending_half(), self.receiving_half()
        if sending is None:
            return False
        if not sending.done_in.done():
            return False
        return receiving is None or (receiving.said_done and not self.words.known)

    async def became_connected(self, peer: str, control: Conn) -> None:
        self.peer = peer
        self.step = "connected"
        await self.owner.store.move(self.id, "connected", peer_device=peer)
        if self.context is not None:  # pragma: no branch
            with contextlib.suppress(Exception):
                await self.context.set_note(f"Swap with device {peer}")
        if self.ended.is_set():
            return
        self.watchdog.heard()
        self.armed = True
        self.spawn(self.watch(), "watch")
        self._ping = self.spawn(self.ping(control), "ping")
        self.spawn(self._remember_when_matched(peer), "remember")
        self.settle(self.connected, None)

    async def _remember_when_matched(self, peer: str) -> None:
        if not await self.until(self.code_matched) or not await self.until(self.peer_matched):
            return
        try:
            await self.owner.store.remember_partner(peer, self.id, self.owner.now())
        except Exception as error:
            log.warning("swap.partner_not_kept", swap=self.short_id, error=type(error).__name__)

    async def drive(self) -> None:  # pragma: no cover
        raise NotImplementedError


_EMPTY = blake3(b"").hexdigest()


def _looked_at(task: asyncio.Task[Any]) -> None:
    if not task.cancelled():
        task.exception()


_remove = transfer.remove
