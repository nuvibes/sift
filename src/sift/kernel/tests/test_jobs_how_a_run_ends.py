# SPDX-License-Identifier: AGPL-3.0-or-later
"""How a run that did not fail ends, as its handler says it: done, with nothing to do, in part, or
put off, which is no run at all."""

from __future__ import annotations

from collections.abc import Callable

import pytest

# The lines a run writes in History are this table's.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.jobs import (
    Ended,
    Ending,
    Job,
    JobContext,
    JobHeld,
    JobQueue,
    JobState,
    WorkerPool,
    register_handler,
)
from sift.kernel.tests.jobs_helpers import WORKER, drain, noop_handler
from sift.testing.eventually import until

pytestmark = [pytest.mark.usefixtures("clean_handlers"), pytest.mark.integration]


async def _run_one(queue: JobQueue, handler: Callable[[JobContext], object]) -> Job:
    register_handler("work", handler, name="Test job")  # type: ignore[arg-type]
    job_id = await queue.enqueue("work", {})
    pool = WorkerPool(queue, concurrency=1, poll_interval=0.01)
    await pool.start()
    try:
        await drain(queue)
    finally:
        await pool.stop()
    job = await queue.get(job_id)
    assert job is not None
    return job


@pytest.mark.parametrize("ending", [None, *Ending])
async def test_a_run_ends_as_its_handler_says_with_its_words_on_the_row(
    job_queue: JobQueue, ending: Ending | None
) -> None:
    async def handler(_context: JobContext) -> Ended:
        return Ended(ending, "What it did.")

    job = await _run_one(job_queue, handler)
    assert (job.state, job.ending, job.note) == (JobState.DONE, ending, "What it did.")


async def test_a_run_that_says_no_more_than_that_it_ended_keeps_the_note_it_wrote(
    job_queue: JobQueue,
) -> None:
    async def handler(context: JobContext) -> Ended:
        await context.set_note("Written on the way.")
        return Ended(Ending.PARTLY)

    job = await _run_one(job_queue, handler)
    assert (job.ending, job.note) == (Ending.PARTLY, "Written on the way.")


async def _claimed(queue: JobQueue, **more: object) -> str:
    job_id = await queue.enqueue("work", {}, **more)  # type: ignore[arg-type]
    job = await queue.claim(WORKER)
    assert job is not None and job.id == job_id
    return job_id


async def test_a_run_put_off_is_its_own_row_again_and_no_run(
    job_queue: JobQueue,
) -> None:
    """Neither done nor a line in History: it has not run."""

    async def handler(_context: JobContext) -> None:
        raise JobHeld("Waiting for the files.", retry_in=60, one_waits=True)

    register_handler("work", handler, name="Test job")
    job_queue.record_runs_of("work", task_id="duplicates", title="Find duplicates")
    job_id = await job_queue.enqueue("work", {})
    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01)
    await pool.start()
    try:
        await until(lambda: job_queue.put_off())
    finally:
        await pool.stop()
    job = await job_queue.get(job_id)
    assert job is not None
    assert (job.state, job.error, job.attempts) == (JobState.QUEUED, "Waiting for the files.", 0)
    assert job.run_after is not None
    assert await job_queue.counts() == {"queued": 1}
    said = "SELECT id FROM workbench_decisions WHERE verb = 'ran'"
    assert await job_queue._db.fetch_all(said) == []


async def test_a_run_put_off_leaves_the_work_to_the_one_that_was_asked_for_meanwhile(
    job_queue: JobQueue,
) -> None:
    noop_handler("work")
    held = await _claimed(job_queue)
    meanwhile = await job_queue.enqueue("work", {}, dedupe=True)
    assert await job_queue.hold(held, WORKER, "Waiting.", retry_in=60, one_waits=True)
    assert await job_queue.get(held) is None
    left = await job_queue.get(meanwhile)
    assert left is not None and left.state is JobState.QUEUED


async def test_a_run_put_off_stays_where_the_one_waiting_does_not_stand_for_it(
    job_queue: JobQueue,
) -> None:
    """Another request, a person's press, one with steps of its own, one that began a plan, and
    any hold that does not say so."""
    noop_handler("work")
    other = await _claimed(job_queue)
    await job_queue.enqueue("work", {"other": True})
    assert await job_queue.hold(other, WORKER, "Waiting.", retry_in=600, one_waits=True)
    assert await job_queue.get(other) is not None

    async with job_queue._db.write() as connection:
        await connection.execute("DELETE FROM jobs")
    pressed = await _claimed(job_queue, requested_by="somebody")
    planned = await _claimed(job_queue, priority=1)
    parent = await _claimed(job_queue, priority=1)
    plain = await _claimed(job_queue, priority=1)
    await job_queue.enqueue("work", {"step": 1}, parent_id=parent)
    await job_queue._db.execute(
        "INSERT INTO job_plan VALUES (?, 0, 'a.png', 1, 1, '', '')", (planned,)
    )
    await job_queue.enqueue("work", {})
    for one in (pressed, planned, parent):
        assert await job_queue.hold(one, WORKER, "Waiting.", retry_in=600, one_waits=True)
        assert await job_queue.get(one) is not None
    assert await job_queue.hold(plain, WORKER, "Waiting.", retry_in=600)
    assert await job_queue.get(plain) is not None
