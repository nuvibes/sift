# SPDX-License-Identifier: AGPL-3.0-or-later
"""The guest's side of a swap, and its own files going to the host in a swap both ways.

## The streams

Throughput through a tunnel is bound per CONNECTION: each stream by its own send window across the
tunnel's round trip, and the line only by the sum. So the guest opens eight, and every window adds
one more while the trend of the last few windows holds up, to thirty-two (`Ladder`). The rate of
each window is written to the row; the screen's estimate reads the session's pace over its last
minute (`pace_bps`), never an assumption about the line.
"""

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
    """The guest's side: the dial through its own tunnel, the hello, the diff, the receiving, and
    in a swap that sends and receives, this side's files sent (`other_way`)."""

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
        #: Where the next connection dials: the token's, until the host says its port moved.
        self.address = token.address
        self.port = token.port
        self.route = route
        self.proxy: str | None = None
        #: The host only receives (`Peer.receive`): this side only sends, and takes no offer.
        self.sends_only = False
        self.host_session: str | None = None
        self.ladder = Ladder()
        self.streams: dict[int, asyncio.Task[Any]] = {}
        #: In a swap that sends and receives, the streams carrying this side's files to the host,
        #: and their own ladder: they go up this side's upload, not down its download.
        self.back_ladder = Ladder()
        self.back_streams: dict[int, asyncio.Task[Any]] = {}
        #: Set by a Join with this session's token while it is cut off: dial again now.
        self.nudged = asyncio.Event()
        #: A token pasted while cut off and not dialled yet, and whether the last one pasted
        #: reached nothing, which the screen says until the next dial.
        self._pasted = False
        self.token_missed = False
        #: The cut History was last told is waiting for a token.
        self._asked_at: int | None = None
        #: Whether joining turned this side's tunnel on, to be turned off again at the end, and
        #: whether the drive has started (it holds the tunnel, so it turns it off once let go).
        self.switched_on = False
        self._drove = False
        #: The two TLS contexts this session dials with: the joining one, made once here, and
        #: the session's, made once the joining exchange gives its key.
        self._joining_tls = lock.client_context(token.secret, lock.JOIN)
        self._session_tls: ssl.SSLContext | None = None

    def sending_half(self) -> _BackSending | None:
        return self.other_way if isinstance(self.other_way, _BackSending) else None

    def receiving_half(self) -> _Receiving | None:
        return None if self.sends_only else self

    async def on_message(self, frame: Mapping[str, Any]) -> None:
        if "moved" in frame and isinstance(frame["moved"], dict):
            # The host's provider moved its public port, on the address the token names: a
            # peer cannot use this to send the guest's dials anywhere else.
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
        """Try now: dial again immediately, while cut off, given up included. False when it is
        not cut off."""
        if self.cut_at is None or self.ended.is_set():
            return False
        self.nudged.set()
        return True

    def join_again(self, token: Token) -> None:
        """A Join with this session's own token: where the host is now (a token remade after
        its port moved names the new one), and a dial immediately if the session is cut off."""
        self.token = token
        self.address, self.port = token.address, token.port
        self._pasted = self.cut_at is not None
        self.nudged.set()

    def streaming(self) -> list[asyncio.Task[Any]]:
        return [*self.streams.values(), *self.back_streams.values()]

    async def on_cut(self) -> None:
        self.spawn(self.dial_again(), "redial")

    async def dial_again(self) -> None:
        """Dial the host again while cut off, for as long as the session waits: after
        `RETRY_SECONDS`, then twice as long after each failure up to `REDIAL_GAP_MOST`, and
        immediately on a Join or Try now. `REJOIN_AFTER_SECONDS` after the cut `retry_at` goes to
        None, which the screen reads as asking for the host's new token, and the dials go on. A
        pasted token that did not lock is the one thing that stops them, until the next Join.
        The pace runs from each dial's start, so a dial that waits out its limit costs no extra."""
        loop = asyncio.get_running_loop()
        failed = 0
        asking = False
        while self.cut_at is not None and not self.ended.is_set():
            self.nudged.clear()
            pasted, self._pasted = self._pasted, False
            self.token_missed = False
            # Asking for a token already: a dial under way does not take the question back.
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
                # Any other failure came after the lock: the token did reach the other Sift.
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
                # A dial when the wait for the host is over, so the question is asked then and
                # not a whole gap later.
                waited = self.owner.clock() - self.cut_clock
                left = min(left, max(0.0, self.owner.rejoin_after - waited))
            self.retry_at = None if asking else self.owner.now() + math.ceil(left)
            try:
                await asyncio.wait_for(self.nudged.wait(), left)
            except TimeoutError:
                continue
            # A person asked: the gaps start again.
            failed = 0

    async def _rejoin(self) -> None:
        """One dial back into the same session, returning once it is settled either way: joined
        again, or the host no longer has it. A dial that fails raises, to be tried again."""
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
            # The host has let the session go (it ended there, or restarted), or the code was not
            # compared on both sides before the cut: nothing to join.
            conn.close()
            log.info("swap.rejoin_refused", swap=self.short_id)
            await self.end(LOST, tell=False)
            return
        await self.resume(conn)
        self.spawn(self.listen(conn), "listen")
        # The answer may never have reached the host; it takes the first it hears. So with this
        # side's offer and its done, in a swap that sends and receives.
        await self.say_again(conn)
        self._reopen_streams()

    def _reopen_streams(self) -> None:
        """Dial again every stream a cut stopped, in each direction still carrying files."""
        if self.transferring and not self.received_all:
            for number in range(self.ladder.streams):
                running = self.streams.get(number)
                if running is None or running.done():  # pragma: no branch (a cut stopped them all)
                    self._open_stream(number)
        sending = self.sending_half()
        if sending is not None and sending.transferring and not sending.resolved:
            for number in range(self.back_ladder.streams):
                running = self.back_streams.get(number)
                if running is None or running.done():  # pragma: no branch (a cut stopped them all)
                    self._open_stream(number, back=True)

    async def drive(self) -> None:
        self._drove = True
        try:
            async with self.owner.egress.through(self.route) as proxy:
                if proxy is None:
                    # Direct is refused for a swap: the guest's own address would be the one
                    # dialling.
                    log.info("swap.no_tunnel", swap=self.short_id)
                    await self.end(TUNNEL_DOWN, tell=False)
                    return
                self.proxy = proxy
                await self._drive()
                await self.words.over.wait()
        finally:
            # Only once the tunnel is let go: turning it off waits for whatever holds it.
            await asyncio.shield(self._switch_off())

    async def _switch_off(self) -> None:
        switched_on, self.switched_on = self.switched_on, False
        await self.owner.switch_off(self.route, switched_on)

    async def _dial(self, *, joining: bool = False) -> Conn:
        """A connection to the host: the joining one under the token's secret, any other under the
        session's key. Small until this side has said the code matches."""
        context = self._joining_tls if joining else self._session_tls
        if context is None:  # pragma: no cover (made by the joining exchange before any other)
            raise lock.LockFailed("the session has no key yet")
        reader, writer = await lock.dial(self.address, self.port, self.proxy, context)
        return Conn(reader, writer, small=joining or not self.code_matched.done())

    async def _says(self) -> dict[str, str | int]:
        """What this side says of itself: everything this Sift can take, and its face model."""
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
        """The joining exchange (`handshake.py`) on a connection of its own, then closed. None
        once the session has ended for a reason it found."""
        device = self.device
        if device is None:  # pragma: no cover (attached before drive)
            return None
        try:
            conn = await self._dial(joining=True)
        except lock.KeyRefused:
            # The host answered and turned the token's key down: the token of a swap it has
            # ended, or of another one. Read from the failed lock alone.
            log.info("swap.token_not_taken", swap=self.short_id)
            await self.end(NOT_TAKEN, tell=False)
            return None
        except lock.LockFailed as error:
            # The reason is the whole of what a person can act on: a port nobody could reach, a
            # tunnel that would not carry the connection, or a lock that failed on the way in.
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
                # The token named one device and another answered with its key. Nothing is said.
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
        """The host's last frame of the joining exchange. Raises `ProtocolError`."""
        if isinstance(final, Chunk):
            raise ProtocolError("a chunk in the joining exchange")
        if final.get("refused") == NOT_TAKEN:
            # A swap for another device: the token is not this one's to take.
            log.info("swap.token_not_taken", swap=self.short_id)
            await self.end(NOT_TAKEN, tell=False)
            return None
        return joining.finish(final)

    async def _drive(self) -> None:
        joined = await self._join()
        if joined is None:
            return
        peer = joined.peer
        self.host_session = peer.session
        self.session_key = joined.key
        self._session_tls = lock.client_context(joined.key, lock.SESSION)
        try:
            conn = await self._dial()
            await conn.send({"control": self.host_session})
            frame = await conn.read(self.owner.hello_wait)
            if isinstance(frame, Chunk) or frame.get("joined") != self.host_session:
                raise ProtocolError("a control not taken")
        except (
            asyncio.IncompleteReadError,
            ConnectionError,
            OSError,
            ProtocolError,
            TimeoutError,
            lock.LockFailed,
        ):
            await self.end(LOST, tell=False)
            return
        self.control = conn
        if peer.both or peer.receive:
            # The host started a swap that sends and receives, or one that only receives: this
            # side offers, once its own They match says what (`SwapSessions.answer_code`).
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
        self.code = joined.code
        await self._carry_files()

    async def _carry_files(self) -> None:
        """Receive, and send too in a swap both ways, ending the session once all is done."""
        sending = self.sending_half()
        if sending is None:
            if await self.take_and_receive():
                await self.words.finish()
            return
        if self.sends_only:
            # The host only receives: it offers nothing, so nothing is waited for from it.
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
        # Each direction's ladder is judged on its own direction's rate, and only while its files
        # move: the two go up two different uploads (see "Both ways").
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

    # --- the streams ---------------------------------------------------------------------------

    async def stream(self, number: int, *, back: bool = False) -> None:
        """One stream: dial, name the session, and receive files until the host has none left;
        or, with `back`, say so in the first frame and send this side's files until none are
        left to send."""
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
                # A connection that moved something worked: the count is of connections that failed
                # IN A ROW, so it starts again here and not only when a stream ends cleanly, which
                # the end's cancel means it never does. Without it, a stream dropping once per file
                # over a long swap would end the whole swap as lost at the fifth drop. A frame alone
                # is not enough: a connection whose first chunk fails would reset it every time.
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
        """This stream's task, counted among the sending half's while it sends."""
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
        """Name the session on this connection and carry files; True once the stream is done."""
        if sending is not None:
            await conn.send({"stream": number, "session": self.host_session, "send": 1})
            # It returns only once it has told the host there is nothing left to send.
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
    """How long a cut-off guest waits between dials, after `failures` in a row."""
    return min(most, first * (1 << min(max(0, failures - 1), 16)))


def redial_pause(failures: int) -> float:
    """How long a stream waits before it dials again, after `failures` in a row."""
    return min(REDIAL_PAUSE_MOST, REDIAL_PAUSE_FIRST * (1 << max(0, failures - 1)))


class _BackSending(_Sending):
    """The guest's files going to the host, in a swap that sends and receives: offered once this
    side's own They match has said what (`choose`), carried up streams this side dials."""

    back = True

    def __init__(self, live: GuestSession) -> None:
        self.live = live
        self.guest = live
        self._start_figures()
        self._start_sending(viewer=None, chosen=(), share_boxes=True)
        #: Settled by this side's They match, with what it offers.
        self.code_matched: asyncio.Future[None] = asyncio.get_running_loop().create_future()

    def choose(self, viewer: Viewer, chosen: Sequence[Chosen], share_boxes: bool) -> None:
        """What this side offers, read as `viewer` with Hidden open, and its release."""
        if self.code_matched.done():
            return
        self.viewer = viewer
        self.chosen = list(chosen)
        self.share_boxes = share_boxes
        self.live.settle(self.code_matched, None)

    async def match_then_send(self) -> bool:
        """THE CODE RELEASES THE OFFER, as the host's: this side's They match, and theirs."""
        live = self.live
        if not await live.until(self.code_matched) or not await live.until(live.peer_matched):
            return False
        return await self.offer_and_send()

    def _sending_started(self) -> None:
        if not self.wanted:
            return
        for number in range(self.guest.back_ladder.streams):
            self.guest._open_stream(number, back=True)
