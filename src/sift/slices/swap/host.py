# SPDX-License-Identifier: AGPL-3.0-or-later
"""The host's side of a swap, and the guest's files arriving at it in a swap both ways.

## Both ways

A session can carry files both ways: the host presses Start under Send and receive (`two_way`),
and each side then offers, answers and receives. One token, one code, and each side's own They match
releases its own offer, as the host's does in a swap that only sends. The guest's offer is chosen
with the same pickers and built by the same read as the host's (`make_offer`: Hidden open, Do not
swap and kept local honoured), its files made ready by the same look and strip (`prepare`), and the
host answers it on the same offer screen (`assess`, the dedup rule) and lands what it takes through
the same landing a guest's files go through (`land`).

The guest still dials every connection: the host cannot dial a device behind its VPN. A stream says
which way it carries in its first frame. `{"stream", "session"}` carries files to the guest, as it
always has; `{"stream", "session", "send": 1}` carries them to the host, the guest the sender on it
and the host the receiver. The two directions move together, each with its own streams, its own
ladder and its own pace, because they go up two different uploads (the host's and the guest's): a
sum would judge one side's line by the other's, and one direction after the other would leave the
first sender's line idle while the second waited. The estimate is the longer of the two.

On the control connection the words are the same both ways and mean the same from whoever says
them: `offer` is what the sender offers, `diff` is the answer to the other side's offer, and `done`
says everything wanted from the other side has landed. A side ends as done once it has said done
and heard it; a side that only sends, once it has heard it.

Both devices know the shape from the joining exchange (`handshake.py`): the guest says it can send
back (`both`), and the host says the session goes both ways only when it does. A side that speaks
another version of the swap is answered with this one's, and both end saying which needs updating.

## The code, both ways

Each side's They match is said to the other (`{"matched": 1}`), and a side sends its offer only
once both have said it: nothing about either library is named before both people have compared
the code. Until this side's own They match, its connections take one small message at a time.
A connection that has not locked is dropped once `UNLOCKED_CAP` newer ones are waiting.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, cast

from sift.kernel.access import Viewer
from sift.kernel.log import get_logger
from sift.kernel.tunnels import TunnelError
from sift.slices.swap import lock
from sift.slices.swap.frames import Chunk as Chunk
from sift.slices.swap.frames import Conn as Conn
from sift.slices.swap.frames import ProtocolError as ProtocolError
from sift.slices.swap.handshake import (
    CUT_HOSTING_LOST,
    DISK_FULL,
    EXPIRED,
    JOININGS_MOST,
    LOST,
    NOT_TAKEN,
    OTHER_GUEST,
    TRIED,
    UNLOCKED_CAP,
    HostJoining,
    Joined,
    OtherVersion,
    refused_version,
)
from sift.slices.swap.live import _Live
from sift.slices.swap.models import Chosen
from sift.slices.swap.ports import Hosting
from sift.slices.swap.receiving import _Receiving
from sift.slices.swap.sending import _Sending
from sift.slices.swap.token import Token, mint
from sift.slices.swap.transfer import DiskFull

if TYPE_CHECKING:
    from sift.slices.swap.session import SwapSessions

log = get_logger(__name__)

# --- the sessions, side by side ------------------------------------------------------------------


class HostSession(_Sending, _Live):
    """The host's side: the listener, the one hello, the code's release, the offer, the sending,
    and in a swap that sends and receives, the guest's files received (`other_way`)."""

    role = "host"

    def __init__(
        self,
        owner: SwapSessions,
        session_id: str,
        secret: bytes,
        *,
        tunnel_id: str,
        viewer: Viewer,
        chosen: Sequence[Chosen],
        share_boxes: bool,
        two_way: bool = False,
        receive: bool = False,
        dest_folder_id: str | None = None,
        for_device: str | None = None,
    ) -> None:
        super().__init__(owner, session_id, secret)
        #: Swap again: the one device this swap is for, proven by its signature in the joining.
        self.for_device = for_device
        #: A swap that only receives: nothing is offered and nothing sent from this side.
        self.receive_only = receive
        self._start_sending(viewer=viewer, chosen=chosen, share_boxes=share_boxes)
        self.tunnel_id = tunnel_id
        self.token: Token | None = None
        self.server: asyncio.Server | None = None
        #: The listener's port on loopback: what the tunnel's listener targets, again after a cut.
        self.port = 0
        self.hosting = False
        #: Hosted again since the cut, so the token names a port the guest may reach.
        self.hosted_anew = False
        #: The cut the host last hosted again for, so one cut hosts again once.
        self._rehosted_for: int | None = None
        #: The cut the token was last made again for: one cut gives one new token to send.
        self._remade_for: int | None = None
        #: Whether the joining exchange is done: the token's secret opens nothing after it.
        self.hello_used = False
        #: Joinings that reached this side's values (`handshake.JOININGS_MOST`), and whether one
        #: is under way: they are taken one at a time.
        self.joinings = 0
        self.joining_now = False
        #: The joining exchange's outcome, kept for the control connection that follows it.
        self.joined: Joined | None = None
        #: The session's one TLS context, its keys read as they stand at each handshake.
        self.tls = lock.server_context(self._key_for)
        #: The streams carrying the guest's files to this side, in a swap that sends and receives.
        self.streams_in: set[asyncio.Task[Any]] = set()
        #: Connections taken and not locked yet, the longest waiting first (`UNLOCKED_CAP`).
        self.unlocked: dict[asyncio.StreamWriter, None] = {}
        if two_way:
            self.other_way = _BackReceiving(self, dest_folder_id)

    @property
    def two_way(self) -> bool:
        return self.other_way is not None

    def sending_half(self) -> _Sending | None:
        return None if self.receive_only else self

    def receiving_half(self) -> _Receiving | None:
        return self.other_way if isinstance(self.other_way, _BackReceiving) else None

    # --- connections ---------------------------------------------------------------------------

    def _key_for(self, identity: str | None) -> bytes | None:
        """The token's secret for the joining exchange, until it is done; the session's key for
        every connection after it. Only one of the two opens anything at any moment."""
        if identity == lock.JOIN and not self.hello_used:
            return self.secret
        if identity == lock.SESSION and self.session_key is not None:
            return self.session_key
        return None

    async def on_connection(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        """Every connection the listener takes: locked, then the joining exchange, the control, or
        a stream, or dropped."""
        # `asyncio.start_server` runs each connection as a task of its own, so there is one here.
        task = cast("asyncio.Task[Any]", asyncio.current_task())
        self.tasks.add(task)
        conn: Conn | None = None
        try:
            if self.ended.is_set():
                writer.close()
                return
            self._hold_unlocked(writer)
            # Which key this connection can lock with is fixed now: the secret until the joining
            # exchange is done, the session's key after it, never both (`_key_for`).
            joining = self.session_key is None
            try:
                locked = await lock.accept(reader, writer, self.tls)
            except lock.LockFailed:
                log.info("swap.connection_refused", swap=self.short_id)
                return
            finally:
                self.unlocked.pop(writer, None)
            conn = Conn(*locked, small=not self.code_matched.done())
            self.conns.add(conn)
            first = await conn.read(lock.HANDSHAKE_SECONDS)
            if not isinstance(first, Chunk):
                await self._route(conn, first, task, joining=joining)
        except (asyncio.IncompleteReadError, ConnectionError, OSError, ProtocolError, TimeoutError):
            pass
        finally:
            if conn is not None and conn is not self.control:
                conn.close()
                self.conns.discard(conn)
            self.tasks.discard(task)
            self.stream_tasks.discard(task)
            self.streams_in.discard(task)

    def _hold_unlocked(self, writer: asyncio.StreamWriter) -> None:
        """Count a connection not locked yet; past the cap the oldest such is let go."""
        self.unlocked[writer] = None
        if len(self.unlocked) > UNLOCKED_CAP:
            oldest = next(iter(self.unlocked))
            del self.unlocked[oldest]
            oldest.transport.abort()

    async def _route(
        self, conn: Conn, first: dict[str, Any], task: asyncio.Task[Any], *, joining: bool
    ) -> None:
        """A locked connection's first frame, to the joining exchange, the control or a stream."""
        if joining:
            await self._join(conn, first)
        elif "control" in first:
            await self._control(conn, first)
        elif "stream" in first and first.get("send") == 1:
            await self._stream_in(conn, first, task)
        elif "stream" in first:
            self.stream_tasks.add(task)
            await self._stream(conn, first)

    @property
    def expires(self) -> int:
        return self.token.expires if self.token is not None else 0

    async def _says_both(self) -> dict[str, str | int]:
        """What this side's hello adds in a swap that sends and receives: that it does, that it
        takes files in shares, and its face model, for the pictures beside the guest's offer.
        Nothing in a swap one way, whose hello is as it always was."""
        if not self.two_way:
            return {}
        model = await self.owner.face_model()
        return {
            # A swap that only receives says so, and never `both`: the guest then only sends.
            **({"receive": 1} if self.receive_only else {"both": 1}),
            "striped": 1,
            "songs": 1,
            "once": 1,
            "counts": 1,
            **({"model": model} if model else {}),
        }

    async def _join(self, conn: Conn, first: Mapping[str, Any]) -> None:
        """The joining exchange, the one this token is good for (`handshake.py`). Its connection
        carries nothing else: the guest dials again under the session's key for the control."""
        if self.hello_used:
            # ONE USE. A second joining is refused whoever asks: the same guest included, since a
            # session does not restart on its token.
            with contextlib.suppress(Exception):
                await conn.send({"refused": "used"})
            log.info("swap.hello_refused", swap=self.short_id, why="used")
            return
        if self.joining_now:
            # ONE AT A TIME: two joinings side by side would be two guesses at the code in the
            # time of one.
            with contextlib.suppress(Exception):
                await conn.send({"refused": "busy"})
            log.info("swap.hello_refused", swap=self.short_id, why="busy")
            return
        self.joining_now = True
        try:
            await self._join_one(conn, first)
        finally:
            self.joining_now = False

    async def _join_one(self, conn: Conn, first: Mapping[str, Any]) -> None:
        try:
            await asyncio.wait_for(self.attached.wait(), self.owner.hello_wait)
        except TimeoutError:
            await self.end(LOST, tell=False)
            return
        device = self.device
        # An end cancels this task (it is one of `tasks`) before it lets go of the device, and a
        # connection taken after the end is closed unread above.
        if device is None:  # pragma: no cover (attached above)
            return
        joining = HostJoining(device, self.secret, await self._says_both(), self.id)
        try:
            answer = joining.answer(first)
        except OtherVersion as other:
            with contextlib.suppress(Exception):
                await conn.send(refused_version())
            log.info("swap.hello_refused", swap=self.short_id, why=other.reason)
            await self.end(other.reason, tell=False)
            return
        if self.joinings >= JOININGS_MOST:
            with contextlib.suppress(Exception):
                await conn.send({"refused": TRIED})
            log.info("swap.hello_refused", swap=self.short_id, why=TRIED)
            await self.end(TRIED, tell=False)
            return
        # Counted before it is sent: from here the other side holds what it needs for a guess.
        self.joinings += 1
        await conn.send(answer)
        reveal = await conn.read(lock.HANDSHAKE_SECONDS)
        if isinstance(reveal, Chunk):
            raise ProtocolError("a chunk in the joining exchange")
        final, joined = joining.check(reveal)
        if self.joined is not None:  # pragma: no cover (two joinings at once, the other first)
            return
        if not await self._is_for(joined.peer.device):
            # Before the host's last frame, so the session's key never exists for that device,
            # and before anything about the library. It learns only that the token wasn't taken.
            with contextlib.suppress(Exception):
                await conn.send({"refused": NOT_TAKEN})
            log.info("swap.hello_refused", swap=self.short_id, why=OTHER_GUEST)
            await self.end(OTHER_GUEST, tell=False)
            return
        self.hello_used = True
        self.joined = joined
        self.session_key = joined.key
        peer = joined.peer
        self.peer_model = peer.model
        self.peer_striped = peer.striped
        self.peer_songs = peer.songs
        self.peer_once = peer.once
        self.peer_counts = peer.counts
        await conn.send(final)
        # The guest dials the control at once; one that never comes is a session lost.
        try:
            await asyncio.wait_for(self.until(self.connected), self.owner.hello_wait)
        except TimeoutError:
            await self.end(LOST, tell=False)

    async def _is_for(self, device: str) -> bool:
        """Any device may join a swap for anyone; one for a device takes that one, while it is
        still among the devices swapped with (forgetting it takes the swap back too)."""
        if self.for_device is None:
            return True
        return device == self.for_device and await self.owner.store.partner(device) is not None

    async def _control(self, conn: Conn, first: Mapping[str, Any]) -> None:
        """The guest's control connection, under the session's key: the first after the joining
        exchange, or the same guest joining again after a cut, once both people have said the
        code matches."""
        joined = self.joined
        if joined is None or first.get("control") != self.id:
            return
        if first.get("matched") == 1:
            self.settle(self.peer_matched, None)
        if not self.connected.done():
            await conn.send({"joined": self.id})
            self.control = conn
            self.conns.discard(conn)
            await self.became_connected(joined.peer.device, conn)
            # The code is shown once the row says connected, so a screen never draws a code
            # beside a session that still reads as waiting.
            self.code = joined.code
            await self.owner.store.tell_asker(self.id)
            await self.listen(conn)
            return
        if not (self.code_matched.done() and self.peer_matched.done()):
            with contextlib.suppress(Exception):
                await conn.send({"refused": "unmatched"})
            log.info("swap.rejoin_refused", swap=self.short_id, why="unmatched")
            return
        await self._rejoin(conn)

    async def _rejoin(self, conn: Conn) -> None:
        """The guest this session is with, joining again: proven by the session's key, which only
        the two devices hold. The code it compared stands; what the guest may not have heard is
        said again (`say_again`)."""
        await conn.send({"joined": self.id})
        old = self.control
        # Closed only once the new one is the session's: its reader, waking to the close while
        # it was still the control, would take it for a cut and close the new one with it.
        await self.resume(conn)
        if old is not None and old is not conn:
            old.close()
        await self.say_again(conn)
        await self.listen(conn)

    # --- the life of it ------------------------------------------------------------------------

    async def drive(self) -> None:
        token = self.token
        wait = max(0.0, (token.expires if token else 0) - self.owner.now())
        try:
            await asyncio.wait_for(self.until(self.connected), wait)
        except TimeoutError:
            log.info("swap.token_ran_out", swap=self.short_id)
            await self.end(EXPIRED, tell=False)
            return
        if self.ended.is_set():
            return
        # THE CODE RELEASES THE OFFER. Nothing about the library is named until both people have
        # said the two codes are the same.
        if not await self.until(self.code_matched) or not await self.until(self.peer_matched):
            return
        receiving = self.receiving_half()
        if receiving is None:
            if await self.offer_and_send():
                await self.words.finish()
            return
        if self.receive_only:
            if await receiving.take_and_receive():
                await self.words.finish()
            return
        if await self.both_ways(self.offer_and_send(), receiving.take_and_receive()):
            await self.words.finish()

    async def _stream(self, conn: Conn, first: Mapping[str, Any]) -> None:
        """A stream carrying this side's files to the guest, while the transfer is on."""
        if (
            not self.transferring
            or self.control is None
            or first.get("session") != self.id
            or self.ended.is_set()
        ):
            return
        self.watchdog.heard()
        await self.serve(conn)

    async def _stream_in(
        self, conn: Conn, first: Mapping[str, Any], task: asyncio.Task[Any]
    ) -> None:
        """A stream carrying the guest's files to this side, in a swap that sends and receives,
        once this side's answer has gone."""
        # Taken from the moment the answer is made, before it is sent: the guest dials as soon
        # as it hears it, and a stream turned away here would count as a failed dial.
        receiving = self.receiving_half()
        if (
            receiving is None
            or receiving.diff is None
            or self.control is None
            or first.get("session") != self.id
            or self.ended.is_set()
        ):
            return
        self.streams_in.add(task)
        self.watchdog.heard()
        try:
            await receiving.receive(conn)
        except DiskFull:
            log.info("swap.disk_full", swap=self.short_id)
            await self.end(DISK_FULL)

    async def hosting_moved(self, hosting: Hosting) -> None:
        """The provider gave another public port, at a renewal or a hosting again. The token is
        made again for it (same secret; same expiry, or the rejoin window's end once somebody
        has joined and the secret opens nothing), which the screen shows before anybody joins
        and while cut off; a guest joined is told where to dial its next stream. A move that comes
        with the path down never reaches the guest, so the remade token is how it joins again."""
        token = self.token
        if token is None or self.ended.is_set():
            return
        self.hosted_anew = True
        if (hosting.public_ipv4, hosting.external_port) == (token.address, token.port):
            if self.cut_at is not None:
                await self.owner.store.tell_asker(self.id)
            return
        try:
            moved = mint(
                hosting.public_ipv4,
                hosting.external_port,
                token.host_device,
                self.owner.now(),
                secret=self.secret,
            )
        except ValueError:
            if self.control is None:
                await self.end(LOST, tell=False)
            return
        # The same server: a renewal moves the port, never the tunnel.
        self.token = Token(
            moved.address,
            moved.port,
            self.secret,
            max(token.expires, self.waits_until),
            token.host_device,
            token.server,
        )
        self._remade_for = self.cut_at
        log.info("swap.token_remade", swap=self.short_id, joined=self.control is not None)
        if self.code is None or self.cut_at is not None:
            await self.owner.store.tell_asker(self.id)
        if self.control is not None:
            with contextlib.suppress(Exception):
                await self.control.send(
                    {"moved": {"address": hosting.public_ipv4, "port": hosting.external_port}}
                )

    async def hosting_lost(self, error: TunnelError) -> None:
        """The hosting ended on its own: a renewal the provider refused. Nobody can reach this
        side until it hosts again, so the session is cut off, not ended (see "Cut off"), and the
        hosting is tried again while the token lasts."""
        log.info("swap.hosting_lost", swap=self.short_id)
        # The hoster has already ended the hosting: asking it to stop again would wait on the
        # lock it is telling this session under.
        self.hosting = False
        if self.cut_at is None:
            await self.cut(CUT_HOSTING_LOST, error)
        else:
            await self.on_cut()

    def streaming(self) -> list[asyncio.Task[Any]]:
        return [*self.stream_tasks, *self.streams_in]

    async def on_cut(self) -> None:
        if self.ended.is_set():
            return
        self.hosted_anew = False
        if not self.hosting:
            self.spawn(self.host_again(), "rehost")
        if self.cut_at is not None and self._rehosted_for != self.cut_at:
            self._rehosted_for = self.cut_at
            self.spawn(self.unless_joined_again(self.cut_at), "port")

    async def resume(self, control: Conn) -> None:
        shown = self.hosted_anew
        await super().resume(control)
        if shown:
            # The asker's request goes back from the token to the code.
            await self.owner.store.tell_asker(self.id)

    async def unless_joined_again(self, cut_at: int) -> None:
        """Still cut off `REHOST_AFTER_SECONDS` after the cut: the port
        the provider forwards may reach nothing now, though its renewals still answer, and only
        the guest can tell from outside. So the hosting is made again on a fresh port, and the
        token with it, for the person to send; a guest that can still reach the old one has
        joined again by then. A port that moved since the cut is fresh already, and its token may
        have been sent, so that one stays."""
        waited = self.owner.clock() - self.cut_clock
        await asyncio.sleep(max(0.0, self.owner.rehost_after - waited))
        if self.ended.is_set() or self.cut_at != cut_at or self._remade_for == cut_at:
            return
        if self.hosting:
            self.hosting = False
            try:
                await self.owner.hoster.stop_hosting(self.tunnel_id)
            except Exception as error:  # hosting again below says whether the tunnel can
                log.warning(
                    "swap.stop_hosting_failed", swap=self.short_id, error=type(error).__name__
                )
        log.info("swap.hosting_anew", swap=self.short_id)
        await self.host_again(wait=False, fresh=True)
        if self.cut_at == cut_at and not self.ended.is_set():
            # The new token is on screen for the person to send.
            await self.owner.store.said(self.id, "swap_waiting")

    async def host_again(self, *, wait: bool = True, fresh: bool = False) -> None:
        """Host on the same tunnel again, every `RETRY_SECONDS` until it takes or the token runs
        out, asking for the token's port unless a `fresh` one is wanted. The listener never closed;
        a port the provider moved remakes the token. It waits
        first unless told not to: the provider has just refused, and the tunnel is being put back
        as it was. A loss heard while cut off starts another of these; whichever hosts first, the
        other then stops rather than ask the tunnel for a second hosting."""
        while True:
            if wait:
                await asyncio.sleep(self.owner.retry_seconds)
            wait = True
            if self.hosting or self.ended.is_set():
                return
            key = None
            if self.context is not None:
                with contextlib.suppress(Exception):
                    key = await self.context.master_key()
            if key is not None:
                try:
                    hosting = await self.owner.hoster.host_on(
                        self.tunnel_id,
                        target_port=self.port,
                        master_key=key,
                        on_moved=self.hosting_moved,
                        on_lost=self.hosting_lost,
                        prefer_port=0 if fresh or self.token is None else self.token.port,
                    )
                except TunnelError as error:
                    log.info(
                        "swap.hosting_again_failed", swap=self.short_id, error=type(error).__name__
                    )
                else:
                    self.hosting = True
                    log.info("swap.hosting_again", swap=self.short_id)
                    # No test can say what a real provider answers; History keeps it.
                    held = self.token
                    same = held is not None and (held.address, held.port) == (
                        hosting.public_ipv4,
                        hosting.external_port,
                    )
                    await self.owner.store.said(self.id, "swap_port", same=same)
                    await self.hosting_moved(hosting)
                    return

    async def teardown(self) -> None:
        await super().teardown()
        server, self.server = self.server, None
        if server is not None:  # pragma: no branch (`start` listens before a session can end)
            server.close()
        await self.let_go_of_everything()
        if self.hosting:
            self.hosting = False
            try:
                await self.owner.hoster.stop_hosting(self.tunnel_id)
            except Exception as error:  # the session still ends; the tunnel says why it did not
                log.warning(
                    "swap.stop_hosting_failed", swap=self.short_id, error=type(error).__name__
                )


class _BackReceiving(_Receiving):
    """The guest's files arriving at the host, in a swap that sends and receives: its offer
    answered on this side's offer screen, received on the streams the guest dials, and landed
    through the one landing a guest's files go through."""

    back = True

    def __init__(self, live: HostSession, dest_folder_id: str | None) -> None:
        self.live = live
        self._start_figures()
        self._start_receiving(dest_folder_id)
