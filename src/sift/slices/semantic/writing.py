# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextvars
import time
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, field

from sift.kernel.changes import who_may_see_these_files
from sift.kernel.db import DatabaseError
from sift.kernel.db_judged import Run, in_one_trip
from sift.kernel.db_writer import PagePacer, timed_writes
from sift.kernel.log import JobCost, costing, get_logger, job_cost, timing_hook
from sift.slices.semantic.records import mark_in
from sift.slices.semantic.store import Description, Keyed, VectorStore, description, replace_in

log = get_logger(__name__)

FIRST_FRAMES = 8
MOST_FRAMES = 500


@dataclass(eq=False)
class _Waiting:
    of: Description
    at_ms: int
    written: asyncio.Future[None] = field(
        default_factory=lambda: asyncio.get_running_loop().create_future()
    )
    cost: JobCost | None = field(default_factory=job_cost)
    asked: float = field(default_factory=time.perf_counter)

    @property
    def frames(self) -> int:
        return max(1, len(self.of.frames))

    def wrote(self, began: float, ended: float) -> None:
        if self.cost is not None:
            self.cost.wrote(self.asked, began, ended)


class DescriptionWriter:
    def __init__(self, store: VectorStore) -> None:
        self._store = store
        self._queue: deque[_Waiting] = deque()
        self._writing: asyncio.Task[None] | None = None
        self._pacer = PagePacer(FIRST_FRAMES, most=MOST_FRAMES)

    async def keep(
        self,
        asset_id: str,
        frames: Sequence[tuple[int, Sequence[float]]],
        *,
        revision: str,
        at_ms: int,
    ) -> None:
        await self._store.ensure_ready()
        one = _Waiting(description(asset_id, frames, revision=revision), at_ms)
        self._queue.append(one)
        if self._writing is None or self._writing.done():
            self._writing = asyncio.get_running_loop().create_task(
                self._write_queued(), name="semantic.writing", context=contextvars.Context()
            )
            self._store.stop_on_close(self._writing)
        try:
            await asyncio.shield(one.written)
        finally:
            one.written.cancel()
            if one in self._queue:
                self._queue.remove(one)

    def _take(self) -> list[_Waiting]:
        page: list[_Waiting] = []
        frames = 0
        while self._queue and frames < self._pacer.size:
            page.append(self._queue.popleft())
            frames += page[-1].frames
        return page

    async def _write_queued(self) -> None:
        page: list[_Waiting] = []
        try:
            with costing(JobCost()):
                while self._queue:
                    await self._write(page)
                    page.clear()
                    if self._queue:
                        await asyncio.sleep(self._pacer.pause)
        finally:
            for one in [*page, *self._queue]:
                _failed(one, DatabaseError("the database closed before this file was written"))
            self._queue.clear()

    async def _write(self, page: list[_Waiting]) -> None:
        try:
            await self._write_together(page)
        except Exception as failure:
            page.extend([] if page else self._take())
            if len(page) == 1:
                _failed(page[0], failure)
                return
            log.info("semantic.written_apart", files=len(page), error=type(failure).__name__)
            for one in page:
                try:
                    await self._write_together([one])
                except Exception as its_own:
                    _failed(one, its_own)

    async def _write_together(self, page: list[_Waiting]) -> None:
        keyed: list[Keyed] = []
        parts: list[float] = []

        def each(run: Run) -> None:
            for one in page:
                keyed.append(replace_in(run, one.of))
                mark_in(
                    run,
                    one.of.asset_id,
                    revision=one.of.revision,
                    frames=len(one.of.frames),
                    at_ms=one.at_ms,
                )
                parts.append(time.perf_counter())

        with timed_writes() as held, timing_hook("semantic.put", level="debug") as timing:
            async with self._store.database.write() as connection:
                timing.acquired()
                parts.append(time.perf_counter())
                if not page:
                    page.extend(self._take())
                frames = sum(one.frames for one in page)
                timing.measured(files=len(page), frames=frames)
                if not page:
                    return
                shown = await who_may_see_these_files(connection, [one.of.asset_id for one in page])
                await in_one_trip(connection, each)
        parts[-1] = time.perf_counter()
        self._store.landed(shown, keyed)
        size = self._pacer.size
        self._pacer.held(held.ms * min(1.0, size / frames), carried=frames)
        for one, began, ended in zip(page, parts, parts[1:], strict=False):
            one.wrote(began, ended)
            if not one.written.done():
                one.written.set_result(None)


def _failed(one: _Waiting, failure: BaseException) -> None:
    if not one.written.done():
        one.written.set_exception(failure)
