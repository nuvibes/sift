# SPDX-License-Identifier: AGPL-3.0-or-later
"""The descriptions of several files written in one transaction, each with the record of it.

Every file's description is a task of its own, so a write each made as many turns of the one writer
as there were tasks, twice over: the numbers, then the record. A description is queued here
instead, and whatever is queued when the writer comes free goes in one write, sized by what the
last one held it for. Nothing waits for more to come. A write that fails is tried again file by
file, so a file that has left the library fails its own task only.
"""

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

#: Frames the first write carries, and the most any does; later writes are sized by `PagePacer`.
FIRST_FRAMES = 8
MOST_FRAMES = 500


@dataclass(eq=False)
class _Waiting:
    """One file's description, and the task waiting for it to be written."""

    of: Description
    at_ms: int
    written: asyncio.Future[None] = field(
        default_factory=lambda: asyncio.get_running_loop().create_future()
    )
    cost: JobCost | None = field(default_factory=job_cost)
    asked: float = field(default_factory=time.perf_counter)

    @property
    def frames(self) -> int:
        """What it counts for in a page; a file with none still costs its record."""
        return max(1, len(self.of.frames))

    def wrote(self, began: float, ended: float) -> None:
        """Told to its own task: the wait for the writer, and this file's part of the hold."""
        if self.cost is not None:
            self.cost.wrote(self.asked, began, ended)


class DescriptionWriter:
    """The one queue in front of one index."""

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
        """Replace what one file holds under `revision` and record it as described at `at_ms`;
        returns once both are committed, and raises what writing this file raised."""
        await self._store.ensure_ready()
        one = _Waiting(description(asset_id, frames, revision=revision), at_ms)
        self._queue.append(one)
        if self._writing is None or self._writing.done():
            # A fresh context: a write is several tasks' and is filed to each of them (`wrote`).
            self._writing = asyncio.get_running_loop().create_task(
                self._write_queued(), name="semantic.writing", context=contextvars.Context()
            )
            self._store.stop_on_close(self._writing)
        try:
            await asyncio.shield(one.written)
        finally:
            # A stopped task's file leaves the queue; one in the write under way is still kept.
            one.written.cancel()
            if one in self._queue:
                self._queue.remove(one)

    def _take(self) -> list[_Waiting]:
        """Whole files until the page is full, so a page short of its size is one that emptied the
        queue."""
        page: list[_Waiting] = []
        frames = 0
        while self._queue and frames < self._pacer.size:
            page.append(self._queue.popleft())
            frames += page[-1].frames
        return page

    async def _write_queued(self) -> None:
        page: list[_Waiting] = []
        try:
            # As background work: each write stands aside while a screen's own statement runs.
            with costing(JobCost()):
                while self._queue:
                    await self._write(page)
                    page.clear()
                    if self._queue:
                        await asyncio.sleep(self._pacer.pause)
        finally:
            # Only where stopped from outside, the database closing: nobody is left waiting.
            for one in [*page, *self._queue]:
                _failed(one, DatabaseError("the database closed before this file was written"))
            self._queue.clear()

    async def _write(self, page: list[_Waiting]) -> None:
        """The next page, put in `page` as it is taken: in one write, else file by file."""
        try:
            await self._write_together(page)
        except Exception as failure:
            # Refused before it began, on a damaged library: nothing was taken yet.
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
        """One transaction: every file's numbers and the records of them. An empty `page` is taken
        once the writer is held, so what was queued while it was waited for goes too."""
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
        # The commit is the last file's part.
        parts[-1] = time.perf_counter()
        self._store.landed(shown, keyed)
        # Sized by its frames: one file with more than a page of them says what a page costs.
        size = self._pacer.size
        self._pacer.held(held.ms * min(1.0, size / frames), carried=frames)
        for one, began, ended in zip(page, parts, parts[1:], strict=False):
            one.wrote(began, ended)
            if not one.written.done():
                one.written.set_result(None)


def _failed(one: _Waiting, failure: BaseException) -> None:
    if not one.written.done():
        one.written.set_exception(failure)
