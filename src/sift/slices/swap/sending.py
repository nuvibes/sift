# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from pydantic import ValidationError

from sift.kernel import lanes
from sift.kernel.access import Viewer
from sift.kernel.log import get_logger
from sift.kernel.threads import in_turn
from sift.slices.swap import pieces, transfer
from sift.slices.swap.frames import Chunk as Chunk
from sift.slices.swap.frames import Conn as Conn
from sift.slices.swap.frames import ProtocolError as ProtocolError
from sift.slices.swap.handshake import (
    LOST,
    READY_AHEAD,
    READYING_AT_A_TIME,
    SHARE_MOST,
    STREAMS_START,
    WINDOW,
)
from sift.slices.swap.live import (
    _Figures,
    _int_list,
    _looked_at,
    _Outgoing,
    _remove,
    _wanted_indexes,
)
from sift.slices.swap.manifest import Grouping, grouping
from sift.slices.swap.models import Chosen, Diff
from sift.slices.swap.transfer import CHUNK_SIZE, MAX_RETRIES, CannotStrip, Prepared

log = get_logger(__name__)


class _Sending(_Figures):
    def _start_sending(
        self,
        *,
        viewer: Viewer | None,
        chosen: Sequence[Chosen],
        share_boxes: bool,
    ) -> None:
        loop = asyncio.get_running_loop()
        self.checks: dict[tuple[object, ...], asyncio.Task[dict[str, Any]]] = {}
        self.viewer = viewer
        self.chosen = list(chosen)
        self.share_boxes = share_boxes
        self.peer_model: str | None = None
        self.peer_striped = False
        self.peer_songs = False
        self.peer_once = False
        self.peer_counts = False
        self.diff_in: asyncio.Future[Mapping[str, Any]] = loop.create_future()
        self.done_in: asyncio.Future[None] = loop.create_future()
        self.peer_added: int | None = None
        self.queue: deque[int] = deque()
        self.prepared: dict[int, Prepared] = {}
        self.readying: dict[int, asyncio.Task[Prepared]] = {}
        self._readying_slots = asyncio.Semaphore(READYING_AT_A_TIME)
        self.untold: set[int] = set()
        self.outgoing: dict[int, _Outgoing] = {}
        self.preparing = 0
        self._stirred = asyncio.Event()
        self.stream_tasks: set[asyncio.Task[Any]] = set()
        self.put: dict[int, dict[int, int]] = {}
        self.counted: dict[int, set[int]] = {}
        self.groups: Grouping | None = None
        self.answered = False

    def _sending_started(self) -> None: ...

    @property
    def all_added(self) -> bool:
        return self.done_in.done()

    async def offer_and_send(self) -> bool:
        live = self.live
        if self.viewer is None:  # pragma: no cover
            raise RuntimeError("a sending side with nobody to read as")
        chosen, only = await live.owner.still_asked(live.id, self.chosen)
        held = {} if only is None else {"only": only}
        offer = await live.owner.make_offer(
            self.viewer, chosen, self.share_boxes, self.peer_model, **held
        )
        self.offer = offer
        self.groups = grouping(offer)
        await live.owner.store.set_offered(live.id, len(offer.files), back=self.back)
        await live.advance("offered")
        if not await live.send_control(
            {"offer": offer.as_sent(songs=self.peer_songs, counts=self.peer_counts)}
        ):
            return False
        if not await live.until(self.diff_in):
            return False
        try:
            self.wanted = _wanted_indexes(offer, Diff.model_validate(self.diff_in.result()))
        except (ProtocolError, ValidationError):
            log.info("swap.lie", swap=live.short_id, what="diff")
            await live.end(LOST)
            return False
        self.wanted_bytes = sum(offer.files[n].size for n in self.wanted)
        self.answered = True
        self.queue = deque(self.wanted)
        await live.owner.store.set_wanted(live.id, len(self.wanted), back=self.back)
        await live.advance("transferring")
        self.transferring = True
        self._ready_ahead()
        live.start_measuring()
        self._sending_started()
        if not await live.until(self.done_in):
            return False
        serving = [task for task in self.stream_tasks if not task.done()]
        if serving:
            await asyncio.wait(serving, timeout=live.owner.watchdog_seconds)
        return True

    async def serve(self, conn: Conn, *, delivered: Callable[[], None] | None = None) -> bool:
        async with lanes.first():
            while True:
                if self.untold:
                    await conn.send({"file": self.untold.pop(), "cannot": True})
                    continue
                taken = self._cut()
                if taken is not None:
                    await self._carry(conn, *taken)
                    if delivered is not None:
                        delivered()
                    continue
                if self.queue:
                    index = self._next_ready()
                    if index is not None:
                        await self._open(conn, index)
                    else:
                        await self._wait_for_work()
                    continue
                if self.preparing or self.outgoing:
                    await self._wait_for_work()
                    continue
                await conn.send({"none": True})
                return True

    def _stir(self) -> None:
        stirred, self._stirred = self._stirred, asyncio.Event()
        stirred.set()

    async def _wait_for_work(self) -> None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._stirred.wait(), self.live.owner.watchdog_seconds)

    def _cut(self) -> tuple[_Outgoing, list[int]] | None:
        for out in self.outgoing.values():
            if out.pool:
                chunks = sorted(out.pool)
                if self.peer_striped:
                    streams = max(len(self.stream_tasks), STREAMS_START)
                    chunks = chunks[: max(1, min(SHARE_MOST, -(-len(chunks) // streams)))]
                out.pool.difference_update(chunks)
                return out, chunks
            if not out.holders:
                return out, []
        return None

    async def _open(self, conn: Conn, index: int) -> None:
        self.preparing += 1
        self._ready_ahead()
        try:
            ready = await self._readied(index)
        except CannotStrip:
            self.preparing -= 1
            self._stir()
            await conn.send({"file": index, "cannot": True})
            await self._fail(index)
            return
        except BaseException:
            self.preparing -= 1
            self.queue.appendleft(index)
            self._stir()
            raise
        count = transfer.chunk_count(ready.size)
        self.outgoing[index] = _Outgoing(index, ready, count, set(range(count)))
        self.preparing -= 1
        self._stir()

    def _ready_ahead(self) -> None:
        for index in list(self.queue)[:READY_AHEAD]:
            if index not in self.readying:
                self._start_readying(index)

    def _start_readying(self, index: int) -> asyncio.Task[Prepared]:
        task = self.live.spawn(self._ready(index), "ready")
        task.add_done_callback(_looked_at)
        task.add_done_callback(lambda _task: self._stir())
        self.readying[index] = task
        return task

    def _next_ready(self) -> int | None:
        self._ready_ahead()
        for index in self.queue:
            task = self.readying.get(index)
            if task is not None and task.done():
                self.queue.remove(index)
                return index
        return None

    async def _ready(self, index: int) -> Prepared:
        async with self._readying_slots, lanes.first():
            return await self._prepared(index)

    async def _readied(self, index: int) -> Prepared:
        try:
            return await self.readying[index]
        except BaseException:
            del self.readying[index]
            raise

    async def _prepared(self, index: int) -> Prepared:
        ready = self.prepared.get(index)
        if ready is None:
            if self.offer is None or self.viewer is None:  # pragma: no cover
                raise CannotStrip("there is no offer")
            owner = self.live.owner
            source = await owner.path_of(self.viewer, self.offer.files[index].key)
            if source is None:
                raise CannotStrip("the file is not on this device any more")
            ready = await owner.prepare(source, owner.workdir_of(self.live))
            self.prepared[index] = ready
        if ready.digest is None and not self.peer_once:
            try:
                ready = self.prepared[index] = await transfer.with_digest(ready)
            except BaseException:
                del self.prepared[index]
                if ready.copy:
                    await asyncio.to_thread(_remove, ready.path)
                raise
        return ready

    def _count(self, index: int, chunk: int) -> None:
        size = self.put.get(index, {}).get(chunk)
        counted = self.counted.setdefault(index, set())
        if size is not None and chunk not in counted:
            counted.add(chunk)
            self.moved(size)

    async def _let_go(self, index: int) -> None:
        self.readying.pop(index, None)
        ready = self.prepared.pop(index, None)
        if ready is not None and ready.copy:
            await asyncio.to_thread(_remove, ready.path)

    async def let_go_of_everything(self) -> None:
        for index in list(self.prepared):
            await self._let_go(index)

    async def _fail(self, index: int) -> None:
        self.failed_files.add(index)
        await self._let_go(index)

    async def _settle(self, out: _Outgoing, *, done: bool) -> None:
        if self.outgoing.get(out.index) is not out:
            return
        del self.outgoing[out.index]
        if done:
            self.done_files.add(out.index)
            await self.live.owner.store.add_sent(self.live.id, files=1, back=self.back)
        else:
            self.failed_files.add(out.index)
        await self._release(out)
        self._stir()

    def received_whole(self, said: object) -> None:
        if not isinstance(said, list):
            return
        moved_until = self.last_moved_at
        for index in said:
            if not isinstance(index, int) or isinstance(index, bool):
                continue
            out = self.outgoing.get(index)
            put = self.put.get(index, {})
            if out is None or not set(range(out.count)) <= put.keys() | out.landed:
                continue
            for chunk in put:
                self._count(index, chunk)
            del self.outgoing[index]
            self.done_files.add(index)
        self.last_moved_at = moved_until

    async def _release(self, out: _Outgoing) -> None:
        if out.index not in self.outgoing and not out.holders:
            await self._let_go(out.index)

    async def _carry(self, conn: Conn, out: _Outgoing, share: list[int]) -> None:
        out.holders += 1
        worded = False
        try:
            worded = await self._send_share(conn, out, share)
        finally:
            out.holders -= 1
            if self.outgoing.get(out.index) is out:
                out.pool.update(chunk for chunk in share if chunk not in out.landed)
            await self._release(out)
            self._stir()
        if worded and not share and self.outgoing.get(out.index) is out:
            await asyncio.sleep(min(0.5, self.live.owner.watchdog_seconds / 4))

    async def _send_share(self, conn: Conn, out: _Outgoing, share: list[int]) -> bool:
        live = self.live
        index, ready = out.index, out.ready
        if await self._opened(conn, out, share):
            return True
        todo = deque(chunk for chunk in share if chunk not in out.landed)
        in_flight: dict[int, int] = {}
        while todo or in_flight:
            while todo and len(in_flight) < WINDOW:
                chunk = todo.popleft()
                try:
                    data = await transfer.read_ready_chunk(ready, chunk)
                except transfer.Changed:
                    log.info("swap.file_changed", swap=live.short_id, file=index)
                    await self._settle(out, done=False)
                    self.untold.add(index)
                    raise
                self.put.setdefault(index, {})[chunk] = len(data)
                out.pieces[chunk] = await in_turn(transfer.chunk_digest, data)
                await conn.send_chunk(index, chunk, data)
                in_flight[chunk] = len(data)
            frame = await conn.read(live.owner.watchdog_seconds)
            live.watchdog.heard()
            if isinstance(frame, Chunk):
                raise ProtocolError("a chunk from the receiver")
            if frame.get("skip") == index:
                await self._settle(out, done=False)
                return True
            chunk_index = frame.get("ack", frame.get("again"))
            if frame.get("file") != index or chunk_index not in in_flight:
                raise ProtocolError("an answer about a chunk not in flight")
            if "ack" in frame:
                in_flight.pop(chunk_index)
                out.landed.add(chunk_index)
                self._count(index, chunk_index)
                continue
            out.retries[chunk_index] = out.retries.get(chunk_index, 0) + 1
            in_flight.pop(chunk_index)
            if out.retries[chunk_index] > MAX_RETRIES:
                await self._settle(out, done=False)
                return True
            todo.appendleft(chunk_index)
        return await self._hear_the_end(conn, out)

    async def _opened(self, conn: Conn, out: _Outgoing, share: list[int]) -> bool:
        live = self.live
        index = out.index
        await conn.send(self._header(out, share))
        reply = await conn.read(live.owner.watchdog_seconds)
        if isinstance(reply, Chunk):
            raise ProtocolError("a chunk from the receiver")
        if reply.get("skip") == index:
            await self._settle(out, done=False)
            return True
        if reply.get("file_done") == index:
            await self._settle(out, done=True)
            return True
        have = _int_list(reply.get("have"), below=out.count)
        for chunk in have:
            self._count(index, chunk)
            out.landed.add(chunk)
            out.pool.discard(chunk)
        return False

    def _header(self, out: _Outgoing, share: list[int]) -> dict[str, Any]:
        ready, device, offer = out.ready, self.live.device, self.offer
        header: dict[str, Any] = {"file": out.index, "size": ready.size, "chunk_size": CHUNK_SIZE}
        if self.peer_once and device is not None and offer is not None:
            header["version"] = pieces.version_of(device, offer.files[out.index].key, ready.stamp)
        else:
            header["digest"] = ready.digest
        if self.peer_striped:
            header["chunks"] = share
        return header

    async def _check(self, out: _Outgoing) -> dict[str, Any]:
        try:
            return {"pieces": await pieces.pieces_of(out.ready, out.pieces)}
        except transfer.Changed:
            log.info("swap.file_changed", swap=self.live.short_id, file=out.index)
            return {"cannot": True}

    async def _hear_the_end(self, conn: Conn, out: _Outgoing) -> bool:
        index = out.index
        while True:
            frame = await conn.read()
            self.live.watchdog.heard()
            if isinstance(frame, Chunk):
                raise ProtocolError("a chunk from the receiver")
            if frame.get("file_done") == index:
                await self._settle(out, done=True)
                return True
            if frame.get("skip") == index:
                await self._settle(out, done=False)
                return True
            if self.peer_striped and frame.get("share_done") == index:
                return True
            if self.peer_once and frame.get("check") == index:
                asked = (index, out.ready.path, out.ready.size, out.ready.stamp)
                checking = self.checks.get(asked)
                if checking is None:
                    checking = self.checks[asked] = asyncio.ensure_future(self._check(out))
                answer = await asyncio.shield(checking)
                await conn.send({"file": index, **answer})
                continue
            if "ack" in frame and frame.get("file") == index:
                continue
            raise ProtocolError("an answer about another file")
