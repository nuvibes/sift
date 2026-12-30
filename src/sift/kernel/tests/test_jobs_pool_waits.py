# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pool's waits: the worker kept for watched work, a stop on a damaged library, and how long a
failed task waits before it is tried again."""

from __future__ import annotations

import asyncio
import sys
from typing import Any

import pytest
from structlog.testing import capture_logs

from sift.kernel.jobs import (
    JobContext,
    JobQueue,
    JobState,
    WorkerPool,
    register_handler,
    retrying,
)
from sift.kernel.jobs.retrying import backoff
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
        await waking.idle_kept("watched work", (stop,), HELD_SECONDS)
    waiting = asyncio.create_task(waking.idle_kept("watched work", (stop,), HELD_SECONDS))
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


def test_a_failure_is_classified_before_its_retry_is_spent() -> None:
    """The same second finds the same disk, share or busy database; broken bytes never change."""
    import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel (the error class only)

    from sift.kernel.content import FileStillChanging
    from sift.kernel.media import FFmpegError
    from sift.kernel.subprocess import TookTooLong, ToolFailed

    assert backoff("plain_a", 1) is None
    assert backoff("plain_a", 1, RuntimeError("a bug")) is None
    assert backoff("plain_a", 1, OSError("the share dropped")) == 30
    assert backoff("plain_a", 2, ConnectionError("reset")) == 60
    assert backoff("plain_a", 1, sqlite3.OperationalError("database is locked")) == 30
    assert backoff("plain_a", 1, sqlite3.OperationalError("no such table: x")) is None
    assert backoff("plain_a", 1, TookTooLong("'ffmpeg.exe' took too long and was stopped")) == 30
    assert backoff("plain_a", 1, FFmpegError("ffmpeg.exe failed: Input/output error")) == 30
    assert backoff("plain_a", 2, FFmpegError("ffmpeg.exe failed: moov atom not found")) == 60
    assert backoff("plain_a", 1, FileStillChanging("a.mp4 is still being written to")) == 30
    full = OSError(28, "No space left on device")
    assert backoff("plain_a", 1, full) == retrying.LONGEST_WAIT
    assert retrying.is_disk_full(RuntimeError("wrapped").with_traceback(None)) is False
    try:
        raise RuntimeError("could not write") from full
    except RuntimeError as wrapped:
        assert retrying.is_disk_full(wrapped)
    assert retrying.is_disk_full(sqlite3.OperationalError("database or disk is full"))
    assert retrying.is_disk_full(OSError(28, "full"))
    assert retrying.is_disk_full(OSError(0, "full", None, 112)) is (sys.platform == "win32")

    poison = ToolFailed(
        "'ffmpeg.exe' failed with exit code 69: Decode error rate 1 exceeds maximum 0.666667",
        returncode=69,
        said="Decode error rate 1 exceeds maximum 0.666667",
    )
    assert retrying.cannot_change(poison)
    assert not retrying.cannot_change(ToolFailed("exit code 1", returncode=1, said="moov atom"))
