# SPDX-License-Identifier: AGPL-3.0-or-later
"""A job handed back at a stop with the work it has left: one row, back in the line with its
attempt given back, its next run starting where the last one stopped."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator, Mapping
from typing import Any

import pytest

from sift.kernel import changes
from sift.kernel.changes import About, ChangeBus
from sift.kernel.jobs import (
    STOP_TO_HAND_BACK,
    Job,
    JobContext,
    JobQueue,
    JobState,
    WorkerPool,
    register_handler,
)
from sift.kernel.tests.jobs_helpers import noop_handler, wait_for_state
from sift.testing.eventually import EVENTUALLY_SECONDS

pytestmark = pytest.mark.usefixtures("clean_handlers")


async def test_a_job_handed_back_carries_its_work_left_and_its_attempt_back(
    job_queue: JobQueue,
) -> None:
    running = asyncio.Event()

    async def handler(context: JobContext) -> None:
        running.set()
        while True:  # polls on purpose: a handler hears the stop by reading `stopping()`
            if context.stopping() == STOP_TO_HAND_BACK:
                break
            await asyncio.sleep(0.01)
        await context.carry_forward({"left": ["b", "c"], "first": 2})

    register_handler("probe", handler, name="Test job")
    job_id = await job_queue.enqueue("probe", {"left": ["a", "b", "c"]}, max_attempts=1)
    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01)
    await pool.start()
    await asyncio.wait_for(running.wait(), timeout=EVENTUALLY_SECONDS)
    await pool.stop()

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state == JobState.QUEUED
    assert job.attempts == 0, "a hand back charges nothing"
    assert job.payload == {"left": ["b", "c"], "first": 2}
    rows = await job_queue._db.fetch_all("SELECT id FROM jobs")
    assert [row["id"] for row in rows] == [job_id], "still the one row"


async def test_what_a_job_keeps_as_it_ends_joins_what_it_was_asked(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    written: list[object] = []
    carry_forward = job_queue.carry_forward

    async def counted(job_id: str, worker_id: str, payload: Mapping[str, Any]) -> bool:
        written.append(payload)
        return await carry_forward(job_id, worker_id, payload)

    async def handler(context: JobContext) -> None:
        await context.keep({})
        assert written == [], "nothing to keep is no write"
        await context.keep({"title": "Deleted 2 files", "which": ["a", "b"]})

    monkeypatch.setattr(job_queue, "carry_forward", counted)
    register_handler("probe", handler, name="Test job")
    job_id = await job_queue.enqueue("probe", {"mode": "disk", "title": "Delete 2 files"})
    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01)
    await pool.start()
    try:
        job = await wait_for_state(job_queue, job_id, JobState.DONE)
    finally:
        await pool.stop()
    assert job.payload == {"mode": "disk", "title": "Deleted 2 files", "which": ["a", "b"]}
    assert len(written) == 1


async def test_a_payload_carried_forward_is_checked_as_a_new_one_is(job_queue: JobQueue) -> None:
    noop_handler("probe")
    job_id = await job_queue.enqueue("probe", {"left": ["a"]})
    with pytest.raises(ValueError, match="looks like a file path"):
        await job_queue.carry_forward(job_id, "nobody", {"left": ["C:/films/a.mp4"]})


async def test_a_carry_forward_from_a_worker_that_no_longer_holds_the_job_writes_nothing(
    job_queue: JobQueue,
) -> None:
    noop_handler("probe")
    job_id = await job_queue.enqueue("probe", {"left": ["a"]})
    assert await job_queue.carry_forward(job_id, "nobody", {"left": []}) is False
    job = await job_queue.get(job_id)
    assert job is not None and job.payload == {"left": ["a"]}


async def test_a_real_failure_of_a_single_attempt_job_still_fails_it(job_queue: JobQueue) -> None:
    async def handler(context: JobContext) -> None:
        raise RuntimeError("the disk said no")

    register_handler("probe", handler, name="Test job")
    job_id = await job_queue.enqueue("probe", {"left": ["a"]}, max_attempts=1)
    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01)
    await pool.start()
    try:
        job = await wait_for_state(job_queue, job_id, JobState.FAILED)
    finally:
        await pool.stop()
    assert job.payload == {"left": ["a"]}


async def test_a_canceled_job_may_still_say_how_far_it_got(job_queue: JobQueue) -> None:
    noop_handler("probe")
    job_id = await job_queue.enqueue("probe", {"left": ["a", "b"]})
    claimed = await job_queue.claim("worker")
    assert claimed is not None
    context = JobContext(job=claimed, worker_id="worker", queue=job_queue)
    await context.say_canceled({"left": ["b"]}, "Did 1 of 2.")
    running = await job_queue.get(job_id)
    assert running is not None
    assert (running.note, running.payload) == (None, {"left": ["a", "b"]}), "not while it runs"

    await job_queue.cancel(job_id)
    await context.say_canceled({"left": ["b"]}, "Did 1 of 2.")

    said = await job_queue.get(job_id)
    assert said is not None
    assert (said.state, said.note, said.payload) == (
        JobState.CANCELED,
        "Did 1 of 2.",
        {"left": ["b"]},
    )
    await job_queue.retry(job_id)
    assert await job_queue.say_on_canceled(job_id, {"left": []}, "Late.") is False


async def test_a_cancel_drops_the_note_of_the_moment_and_keeps_what_the_job_says_after(
    job_queue: JobQueue,
) -> None:
    noop_handler("probe")
    job_id = await job_queue.enqueue("probe", {"left": ["a", "b"]})
    claimed = await job_queue.claim("worker")
    assert claimed is not None
    context = JobContext(job=claimed, worker_id="worker", queue=job_queue)
    await context.set_note("Reading file 1 of 2.")

    await job_queue.cancel(job_id)

    dropped = await job_queue.get(job_id)
    assert dropped is not None
    assert (dropped.state, dropped.note) == (JobState.CANCELED, None)
    await context.say_canceled({}, "Did 1 of 2.")
    said = await job_queue.get(job_id)
    assert said is not None and said.note == "Did 1 of 2."


@pytest.mark.parametrize("everything", [False, True])
async def test_a_job_run_again_drops_what_the_run_before_it_said(
    everything: bool, job_queue: JobQueue
) -> None:
    """The row draws the lines kept with its work, so they go with the note; its title stays."""
    noop_handler("probe")
    job_id = await job_queue.enqueue("probe", {"left": ["a", "b"]})
    claimed = await job_queue.claim("worker")
    assert claimed is not None
    context = JobContext(job=claimed, worker_id="worker", queue=job_queue)
    await job_queue.cancel(job_id)
    said = {"title": [["#", 2, "", "", {}, []]], "note": ["Did 1."], "error": ["No."], "which": {}}
    await context.say_canceled({"left": ["b"], "said": said}, "Did 1 of 2.")

    if everything:
        await job_queue.retry_canceled()
    else:
        await job_queue.retry(job_id)

    again = await job_queue.claim("worker")
    assert again is not None
    assert (again.id, again.note) == (job_id, None)
    assert again.payload == {"left": ["b"], "said": {"title": said["title"]}}


@pytest.fixture
def told() -> Iterator[Callable[[], bool]]:
    """Whether Activity was told since the last ask that a task ended."""
    bus = ChangeBus()
    changes.listens(bus)
    watching = bus.subscribe("admin")
    try:
        yield lambda: About.ENDED in watching.take(as_admin=True).about
    finally:
        changes.listens(None)


async def test_a_tasks_end_is_told_apart_from_its_progress(
    job_queue: JobQueue, told: Callable[[], bool]
) -> None:
    noop_handler("probe")

    async def claimed(**options: Any) -> Job:
        await job_queue.enqueue("probe", {"left": ["a"]}, **options)
        job = await job_queue.claim("worker")
        assert job is not None
        return job

    done = await claimed()
    await job_queue.set_progress(done.id, "worker", 0.5)
    await job_queue.set_note(done.id, "worker", "Reading file 1 of 2.")
    assert not told(), "progress is no end"
    assert await job_queue.complete(done.id, "worker") and told()

    failed = await claimed(max_attempts=2)
    await job_queue.fail(failed.id, "worker", "No.")
    assert not told(), "it is tried again"
    again = await job_queue.claim("worker")
    assert again is not None and again.id == failed.id
    await job_queue.fail(failed.id, "worker", "No.")
    assert told()

    lost = await claimed(max_attempts=1)
    await job_queue.reclaim(stale_after=None, error="The worker stopped.")
    assert told()
    assert await job_queue.retry(lost.id) and not told()

    canceled = await job_queue.claim("worker")
    assert canceled is not None
    await job_queue.cancel(canceled.id)
    assert told()
    context = JobContext(job=canceled, worker_id="worker", queue=job_queue)
    await context.say_canceled({}, "Did 1 of 2.")
    assert told(), "what it had done is part of its end"
    await job_queue.record_settled("probe", {}, units=1, started_at=job_queue.now())
    assert told()


async def test_a_run_of_many_jobs_ends_once_with_its_last(
    job_queue: JobQueue, told: Callable[[], bool]
) -> None:
    """An import's thousands of files are not thousands of ends."""
    noop_handler("probe")
    noop_handler("step")
    heard: list[bool] = []
    # Told before the page is, which reads as soon as it hears.
    job_queue.listen_for_run_ends(lambda: heard.append(told()))
    top = await job_queue.enqueue("probe", {})
    walked = await job_queue.claim("worker")
    assert walked is not None
    steps = [await job_queue.enqueue("step", {"n": n}, parent_id=top) for n in range(2)]
    ends = []
    for job_id in (top, *steps):
        if job_id != top:
            step = await job_queue.claim("worker")
            assert step is not None and step.id == job_id
        assert await job_queue.complete(job_id, "worker")
        ends.append(told())

    assert ends == [False, False, True]
    assert heard == [False]


async def test_a_count_and_its_bar_are_written_together_and_no_more_often_than_a_bar(
    job_queue: JobQueue,
) -> None:
    """The words beside a bar say the bar's own number, so a step too soon for one writes neither."""
    noop_handler("probe")
    await job_queue.enqueue("probe", {})
    job = await job_queue.claim("worker")
    assert job is not None
    context = JobContext(job=job, worker_id="worker", queue=job_queue)

    async def row() -> tuple[float, str | None]:
        held = await job_queue.get(job.id)
        assert held is not None
        return held.progress, held.note

    await context.report_progress(0.25, "Read 1 of 4 files.")
    await context.report_progress(0.5, "Read 2 of 4 files.")
    assert await row() == (0.25, "Read 1 of 4 files.") and context.noted == "Read 1 of 4 files."

    await context.report_progress(1.0)
    assert await row() == (1.0, "Read 1 of 4 files."), "a bar alone leaves the words"
