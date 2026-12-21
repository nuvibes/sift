# SPDX-License-Identifier: AGPL-3.0-or-later
"""A finished job whose settle meets a database held past the settle's patience keeps its work:
the write is tried until it lands, the watchdog leaves the row be meanwhile, and no attempt is
charged for a lock that was not the job's."""

from __future__ import annotations

import asyncio
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel (the error class only)
from typing import Any

import pytest

from sift.kernel.jobs import JobQueue, JobState, WorkerPool, retrying
from sift.kernel.tests.jobs_helpers import WORKER, noop_handler

pytestmark = [pytest.mark.usefixtures("clean_handlers"), pytest.mark.integration]


async def _claimed(job_queue: JobQueue) -> Any:
    job_id = await job_queue.enqueue(noop_handler())
    job = await job_queue.claim(WORKER)
    assert job is not None and job.id == job_id
    return job


def _held_for(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch, refusals: int, meanwhile: Any = None
) -> list[int]:
    """The settle's write refused as a held database would, `refusals` times, then let through;
    the settle's patience spent at once, so every refusal past the first is past it."""
    tries: list[int] = []
    real_complete = job_queue.complete

    async def complete(*args: Any, **kwargs: Any) -> bool:
        tries.append(1)
        if len(tries) <= refusals:
            if meanwhile is not None and len(tries) == 2:
                await meanwhile()
            raise sqlite3.OperationalError("database is locked")
        return await real_complete(*args, **kwargs)

    real_sleep = asyncio.sleep

    async def no_pause(_seconds: float) -> None:
        await real_sleep(0)

    monkeypatch.setattr(job_queue, "complete", complete)
    monkeypatch.setattr(retrying, "SETTLE_PATIENCE_SECONDS", 0.0)
    monkeypatch.setattr(asyncio, "sleep", no_pause)
    return tries


async def test_a_settle_held_past_its_patience_still_lands_uncharged(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = await _claimed(job_queue)
    tries = _held_for(job_queue, monkeypatch, refusals=5)

    assert await WorkerPool(job_queue, concurrency=1)._record(job, WORKER, None) == "done"

    row = await job_queue.get(job.id)
    assert row is not None and row.state is JobState.DONE and row.attempts == 1
    assert len(tries) == 6


async def test_the_watchdog_leaves_a_row_whose_settle_is_waiting(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = await _claimed(job_queue)
    reclaimed: list[tuple[list[str], list[str]]] = []

    async def watchdog() -> None:
        # Its quiet measured from a minute ahead: every running row is stale enough to take.
        reclaimed.append(await job_queue.reclaim(stale_after=-60, error="nobody answered"))

    _held_for(job_queue, monkeypatch, refusals=3, meanwhile=watchdog)

    assert await WorkerPool(job_queue, concurrency=1)._record(job, WORKER, None) == "done"

    assert reclaimed == [([], [])]
    row = await job_queue.get(job.id)
    assert row is not None and row.state is JobState.DONE and row.attempts == 1
