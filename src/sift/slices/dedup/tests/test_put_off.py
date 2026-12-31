# SPDX-License-Identifier: AGPL-3.0-or-later
"""A duplicates scan that waits for an import is not a run: no Done row, no line in History."""

from __future__ import annotations

import asyncio
import time

import pytest

from sift.kernel.jobs import Family, JobContext, JobQueue, WorkerPool, register_handler
from sift.kernel.tests.jobs_helpers import _state
from sift.slices.dedup.jobs import DEDUP_SCAN, register_handlers
from sift.slices.dedup.service import DedupService

pytestmark = pytest.mark.integration


async def test_a_scan_that_waits_for_an_import_leaves_no_finished_run(
    service: DedupService, job_queue: JobQueue, clean_handlers: None
) -> None:
    register_handlers(service=service)

    async def read(_context: JobContext) -> None:
        return None

    register_handler("reading", read, name="Reading", family=Family.SCAN)
    await _state(job_queue, await job_queue.enqueue("reading", {}), "blocked")
    await job_queue.enqueue(DEDUP_SCAN, {})
    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01)
    await pool.start()
    try:
        until = time.monotonic() + 20
        while time.monotonic() < until:
            rows = await job_queue._db.fetch_all(
                "SELECT state, run_after, error FROM jobs WHERE type = ?", (DEDUP_SCAN,)
            )
            if any(row["run_after"] is not None for row in rows):
                break
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.1)
    finally:
        await pool.stop()
    rows = await job_queue._db.fetch_all(
        "SELECT state, error FROM jobs WHERE type = ?", (DEDUP_SCAN,)
    )
    assert [tuple(row) for row in rows] == [
        ("queued", "Waiting for Sift to finish importing files.")
    ]
