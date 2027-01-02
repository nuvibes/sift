# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import math
import ssl
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from sift.kernel.access import Viewer
from sift.kernel.log import get_logger
from sift.slices.swap import lock
from sift.slices.swap.frames import Chunk as Chunk
from sift.slices.swap.frames import Conn as Conn
from sift.slices.swap.frames import ProtocolError as ProtocolError
from sift.slices.swap.handshake import (
    CUT_STREAMS_LOST,
    DISK_FULL,
    LOST,
    NOT_REACHED,
    NOT_TAKEN,
    REASON_DONE,
    REDIAL_LIMIT,
    REDIAL_PAUSE_FIRST,
    REDIAL_PAUSE_MOST,
    TRIED,
    TUNNEL_DOWN,
    USED,
    WRONG_DEVICE,
    GuestJoining,
    Joined,
    OtherVersion,
)
from sift.slices.swap.live import Ladder, _Live
from sift.slices.swap.models import Chosen
from sift.slices.swap.receiving import _Receiving
from sift.slices.swap.sending import _Sending
from sift.slices.swap.token import Token, mint
from sift.slices.swap.transfer import DiskFull

if TYPE_CHECKING:
    from sift.slices.swap.session import SwapSessions

log = get_logger(__name__)


class GuestSession(_Receiving, _Live):
    role = "guest"

    def __init__(
        self,
        owner: SwapSessions,
        session_id: str,
        token: Token,
        *,
        route: str,
        dest_folder_id: str | None,
    ) -> None:
        super().__init__(owner, session_id, token.secret)
        self._start_receiving(dest_folder_id)
        self.token = token
        self.address = token.address
        self.port = token.port
        self.route = route
        self.proxy: str | None = None
        self.sends_only = False
        self.host_session: str | None = None
        self.ladder = Ladder()
        self.streams: dict[int, asyncio.Task[Any]] = {}
        self.back_ladder = Ladder()
        self.back_streams: dict[int, asyncio.Task[Any]] = {}
        self.nudged = asyncio.Event()
        self._pasted = False
        self.token_missed = False
        self._asked_at: int | None = None
        self.switched_on = False
        self._drove = False
        self._joining_tls = lock.client_context(token.secret, lock.JOIN)
        self._session_tls: ssl.SSLContext | None = None

    def sending_half(self) -> _BackSending | None:
        return self.other_way if isinstance(self.other_way, _BackSending) else None

    def receiving_half(self) -> _Receiving | None:
        return None if self.sends_only else self

    async def on_message(self, frame: Mapping[str, Any]) -> None:
        if "moved" in frame and isinstance(frame["moved"], dict):
            moved = frame["moved"]
            try:
                checked = mint(
                    str(moved.get("address")),
                    int(moved.get("port", 0)),
                    self.token.host_device,
                    self.owner.now(),
                    secret=self.secret,
                )
            except (TypeError, ValueError, OverflowError):
                log.info("swap.lie", swap=self.short_id, what="moved")
                return
            if checked.address != self.token.address:
                log.info("swap.lie", swap=self.short_id, what="moved")
                return
            self.address, self.port = checked.address, checked.port
            return
        await super().on_message(frame)

    @property
    def expires(self) -> int:
        return self.token.expires

    def try_now(self) -> bool:
        if self.cut_at is None or self.ended.is_set():
            return False
        self.nudged.set()
        return True

    def join_again(self, token: Token) -> None:
        self.token = token
        self.address, self.port = token.address, token.port
        self._pasted = self.cut_at is not None
        self.nudged.set()

    def streaming(self) -> list[asyncio.Task[Any]]:
        return [*self.streams.values(), *self.back_streams.values()]

    async def on_cut(self) -> None:
        self.spawn(self.dial_again(), "redial")

    async def dial_again(self) -> None:
        loop = asyncio.get_running_loop()
        failed = 0
        asking = False
        while self.cut_at is not None and not self.ended.is_set():
            self.nudged.clear()
            pasted, self._pasted = self._pasted, False
            self.token_missed = False
            self.retry_at = None if asking else self.owner.now()
            began = loop.time()
            try:
                await self._rejoin()
                self._pasted = False
                return
            except (
                asyncio.IncompleteReadError,
                ConnectionError,
                OSError,
                ProtocolError,
                TimeoutError,
                lock.LockFailed,
            ) as error:
                failed += 1
                self.token_missed = pasted and isinstance(error, lock.LockFailed)
                log.info(
                    "swap.rejoin_failed",
                    swap=self.short_id,
                    dials=failed,
                    error=type(error).__name__,
                    why=str(error) if isinstance(error, lock.LockFailed) else None,
                )
            asking = self.owner.clock() - self.cut_clock >= self.owner.rejoin_after
            if asking and self._asked_at != self.cut_at:
                self._asked_at = self.cut_at
                await self.owner.store.said(self.id, "swap_waiting")
            if asking and self.words.finishing:
                await self.end(REASON_DONE, tell=False)
                return
            if self.token_missed:
                self.retry_at = None
                log.info("swap.rejoin_given_up", swap=self.short_id, dials=failed)
                await self.nudged.wait()
                failed = 0
                continue
            gap = redial_gap(failed, self.owner.retry_seconds, self.owner.redial_gap_most)
            left = max(0.0, began + gap - loop.time())
            if not asking:
                waited = self.owner.clock() - self.cut_clock
                left = min(left, max(0.0, self.owner.rejoin_after - waited))
            self.retry_at = None if asking else self.owner.now() + math.ceil(left)
            try:
                await asyncio.wait_for(self.nudged.wait(), left)
            except TimeoutError:
                continue
            failed = 0

    async def _rejoin(self) -> None:
        conn = await self._dial()
        try:
            said: dict[str, str | int | None] = {"control": self.host_session}
            if self.code_matched.done():
                said["matched"] = 1
            await conn.send(said)
            frame = await conn.read(self.owner.hello_wait)
        except BaseException:
            conn.close()
            raise
        if isinstance(frame, Chunk):
            conn.close()
            raise ProtocolError("a chunk for a hello")
        if frame.get("joined") != self.host_session:
            conn.close()
            log.info("swap.rejoin_refused", swap=self.short_id)
            await self.end(LOST, tell=False)
            return
        await self.resume(conn)
        self.spawn(self.listen(conn), "listen")
        await self.say_again(conn)
        self._reopen_streams()

    def _reopen_streams(self) -> None:
        if self.transferring and not self.received_all:
            for number in range(self.ladder.streams):
                running = self.streams.get(number)
                if running is None or running.done():  # pragma: no branch
                    self._open_stream(number)
        sending = self.sending_half()
        if sending is not None and sending.transferring and not sending.resolved:
            for number in range(self.back_ladder.streams):
                running = self.back_streams.get(number)
                if running is None or running.done():  # pragma: no branch
                    self._open_stream(number, back=True)

    async def drive(self) -> None:
        self._drove = True
        try:
            async with self.owner.egress.through(self.route) as proxy:
                if proxy is None:
                    log.info("swap.no_tunnel", swap=self.short_id)
                    await self.end(TUNNEL_DOWN, tell=False)
                    return
                self.proxy = proxy
                await self._drive()
                await self.words.over.wait()
        finally:
            await asyncio.shield(self._switch_off())

    async def _switch_off(self) -> None:
        switched_on, self.switched_on = self.switched_on, False
        await self.owner.switch_off(self.route, switched_on)

    async def _dial(self, *, joining: bool = False) -> Conn:
        context = self._joining_tls if joining else self._session_tls
        if context is None:  # pragma: no cover
            raise lock.LockFailed("the session has no key yet")
        reader, writer = await lock.dial(self.address, self.port, self.proxy, context)
        return Conn(reader, writer, small=joining or not self.code_matched.done())

    async def _says(self) -> dict[str, str | int]:
        model = await self.owner.face_model()
        return {
            "striped": 1,
            "both": 1,
            "songs": 1,
            "once": 1,
            "counts": 1,
            **({"model": model} if model else {}),
        }

    async def _join(self) -> Joined | None:
        device = self.device
        if device is None:  # pragma: no cover
            return None
        try:
            conn = await self._dial(joining=True)
        except lock.KeyRefused:
            log.info("swap.token_not_taken", swap=self.short_id)
            await self.end(NOT_TAKEN, tell=False)
            return None
        except lock.LockFailed as error:
            log.info("swap.could_not_reach", swap=self.short_id, why=str(error))
            mine = isinstance(error, lock.ProxyFailed)
            await self.end(TUNNEL_DOWN if mine else NOT_REACHED, tell=False)
            return None
        try:
            joining = GuestJoining(device, self.secret, await self._says())
            await conn.send(joining.opening())
            answer = await conn.read(self.owner.hello_wait)
            if isinstance(answer, Chunk):
                raise ProtocolError("a chunk in the joining exchange")
            if answer.get("refused") in (USED, TRIED):
                log.info("swap.token_used", swap=self.short_id, why=answer.get("refused"))
                await self.end(str(answer["refused"]), tell=False)
                return None
            reveal = joining.reveal(answer)
            if joining.host_device != self.token.host_device:
                log.info("swap.lie", swap=self.short_id, what="host device")
                await self.end(WRONG_DEVICE, tell=False)
                return None
            await conn.send(reveal)
            return await self._finished(joining, await conn.read(self.owner.hello_wait))
        except OtherVersion as other:
            log.info("swap.other_version", swap=self.short_id, theirs=other.theirs)
            await self.end(other.reason, tell=False)
            return None
        except (asyncio.IncompleteReadError, ConnectionError, OSError, ProtocolError, TimeoutError):
            await self.end(LOST, tell=False)
            return None
        finally:
            conn.close()

    async def _finished(
        self, joining: GuestJoining, final: Chunk | dict[str, Any]
    ) -> Joined | None:
        if isinstance(final, Chunk):
            raise ProtocolError("a chunk in the joining exchange")
        if final.get("refused") == NOT_TAKEN:
            log.info("swap.token_not_taken", swap=self.short_id)
            await self.end(NOT_TAKEN, tell=False)
            return None
        return joining.finish(final)

    async def _ask_for_control(self, within: float) -> Conn | None:
        conn = await self._dial()
        try:
            await conn.send({"control": self.host_session})
            frame = await conn.read(within)
            if isinstance(frame, Chunk) or "joined" not in frame:
                raise ProtocolError("a control not answered")
        except BaseException:
            conn.close()
            raise
        if frame["joined"] != self.host_session:
            conn.close()
            return None
        return conn

    async def _first_control(self) -> Conn | None:
        clock = asyncio.get_running_loop().time
        deadline = clock() + self.owner.hello_wait
        failures = 0
        while not self.ended.is_set() and (left := deadline - clock()) > 0:
            try:
                return await self._ask_for_control(min(left, lock.HANDSHAKE_SECONDS))
            except (
                asyncio.IncompleteReadError,
                ConnectionError,
                OSError,
                ProtocolError,
                TimeoutError,
                lock.LockFailed,
            ) as error:
                failures += 1
                log.info("swap.control_failed", swap=self.short_id, error=type(error).__name__)
            await self.owner.sleep(redial_pause(failures))
        return None

    async def _drive(self) -> None:
        joined = await self._join()
        if joined is None:
            return
        peer = joined.peer
        self.host_session = peer.session
        self.session_key = joined.key
        self._session_tls = lock.client_context(joined.key, lock.SESSION)
        conn = await self._first_control()
        if conn is None:
            await self.end(LOST, tell=False)
            return
        if self.ended.is_set():
            await self.say_the_end(conn)
            conn.close()
            return
        self.control = conn
        if peer.both or peer.receive:
            back = _BackSending(self)
            back.peer_striped = peer.striped
            back.peer_model = peer.model
            back.peer_songs = peer.songs
            back.peer_once = peer.once
            back.peer_counts = peer.counts
            self.other_way = back
            self.sends_only = peer.receive
            await self.owner.store.set_two_way(self.id, only="send" if peer.receive else None)
        self.spawn(self.listen(conn), "listen")
        await self.became_connected(peer.device, conn)
        if self.ended.is_set():
            return
        self.code = joined.code
        await self._carry_files()

    async def _carry_files(self) -> None:
        sending = self.sending_half()
        if sending is None:
            if await self.take_and_receive():
                await self.words.finish()
            return
        if self.sends_only:
            if await sending.match_then_send():
                await self.words.finish()
            return
        if await self.both_ways(sending.match_then_send(), self.take_and_receive()):
            await self.words.finish()

    def _receiving_started(self) -> None:
        for number in range(self.ladder.streams):
            self._open_stream(number)

    def _open_stream(self, number: int, *, back: bool = False) -> None:
        if back:
            self.back_streams[number] = self.spawn(self.stream(number, back=True), f"back{number}")
        else:
            self.streams[number] = self.spawn(self.stream(number), f"stream{number}")

    async def on_window(self) -> None:
        if self.transferring:
            wanted = self.ladder.window(self.rate_bps or 0)
            for number in range(len(self.streams), wanted):
                if not self.received_all:
                    self._open_stream(number)
        sending = self.sending_half()
        if sending is not None and sending.transferring:
            wanted = self.back_ladder.window(sending.rate_bps or 0)
            for number in range(len(self.back_streams), wanted):
                if not sending.resolved:
                    self._open_stream(number, back=True)

    async def stream(self, number: int, *, back: bool = False) -> None:
        sending = self.sending_half() if back else None
        failures = 0
        while not self.ended.is_set() and self._carrying(sending) and self.cut_at is None:
            try:
                conn = await self._dial()
            except lock.LockFailed as error:
                failures += 1
                if failures >= REDIAL_LIMIT:
                    log.info("swap.streams_lost", swap=self.short_id, error=type(error).__name__)
                    await self.cut(CUT_STREAMS_LOST, error)
                    return
                await self.owner.sleep(redial_pause(failures))
                continue
            self.conns.add(conn)
            task = self._counted_task(sending)

            def delivered() -> None:
                nonlocal failures
                failures = 0

            try:
                if await self._carry(conn, number, sending, delivered):
                    return
            except DiskFull:
                log.info("swap.disk_full", swap=self.short_id)
                await self.end(DISK_FULL)
                return
            except (
                asyncio.IncompleteReadError,
                ConnectionError,
                OSError,
                ProtocolError,
                TimeoutError,
            ) as error:
                failures += 1
                if failures >= REDIAL_LIMIT:
                    log.info("swap.streams_lost", swap=self.short_id, error=type(error).__name__)
                    await self.cut(CUT_STREAMS_LOST, error)
                    return
            finally:
                self._let_go(conn, sending, task)
            if failures:
                await self.owner.sleep(redial_pause(failures))

    def _carrying(self, sending: _BackSending | None) -> bool:
        if sending is not None:
            return not sending.resolved
        return not self.received_all

    def _counted_task(self, sending: _BackSending | None) -> asyncio.Task[Any] | None:
        task = asyncio.current_task()
        if sending is not None and task is not None:
            sending.stream_tasks.add(task)
        return task

    async def _carry(
        self,
        conn: Conn,
        number: int,
        sending: _BackSending | None,
        delivered: Callable[[], None],
    ) -> bool:
        if sending is not None:
            await conn.send({"stream": number, "session": self.host_session, "send": 1})
            await sending.serve(conn, delivered=delivered)
            return True
        else:
            await conn.send({"stream": number, "session": self.host_session})
            return await self.receive(conn, delivered=delivered)

    def _let_go(
        self, conn: Conn, sending: _BackSending | None, task: asyncio.Task[Any] | None
    ) -> None:
        conn.close()
        self.conns.discard(conn)
        if sending is not None and task is not None:
            sending.stream_tasks.discard(task)

    async def teardown(self) -> None:
        await super().teardown()
        sending = self.sending_half()
        if sending is not None:
            await sending.let_go_of_everything()
        if not self._drove:
            await self._switch_off()


def redial_gap(failures: int, first: float, most: float) -> float:
    return min(most, first * (1 << min(max(0, failures - 1), 16)))


def redial_pause(failures: int) -> float:
    return min(REDIAL_PAUSE_MOST, REDIAL_PAUSE_FIRST * (1 << max(0, failures - 1)))


class _BackSending(_Sending):
    back = True

    def __init__(self, live: GuestSession) -> None:
        self.live = live
        self.guest = live
        self._start_figures()
        self._start_sending(viewer=None, chosen=(), share_boxes=True)
        self.code_matched: asyncio.Future[None] = asyncio.get_running_loop().create_future()

    def choose(self, viewer: Viewer, chosen: Sequence[Chosen], share_boxes: bool) -> None:
        if self.code_matched.done():
            return
        self.viewer = viewer
        self.chosen = list(chosen)
        self.share_boxes = share_boxes
        self.live.settle(self.code_matched, None)

    async def match_then_send(self) -> bool:
        live = self.live
        if not await live.until(self.code_matched) or not await live.until(live.peer_matched):
            return False
        return await self.offer_and_send()

    def _sending_started(self) -> None:
        if not self.wanted:
            return
        for number in range(self.guest.back_ladder.streams):
            self.guest._open_stream(number, back=True)
