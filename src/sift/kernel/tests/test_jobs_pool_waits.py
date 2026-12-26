# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pool's waits: the worker kept for watched work, and a stop on a damaged library."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from structlog.testing import capture_logs

from sift.kernel.jobs import JobContext, JobQueue, JobState, WorkerPool, register_handler
from sift.kernel.jobs.waking import Waking
from sift.kernel.tests.jobs_helpers import OTHER_WORKER, Recorder, wait_for_state
from sift.testing.eventually import EVENTUALLY_SECONDS, HELD_SECONDS, until

pytestmark = pytest.mark.usefixtures("clean_handlers")


async def test_work_that_arrives_before_the_kept_worker_waits_ends_its_wait_once() -> None:
    """The worker kept for watched work was busy when it arrived: its next wait is over at once, and
    the one after lasts until something else does."""
    waking, stop = Waking(), asyncio.Event()
    waking.work_arrived()
    async with asyncio.timeout(EVENTUALLY_SECONDS):
        await waking.idle_watching((stop,), HELD_SECONDS)
    waiting = asyncio.create_task(waking.idle_watching((stop,), HELD_SECONDS))
    for _ in range(50):
        await asyncio.sleep(0)
    assert not waiting.done()
    waking.work_arrived()
    async with asyncio.timeout(EVENTUALLY_SECONDS):
        await waiting


@pytest.mark.integration
async def test_the_kept_worker_refused_a_waiting_watched_job_takes_no_other_workers_wake(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A watched job waits behind a running one of a type that runs alone. The kept worker, handed
    nothing, waits apart from the idle ones, so the next job's one wake reaches a worker that can
    take it."""
    plain = Recorder()
    register_handler("watched_kind", Recorder().handler, name="Test job", watched=True, alone=True)
    register_handler("plain_kind", plain.handler, name="Test job")
    await job_queue.enqueue("watched_kind", {"n": 1})
    assert await job_queue.claim(OTHER_WORKER) is not None
    behind = await job_queue.enqueue("watched_kind", {"n": 2})
    refused = asyncio.Event()
    claim = job_queue.claim

    async def watching_claim(worker_id: str, **asked: Any) -> Any:
        job = await claim(worker_id, **asked)
        if job is None and asked.get("only") == {"watched_kind"}:
            refused.set()
        return job

    monkeypatch.setattr(job_queue, "claim", watching_claim)
    pool = WorkerPool(job_queue, concurrency=1, poll_interval=60.0, watchdog=False)
    await pool.start()
    try:
        await asyncio.wait_for(refused.wait(), EVENTUALLY_SECONDS)
        await until(lambda: pool._waking.idle_workers > 0, "a worker is idle")
        await asyncio.sleep(0.1)
        assert pool._waking.idle_workers == 1, "the kept worker is not among them"
        job_id = await job_queue.enqueue("plain_kind", {})
        await wait_for_state(job_queue, job_id, JobState.DONE)
        assert plain.seen == [job_id]
        row = await job_queue.get(behind)
        assert row is not None and row.state is JobState.QUEUED
    finally:
        await pool.stop()


@pytest.mark.integration
async def test_a_pool_stops_when_the_library_was_found_damaged_as_it_ran(
    job_queue: JobQueue,
) -> None:
    """Nothing is written to a damaged library, the stop's own hand-back included: the workers end
    all the same, and the damage was said once already."""
    going = asyncio.Event()

    async def work(_context: JobContext) -> None:
        going.set()
        await asyncio.sleep(HELD_SECONDS)

    register_handler("probe", work, name="Test job")
    job_id = await job_queue.enqueue("probe")
    pool = WorkerPool(job_queue, concurrency=1, shutdown_grace=0.05, watchdog=False)
    await pool.start()
    await asyncio.wait_for(going.wait(), EVENTUALLY_SECONDS)
    job_queue._db.damage.found(source="read", detail="database disk image is malformed")
    with capture_logs() as logs:
        await pool.stop()
    events = [one["event"] for one in logs]
    assert "jobs.pool.stop" in events and "jobs.pool.stop_unwritten" not in events
    row = await job_queue.get(job_id)
    assert row is not None and row.state is JobState.RUNNING, "as it was left"
