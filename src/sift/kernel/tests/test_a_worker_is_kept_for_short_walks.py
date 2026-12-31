# SPDX-License-Identifier: AGPL-3.0-or-later
"""One worker beyond the count takes a scan of named files and the count of a folder, so neither waits
out the long work every other worker is on."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

import pytest

from sift.kernel.jobs import (
    JobContext,
    JobQueue,
    JobState,
    WorkerPool,
    register_handler,
    worker_pool,
)
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.kept_workers import take_kept
from sift.kernel.jobs.registry import hands_out_walks, keep_a_worker_for
from sift.kernel.jobs.tuning import PRESSED_FILE_PRIORITY, WAITED_ON_PRIORITY
from sift.kernel.tests.test_jobs_pool import wait_until

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_handlers")]


class Work:
    """The walks and the long work of a pool; the long work and whole walks end when let go."""

    def __init__(self) -> None:
        self.began: list[str] = []
        self.go = asyncio.Event()

    async def long(self, context: JobContext) -> None:
        self.began.append(context.job.id)
        await self.go.wait()

    async def short(self, context: JobContext) -> None:
        self.began.append(context.job.id)

    async def walk(self, context: JobContext) -> None:
        await (self.short if "paths" in context.payload else self.long)(context)


@pytest.fixture
def work() -> Work:
    work = Work()
    register_handler("tool", work.long, name="Long work")
    register_handler("walk", work.walk, name="Walking", family=Family.SCAN)
    register_handler("count", work.short, name="Counting", family=Family.SCAN, alone=True)
    keep_a_worker_for("count")
    return work


@pytest.fixture
async def running(job_queue: JobQueue, work: Work) -> AsyncIterator[Callable[..., object]]:
    @asynccontextmanager
    async def start(**options: int) -> AsyncIterator[WorkerPool]:
        pool = WorkerPool(job_queue, concurrency=1, poll_interval=60.0, limits=options)
        await pool.start()
        try:
            yield pool
        finally:
            work.go.set()
            await pool.stop()

    yield start


async def test_a_second_folder_is_counted_while_the_one_worker_reads_the_first(
    job_queue: JobQueue, work: Work, running: Callable[..., object]
) -> None:
    async with running():  # type: ignore[attr-defined]
        first = await job_queue.enqueue("walk", {"root_id": "a"})
        await wait_until(lambda: work.began == [first])
        await job_queue.enqueue("walk", {"root_id": "b"})
        count = await job_queue.enqueue("count", {"scan_id": "b"}, priority=WAITED_ON_PRIORITY)
        await wait_until(lambda: work.began == [first, count])


async def test_a_scan_of_named_files_waits_out_no_long_work(
    job_queue: JobQueue, work: Work, running: Callable[..., object]
) -> None:
    """A whole walk waits for an ordinary worker."""
    async with running(walk=1):  # type: ignore[attr-defined]
        tool = await job_queue.enqueue("tool", {})
        await wait_until(lambda: work.began == [tool])
        named = await job_queue.enqueue("walk", {"root_id": "a", "paths": ["b.jpg"]})
        await wait_until(lambda: work.began == [tool, named])
        whole = await job_queue.enqueue("walk", {"root_id": "a"})
        again = await job_queue.enqueue("walk", {"root_id": "a", "paths": ["c.jpg"]})
        await wait_until(lambda: work.began == [tool, named, again])
        row = await job_queue.get(whole)
        assert row is not None and row.state is JobState.QUEUED


async def test_a_scan_of_named_files_runs_beside_a_whole_walk_at_its_cap(
    job_queue: JobQueue, work: Work, running: Callable[..., object]
) -> None:
    async with running(walk=1):  # type: ignore[attr-defined]
        whole = await job_queue.enqueue("walk", {"root_id": "a"})
        await wait_until(lambda: work.began == [whole])
        named = await job_queue.enqueue("walk", {"root_id": "a", "paths": ["b.jpg"]})
        await wait_until(lambda: work.began == [whole, named])


@pytest.mark.parametrize("named", [None, ["walk", "count"]], ids=["every task", "scans"])
async def test_a_pause_holds_the_kept_worker_too(
    job_queue: JobQueue,
    work: Work,
    running: Callable[..., object],
    named: list[str] | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    put_back: list[str] = []
    real = job_queue.put_back

    async def counted(job_id: str, worker_id: str) -> bool:
        put_back.append(job_id)
        return await real(job_id, worker_id)

    monkeypatch.setattr(job_queue, "put_back", counted)
    async with running() as pool:  # type: ignore[attr-defined]
        pool.holding.hold(named)
        await job_queue.enqueue("walk", {"root_id": "a", "paths": ["b.jpg"]})
        await job_queue.enqueue("count", {"scan_id": "b"})
        await asyncio.sleep(0.1)
        assert (work.began, put_back) == ([], []), "none is taken, to be handed back over and over"
        pool.holding.release(named)
        await wait_until(lambda: len(work.began) == 2)


async def test_the_kept_worker_never_reads_through_a_kind_of_file_tasks(
    job_queue: JobQueue, work: Work
) -> None:
    """The reads of files are of the same family as the walks, and may be a whole library's."""
    register_handler("read", work.long, name="Reading", family=Family.SCAN)
    await job_queue.enqueue_many("read", [{"asset_id": f"a{n}"} for n in range(20)])

    assert not await job_queue.small_walk_waits()
    assert await job_queue.claim("w", small_walks=True) is None
    await job_queue.enqueue("count", {"scan_id": "b"})
    assert await job_queue.small_walk_waits()
    job = await job_queue.claim("w", small_walks=True)
    assert job is not None and job.type == "count"


async def test_a_pressed_scan_of_every_folder_is_known_by_its_type(job_queue: JobQueue) -> None:
    """Without `scan_only` as well: it hands the walks out, so it goes before older pressed work."""

    async def nothing(_context: object) -> None:
        return None

    register_handler("asked", nothing, name="Asked for")
    register_handler("every_folder", nothing, name="Every folder", family=Family.SCAN)
    hands_out_walks("every_folder")
    older = await job_queue.enqueue(
        "asked", {}, priority=PRESSED_FILE_PRIORITY, requested_by=None, at="now"
    )
    every = await job_queue.enqueue(
        "every_folder", {}, priority=WAITED_ON_PRIORITY, requested_by=None, at="now"
    )
    assert await job_queue.positions_of([older, every]) == {every: 1, older: 2}
    taken = [await job_queue.claim("w"), await job_queue.claim("w")]
    assert [one.id for one in taken if one is not None] == [every, older]


async def test_a_kept_worker_whose_claim_fails_goes_on_to_the_next(
    job_queue: JobQueue,
    work: Work,
    running: Callable[..., object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    failed: list[bool] = []

    async def fails_once(*args: Any, **kwargs: Any) -> Any:
        if not failed:
            failed.append(True)
            raise RuntimeError("database is locked")
        return await take_kept(*args, **kwargs)

    monkeypatch.setattr(worker_pool, "take_kept", fails_once)
    async with running():  # type: ignore[attr-defined]
        first = await job_queue.enqueue("walk", {"root_id": "a"})
        await wait_until(lambda: work.began == [first])
        count = await job_queue.enqueue("count", {"scan_id": "b"}, priority=WAITED_ON_PRIORITY)
        await wait_until(lambda: work.began == [first, count])
    assert failed
