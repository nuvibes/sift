# SPDX-License-Identifier: AGPL-3.0-or-later
"""Work a person started and is watching is not held by a pause of every task pressed after it:
the pause holds everything else, a pause naming that work still holds it, and Resume is exact."""

from __future__ import annotations

import asyncio

import pytest

from sift.kernel.jobs import JobQueue, JobState, WorkerPool, register_handler
from sift.kernel.jobs.holding import Pause
from sift.kernel.jobs.registry import watched_job_types
from sift.kernel.tests.jobs_helpers import Recorder, drain, wait_for_state
from sift.testing.eventually import EVENTUALLY_SECONDS

pytestmark = pytest.mark.usefixtures("clean_handlers")


def test_a_pause_of_everything_holds_all_but_watched_work_and_a_pause_naming_it_holds_it() -> None:
    register_handler("watched_kind", Recorder().handler, name="Test job", watched=True)
    register_handler("plain_kind", Recorder().handler, name="Test job")

    assert watched_job_types() == {"watched_kind"}
    everything = Pause(everything=True)
    assert not everything.holds("watched_kind")
    assert everything.holds("plain_kind")
    assert everything.holds("nobody_registered_this")
    assert Pause(types=frozenset({"watched_kind"})).holds("watched_kind")
    assert not Pause().holds("plain_kind")


@pytest.mark.integration
async def test_a_paused_queue_still_runs_the_watched_work_waiting_and_nothing_else(
    job_queue: JobQueue,
) -> None:
    watched, plain = Recorder(), Recorder()
    register_handler("watched_kind", watched.handler, name="Test job", watched=True)
    register_handler("plain_kind", plain.handler, name="Test job")
    waiting = await job_queue.enqueue("watched_kind", {})
    held = await job_queue.enqueue("plain_kind", {})
    pool = WorkerPool(job_queue, concurrency=2, poll_interval=0.01)
    pool.holding.hold()
    await pool.start()
    try:
        await wait_for_state(job_queue, waiting, JobState.DONE)
        assert watched.seen == [waiting]
        await asyncio.sleep(0.1)
        assert plain.seen == []
        assert (await job_queue.get(held)).state is JobState.QUEUED  # type: ignore[union-attr]

        pool.holding.hold(["watched_kind"])
        named = await job_queue.enqueue("watched_kind", {"n": 2})
        await asyncio.sleep(0.1)
        assert watched.seen == [waiting], "a pause that names it holds it"
        assert (await job_queue.get(named)).state is JobState.QUEUED  # type: ignore[union-attr]

        pool.holding.release()
        pool.holding.release(["watched_kind"])
        await drain(job_queue)
        assert plain.seen == [held] and watched.seen == [waiting, named]
    finally:
        await pool.stop()


@pytest.mark.integration
async def test_watched_work_is_taken_while_every_worker_is_busy(job_queue: JobQueue) -> None:
    """A place of its own: work a person is watching never waits behind other work."""
    release = asyncio.Event()
    began = asyncio.Event()

    async def long_running(context: object) -> None:
        began.set()
        await release.wait()

    watched = Recorder()
    register_handler("plain_kind", long_running, name="Test job")
    register_handler("watched_kind", watched.handler, name="Test job", watched=True)
    await job_queue.enqueue("plain_kind", {})
    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01)
    await pool.start()
    try:
        await asyncio.wait_for(began.wait(), EVENTUALLY_SECONDS)
        # Older than the watched work, and still not what the kept worker takes.
        other = await job_queue.enqueue("plain_kind", {"n": 2})
        waiting = await job_queue.enqueue("watched_kind", {})
        await wait_for_state(job_queue, waiting, JobState.DONE)
        assert watched.seen == [waiting]
        assert (await job_queue.get(other)).state is JobState.QUEUED  # type: ignore[union-attr]
    finally:
        release.set()
        await pool.stop()
