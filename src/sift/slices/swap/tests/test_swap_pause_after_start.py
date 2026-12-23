# SPDX-License-Identifier: AGPL-3.0-or-later
"""A pause of all tasks pressed after Start, before a worker takes the swap's task, leaves it to run."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from sift.kernel.jobs import JobQueue, JobState, WorkerPool, register_handler
from sift.kernel.jobs.tuning import WAITED_ON_PRIORITY
from sift.kernel.tests.jobs_helpers import Recorder, wait_for_state
from sift.slices.swap.session import SWAP_SESSION, register_handlers

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_handlers")]


async def test_a_pause_of_all_tasks_after_start_leaves_the_swap_to_run(job_queue: JobQueue) -> None:
    swap, plain = Recorder(), Recorder()
    register_handlers(SimpleNamespace(task=swap.handler, time_left=None))  # type: ignore[arg-type]
    register_handler("plain_kind", plain.handler, name="Test job")
    held = await job_queue.enqueue("plain_kind", {})
    started = await job_queue.enqueue(
        SWAP_SESSION, {"session_id": "s"}, priority=WAITED_ON_PRIORITY, max_attempts=1
    )
    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01)
    pool.holding.hold()
    await pool.holding.kept()
    await pool.start()
    try:
        await wait_for_state(job_queue, started, JobState.DONE)
        await asyncio.sleep(0.1)
        assert swap.seen == [started] and plain.seen == []
        assert (await job_queue.get(held)).state is JobState.QUEUED  # type: ignore[union-attr]
    finally:
        await pool.stop()
