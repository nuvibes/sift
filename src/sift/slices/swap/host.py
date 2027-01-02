# SPDX-License-Identifier: AGPL-3.0-or-later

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


class HostSession(_Sending, _Live):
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
        self.for_device = for_device
        self.receive_only = receive
        self._start_sending(viewer=viewer, chosen=chosen, share_boxes=share_boxes)
        self.tunnel_id = tunnel_id
        self.token: Token | None = None
        self.server: asyncio.Server | None = None
        self.port = 0
        self.hosting = False
        self.hosted_anew = False
        self._rehosted_for: int | None = None
        self._remade_for: int | None = None
        self.hello_used = False
        self.joinings = 0
        self.joining_now = False
        self.joined: Joined | None = None
        self.tls = lock.server_context(self._key_for)
        self.streams_in: set[asyncio.Task[Any]] = set()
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

    def _key_for(self, identity: str | None) -> bytes | None:
        if identity == lock.JOIN and not self.hello_used:
            return self.secret
        if identity == lock.SESSION and self.session_key is not None:
            return self.session_key
        return None

    async def on_connection(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        task = cast("asyncio.Task[Any]", asyncio.current_task())
        self.tasks.add(task)
        conn: Conn | None = None
        try:
            if self.ended.is_set():
                writer.close()
                return
            self._hold_unlocked(writer)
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
        self.unlocked[writer] = None
        if len(self.unlocked) > UNLOCKED_CAP:
            oldest = next(iter(self.unlocked))
            del self.unlocked[oldest]
            oldest.transport.abort()

    async def _route(
        self, conn: Conn, first: dict[str, Any], task: asyncio.Task[Any], *, joining: bool
    ) -> None:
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
        if not self.two_way:
            return {}
        model = await self.owner.face_model()
        return {
            **({"receive": 1} if self.receive_only else {"both": 1}),
            "striped": 1,
            "songs": 1,
            "once": 1,
            "counts": 1,
            **({"model": model} if model else {}),
        }

    async def _join(self, conn: Conn, first: Mapping[str, Any]) -> None:
        if self.hello_used:
            with contextlib.suppress(Exception):
                await conn.send({"refused": "used"})
            log.info("swap.hello_refused", swap=self.short_id, why="used")
            return
        if self.joining_now:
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
        if device is None:  # pragma: no cover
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
        self.joinings += 1
        await conn.send(answer)
        reveal = await conn.read(lock.HANDSHAKE_SECONDS)
        if isinstance(reveal, Chunk):
            raise ProtocolError("a chunk in the joining exchange")
        final, joined = joining.check(reveal)
        if self.joined is not None:  # pragma: no cover
            return
        if not await self._is_for(joined.peer.device):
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
        try:
            await asyncio.wait_for(self.until(self.connected), self.owner.hello_wait)
        except TimeoutError:
            await self.end(LOST, tell=False)

    async def _is_for(self, device: str) -> bool:
        if self.for_device is None:
            return True
        return device == self.for_device and await self.owner.store.partner(device) is not None

    async def _control(self, conn: Conn, first: Mapping[str, Any]) -> None:
        joined = self.joined
        if joined is None or first.get("control") != self.id:
            return
        if not self.connected.done():
            await conn.send({"joined": self.id})
            self.control = conn
            self.conns.discard(conn)
            if self.cut_at is not None:
                await self.no_longer_cut()
            await self.became_connected(joined.peer.device, conn)
            self.code = joined.code
            await self.owner.store.tell_asker(self.id)
            await self.listen(conn)
            return
        await self._rejoin(conn, matched=first.get("matched") == 1)

    async def _rejoin(self, conn: Conn, *, matched: bool) -> None:
        await conn.send({"joined": self.id})
        old = self.control
        await self.resume(conn)
        if matched:
            self.settle(self.peer_matched, None)
        if old is not None and old is not conn:
            old.close()
        await self.say_again(conn)
        await self.listen(conn)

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
        log.info("swap.hosting_lost", swap=self.short_id)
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
        if self.connected.done() and not self.heard_them and self.cut_at is not None:
            self.spawn(self.unless_heard(self.cut_at), "unheard")
        if not self.hosting:
            self.spawn(self.host_again(), "rehost")
        if self.cut_at is not None and self._rehosted_for != self.cut_at:
            self._rehosted_for = self.cut_at
            self.spawn(self.unless_joined_again(self.cut_at), "port")

    async def resume(self, control: Conn) -> None:
        shown = self.hosted_anew
        await super().resume(control)
        if shown:
            await self.owner.store.tell_asker(self.id)

    async def unless_heard(self, cut_at: int) -> None:
        await asyncio.sleep(self.owner.hello_wait)
        if self.cut_at == cut_at:
            await self.end(LOST, tell=False)

    async def unless_joined_again(self, cut_at: int) -> None:
        waited = self.owner.clock() - self.cut_clock
        await asyncio.sleep(max(0.0, self.owner.rehost_after - waited))
        if self.ended.is_set() or self.cut_at != cut_at or self._remade_for == cut_at:
            return
        if self.hosting:
            self.hosting = False
            try:
                await self.owner.hoster.stop_hosting(self.tunnel_id)
            except Exception as error:
                log.warning(
                    "swap.stop_hosting_failed", swap=self.short_id, error=type(error).__name__
                )
        log.info("swap.hosting_anew", swap=self.short_id)
        await self.host_again(wait=False, fresh=True)
        if self.cut_at == cut_at and not self.ended.is_set():
            await self.owner.store.said(self.id, "swap_waiting")

    async def host_again(self, *, wait: bool = True, fresh: bool = False) -> None:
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
        if server is not None:  # pragma: no branch
            server.close()
        await self.let_go_of_everything()
        if self.hosting:
            self.hosting = False
            try:
                await self.owner.hoster.stop_hosting(self.tunnel_id)
            except Exception as error:
                log.warning(
                    "swap.stop_hosting_failed", swap=self.short_id, error=type(error).__name__
                )


class _BackReceiving(_Receiving):
    back = True

    def __init__(self, live: HostSession, dest_folder_id: str | None) -> None:
        self.live = live
        self._start_figures()
        self._start_receiving(dest_folder_id)
