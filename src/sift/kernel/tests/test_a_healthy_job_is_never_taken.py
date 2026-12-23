# SPDX-License-Identifier: AGPL-3.0-or-later
"""What could take a healthy job from its worker, or charge it: a database another program holds,
a computer that slept, a read that failed before the handler ran, a full disk at the settle."""

from __future__ import annotations

import asyncio
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel (the lock itself)
from collections.abc import AsyncIterator, Iterator, Mapping, Sequence
from contextlib import contextmanager
from functools import partial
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
from sift.kernel.jobs.watchdog import run_watchdog, sweep
from sift.kernel.tests.jobs_helpers import OTHER_WORKER, WORKER, noop_handler, wait_for_state
from sift.testing.eventually import EVENTUALLY_SECONDS, until

pytestmark = [pytest.mark.usefixtures("clean_handlers"), pytest.mark.integration]


@contextmanager
def _another_program_writing(queue: JobQueue) -> Iterator[sqlite3.Connection]:
    """The database's one write lock, held from outside this process's own writer."""
    other = sqlite3.connect(queue._db.path, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    try:
        yield other
    finally:
        if other.in_transaction:
            other.execute("ROLLBACK")
        other.close()


@pytest.fixture
async def impatient(job_queue: JobQueue) -> AsyncIterator[JobQueue]:
    """The queue, its writer giving a held database 20 ms instead of five seconds."""
    async with job_queue._db.write() as connection:
        await connection.execute("PRAGMA busy_timeout=20")
    yield job_queue


async def test_work_that_ends_while_the_writer_is_held_past_its_patience_is_done_uncharged(
    impatient: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(retrying, "SETTLE_PATIENCE_SECONDS", 0.1)
    ran: list[int] = []
    ending = asyncio.Event()

    async def work(_context: JobContext) -> None:
        ran.append(1)
        await ending.wait()

    register_handler("probe", work, name="Test job")
    job_id = await impatient.enqueue("probe", max_attempts=1)
    pool = WorkerPool(
        impatient, concurrency=1, heartbeat_interval=0.05, watchdog_interval=0.05, stale_after=0
    )
    with capture_logs() as logs:
        await pool.start()
        try:
            await wait_for_state(impatient, job_id, JobState.RUNNING)
            await until(lambda: ran, "the job runs")
            with _another_program_writing(impatient):
                ending.set()
                await until(
                    lambda: any(
                        one["event"] == "job.settle_waited" and one["seconds"] > 0.2 for one in logs
                    ),
                    "the settle waits past its patience",
                )
            job = await wait_for_state(impatient, job_id, JobState.DONE)
        finally:
            await pool.stop()
    assert (job.attempts, job.error, ran) == (1, None, [1])


async def test_a_settle_the_full_disk_refuses_waits_for_room(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    await job_queue.enqueue(noop_handler())
    job = await job_queue.claim(WORKER)
    assert job is not None
    tries: list[int] = []
    complete = job_queue.complete

    async def full_twice(*args: Any, **kwargs: Any) -> bool:
        tries.append(1)
        if len(tries) < 3:
            raise sqlite3.OperationalError("database or disk is full")
        return await complete(*args, **kwargs)

    monkeypatch.setattr(job_queue, "complete", full_twice)
    assert await WorkerPool(job_queue, concurrency=1)._record(job, WORKER, None) == "done"
    row = await job_queue.get(job.id)
    assert row is not None and (row.state, row.attempts) == (JobState.DONE, 1)


async def _slept(queue: JobQueue, monkeypatch: pytest.MonkeyPatch, seconds: int) -> None:
    now = queue._now()
    monkeypatch.setattr(queue, "_clock", lambda: now + seconds)


async def test_after_the_computer_slept_the_first_sweep_takes_no_job_a_worker_holds(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    held_id = await job_queue.enqueue(noop_handler(), {"n": 1})
    orphan = await job_queue.enqueue("probe", {"n": 2})
    assert await job_queue.claim(WORKER) is not None
    assert await job_queue.claim(OTHER_WORKER) is not None
    job_queue.in_hand[held_id, WORKER] = job_queue._now()
    await _slept(job_queue, monkeypatch, 3600)

    quiet = await sweep(job_queue, stale_after=120)

    held, lost = await job_queue.get(held_id), await job_queue.get(orphan)
    assert held is not None and held.state is JobState.RUNNING
    assert lost is not None and lost.state is JobState.QUEUED, "nobody holds this one"
    assert quiet == {held_id}
    # Its heartbeat lands, and the next sweep finds nothing to take.
    assert await job_queue.heartbeat(held_id, WORKER)
    assert await sweep(job_queue, stale_after=120, quiet_before=quiet) == frozenset()
    held = await job_queue.get(held_id)
    assert held is not None and (held.state, held.attempts) == (JobState.RUNNING, 1)


async def test_a_held_job_quiet_at_two_sweeps_is_taken(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    job_id = await job_queue.enqueue(noop_handler())
    assert await job_queue.claim(WORKER) is not None
    job_queue.in_hand[job_id, WORKER] = job_queue._now()
    await _slept(job_queue, monkeypatch, 3600)
    quiet = await sweep(job_queue, stale_after=120)
    await sweep(job_queue, stale_after=120, quiet_before=quiet)
    job = await job_queue.get(job_id)
    assert job is not None and job.state is JobState.QUEUED


async def test_a_sweep_that_failed_vouches_for_nothing_the_next_one_finds(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A database held for minutes fails the sweeps and the heartbeats alike, so the first sweep to
    land gives the heartbeats their time again."""
    spared: list[frozenset[str]] = []
    stop = asyncio.Event()
    answers: list[Exception | None] = [None, sqlite3.OperationalError("database is locked"), None]

    async def reclaim(*, spare: frozenset[str], **_rest: Any) -> tuple[list[str], list[str]]:
        spared.append(spare)
        answer = answers[len(spared) - 1]
        if len(spared) == len(answers):
            stop.set()
        if answer is not None:
            raise answer
        return [], []

    job_queue.in_hand["01HQ", WORKER] = 0
    monkeypatch.setattr(job_queue, "reclaim", reclaim)
    async with asyncio.timeout(EVENTUALLY_SECONDS):
        await run_watchdog(job_queue, stop, stale_after=120, interval=0.01)
    assert spared == [{"01HQ"}, frozenset(), {"01HQ"}]


async def test_a_long_tool_run_keeps_its_job(job_queue: JobQueue) -> None:
    """A handler waiting on one tool for many times the stale limit beats all the while."""
    ending = asyncio.Event()

    async def tool(_context: JobContext) -> None:
        await ending.wait()

    register_handler("probe", tool, name="Test job")
    job_id = await job_queue.enqueue("probe", max_attempts=1)
    pool = WorkerPool(
        job_queue, concurrency=1, heartbeat_interval=0.05, watchdog_interval=0.05, stale_after=1
    )
    await pool.start()
    try:
        await wait_for_state(job_queue, job_id, JobState.RUNNING)
        await asyncio.sleep(2.5)
        ending.set()
        job = await wait_for_state(job_queue, job_id, JobState.DONE)
    finally:
        await pool.stop()
    assert job.attempts == 1
    assert job_queue.in_hand == {}


@pytest.mark.parametrize(
    ("error", "state", "attempts", "waits"),
    [
        (sqlite3.OperationalError("database is locked"), JobState.QUEUED, 0, True),
        (sqlite3.OperationalError("database or disk is full"), JobState.QUEUED, 0, True),
        (RuntimeError("the switch could not be read"), JobState.QUEUED, 1, True),
    ],
)
async def test_a_read_that_fails_before_the_handler_says_so_rather_than_stopped_responding(
    job_queue: JobQueue,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    state: JobState,
    attempts: int,
    waits: bool,
) -> None:
    job_id = await job_queue.enqueue(noop_handler())
    job = await job_queue.claim(WORKER)
    assert job is not None

    async def refusal(*_args: Any, **_kwargs: Any) -> None:
        raise error

    monkeypatch.setattr(job_queue.switchboard, "refusal", refusal)
    await WorkerPool(job_queue, concurrency=1)._run(job, WORKER)

    row = await job_queue.get(job_id)
    assert row is not None and (row.state, row.attempts) == (state, attempts)
    assert row.error is not None and str(error) in row.error
    assert (row.run_after is not None) is waits


async def test_a_stop_while_the_database_is_held_still_ends_the_workers(
    impatient: JobQueue,
) -> None:
    going = asyncio.Event()

    async def work(_context: JobContext) -> None:
        going.set()
        await asyncio.sleep(30)

    register_handler("probe", work, name="Test job")
    job_id = await impatient.enqueue("probe")
    pool = WorkerPool(impatient, concurrency=1, shutdown_grace=0.05, watchdog=False)
    await pool.start()
    await asyncio.wait_for(going.wait(), EVENTUALLY_SECONDS)
    with _another_program_writing(impatient), capture_logs() as logs:
        await pool.stop()
    assert [one["event"] for one in logs].count("jobs.pool.stop_unwritten") == 2
    assert logs[-1]["event"] == "jobs.pool.stop"
    row = await impatient.get(job_id)
    assert row is not None and row.state is JobState.RUNNING, "the next start takes it back"


async def test_a_stops_write_that_fails_another_way_is_raised(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken() -> list[str]:
        raise RuntimeError("no such table")

    monkeypatch.setattr(job_queue, "mark_stopping", broken)
    with pytest.raises(RuntimeError, match="no such table"):
        await WorkerPool(job_queue, concurrency=1).stop()


def _said_lost(logs: Sequence[Mapping[str, Any]]) -> bool:
    return any(one["event"] == "job.lost" for one in logs)


async def test_a_job_somebody_canceled_is_said_as_canceled_and_a_taken_one_as_taken(
    job_queue: JobQueue,
) -> None:
    going = asyncio.Event()

    async def work(_context: JobContext) -> None:
        going.set()
        await asyncio.sleep(30)

    register_handler("probe", work, name="Test job")
    whys: list[str] = []
    for canceled in (True, False):
        going.clear()
        job_id = await job_queue.enqueue("probe", {"canceled": canceled})
        pool = WorkerPool(
            job_queue,
            concurrency=1,
            heartbeat_interval=0.05,
            watchdog=False,
            shutdown_grace=0.05,
        )
        with capture_logs() as logs:
            await pool.start()
            try:
                await asyncio.wait_for(going.wait(), EVENTUALLY_SECONDS)
                if canceled:
                    await job_queue.cancel(job_id)
                else:
                    going.clear()
                    await job_queue.reclaim(stale_after=None, error="taken")
                await until(partial(_said_lost, logs), "the job is said lost")
            finally:
                await pool.stop()
        whys += [one["why"] for one in logs if one["event"] == "job.lost"][:1]
        await job_queue.cancel(job_id)
    assert whys == ["canceled", "taken"]
