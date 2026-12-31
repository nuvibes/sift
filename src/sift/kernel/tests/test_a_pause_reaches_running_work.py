# SPDX-License-Identifier: AGPL-3.0-or-later
"""A pause of a kind of work, or of every task, reaches what is running: it stops where it can, waits
like the rest, and Resume takes it up where it stopped."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from sift.kernel.jobs import (
    STOP_TO_PAUSE,
    JobContext,
    JobPaused,
    JobQueue,
    JobState,
    WorkerPool,
    register_handler,
)
from sift.kernel.jobs.holding import Pause
from sift.kernel.jobs.queue_settle import PAUSED_WITH_ITS_KIND
from sift.kernel.tests.test_jobs_pool import wait_until

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_handlers")]


class Long:
    """A job of several files that keeps the rest at a pause, as a delete does."""

    def __init__(self, files: int) -> None:
        self.files = files
        self.made: list[int] = []
        self.runs = 0

    async def handler(self, context: JobContext) -> None:
        self.runs += 1
        for one in range(int(context.payload.get("from") or 0), self.files):
            self.made.append(one)
            if len(self.made) == 2 and self.runs == 1:
                await wait_until(lambda: context.stopping() is not None)
            if context.stopping() == STOP_TO_PAUSE:
                await context.carry_forward({"from": one + 1}, "The rest is still to do.")


async def _state(queue: JobQueue, job_id: str) -> JobState:
    row = await queue.get(job_id)
    assert row is not None
    return row.state


@pytest.mark.parametrize("named", [None, ["long"]], ids=["every task", "its kind"])
async def test_a_pause_stops_a_running_job_between_two_files_and_resume_does_the_rest(
    job_queue: JobQueue, named: list[str] | None
) -> None:
    work = Long(5)
    register_handler("long", work.handler, name="Long")
    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01, heartbeat_interval=60)
    job_id = await job_queue.enqueue("long", {}, max_attempts=1)
    await pool.start()
    try:
        await wait_until(lambda: len(work.made) == 2)
        pool.holding.hold(named)
        await wait_until(lambda: not job_queue.in_hand)
        waiting = await job_queue.get(job_id)
        assert waiting is not None
        assert (waiting.state, waiting.attempts) == (JobState.QUEUED, 0)
        assert waiting.note == "The rest is still to do."
        await asyncio.sleep(0.05)
        assert work.made == [0, 1], "nothing of it runs while the pause holds"

        pool.holding.release(named)
        await wait_until(lambda: len(work.made) == 5)
        await wait_until(lambda: not job_queue.in_hand)
    finally:
        await pool.stop()
    assert work.made == [0, 1, 2, 3, 4], "each file once"
    assert await _state(job_queue, job_id) is JobState.DONE


async def _running(queue: JobQueue, job_type: str) -> str:
    async def nothing(_context: object) -> None:
        return None

    register_handler(job_type, nothing, name=job_type)
    job_id = await queue.enqueue(job_type, {})
    assert await queue.claim("w") is not None
    return job_id


async def _asked(queue: JobQueue, job_id: str) -> str | None:
    row = await queue._db.fetch_one("SELECT stop_wanted FROM jobs WHERE id = ?", (job_id,))
    assert row is not None
    word = row["stop_wanted"]
    return None if word is None else str(word)


async def test_a_resume_takes_back_only_what_a_pause_of_its_kind_asked(
    job_queue: JobQueue,
) -> None:
    """One task a person paused by its own row, one a benchmark paused, one a pause of every task
    did: Resume of every task lets go of the last alone, and of none still paused by its kind."""
    theirs = await _running(job_queue, "theirs")
    benchmark = await _running(job_queue, "benchmark")
    plain = await _running(job_queue, "plain")
    kind = await _running(job_queue, "kind")
    every = (theirs, benchmark, plain, kind)
    await job_queue.pause(theirs)
    await job_queue.pause(benchmark, for_benchmark=True)

    await job_queue.follow_the_pause(Pause(everything=True, types=frozenset({"kind"})))
    held = PAUSED_WITH_ITS_KIND
    assert [await _asked(job_queue, one) for one in every] == ["pause", "benchmark", held, held]
    await job_queue.follow_the_pause(Pause(types=frozenset({"kind"})))
    assert [await _asked(job_queue, one) for one in every] == ["pause", "benchmark", "resume", held]
    for one in every:
        assert await job_queue.pause_running(one, "w", "asked")
    assert [await _state(job_queue, one) for one in every] == [
        JobState.PAUSED,
        JobState.PAUSED,
        JobState.QUEUED,
        JobState.QUEUED,
    ]


async def test_a_job_that_fails_as_it_is_paused_with_its_kind_has_failed(
    job_queue: JobQueue,
) -> None:
    job_id = await _running(job_queue, "plain")
    await job_queue.follow_the_pause(Pause(everything=True))

    assert await job_queue.fail(job_id, "w", "no") is JobState.QUEUED
    row = await job_queue.get(job_id)
    assert row is not None and (row.attempts, row.error) == (1, "no")


async def test_a_job_claimed_as_its_kind_is_paused_does_not_begin(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran: list[str] = []

    async def handler(context: JobContext) -> None:
        ran.append(context.job.id)

    register_handler("late", handler, name="Late")
    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01, heartbeat_interval=60)
    real, paused = job_queue.claim, [False]

    async def claim(*args: object, **options: object) -> object:
        job = await real(*args, **options)  # type: ignore[arg-type]
        if job is not None and not paused[0]:
            paused[0] = True
            pool.holding.hold(["late"])
        return job

    monkeypatch.setattr(job_queue, "claim", claim)
    job_id = await job_queue.enqueue("late", {}, max_attempts=1)
    await pool.start()
    try:
        await wait_until(lambda: paused[0])
        await asyncio.sleep(0.1)
        row = await job_queue.get(job_id)
        assert row is not None
        assert (ran, row.state, row.attempts) == ([], JobState.QUEUED, 0)
        pool.holding.release(["late"])
        await wait_until(lambda: ran == [job_id])
    finally:
        await pool.stop()


async def test_a_handler_that_stops_after_its_pause_was_withdrawn_waits_its_turn(
    job_queue: JobQueue,
) -> None:
    job_id = await _running(job_queue, "plain")
    job = await job_queue.get(job_id)
    assert job is not None
    context = JobContext(job=job, worker_id="w", queue=job_queue)
    await job_queue.follow_the_pause(Pause(everything=True))
    await job_queue.follow_the_pause(Pause())
    with pytest.raises(JobPaused):
        await context.carry_forward({"from": 3})
    assert await job_queue.pause_running(job_id, "w", "asked")
    assert await _state(job_queue, job_id) is JobState.QUEUED


async def test_a_pause_of_one_row_pressed_in_the_same_moment_is_kept(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    job_id = await _running(job_queue, "plain")
    real = job_queue._db.fetch_all

    async def pressed_after_the_read(*args: Any) -> Any:
        rows = await real(*args)
        monkeypatch.setattr(job_queue._db, "fetch_all", real)
        await job_queue.pause(job_id)
        return rows

    monkeypatch.setattr(job_queue._db, "fetch_all", pressed_after_the_read)
    await job_queue.follow_the_pause(Pause(everything=True))
    assert await _asked(job_queue, job_id) == "pause"


async def test_a_pause_is_told_once_when_the_last_running_job_has_stopped(
    job_queue: JobQueue,
) -> None:
    """The totals of a paused import stood 38 files too high until the page's next read."""
    let_go = {"first": asyncio.Event(), "second": asyncio.Event()}

    async def until_let_go(context: JobContext) -> None:
        await let_go[context.job.type].wait()

    told: list[int] = []
    job_queue.listen_for_pauses(lambda: told.append(len(job_queue.in_hand)))
    for kind in let_go:
        register_handler(kind, until_let_go, name=kind)
        await job_queue.enqueue(kind, {})
    pool = WorkerPool(job_queue, concurrency=2, poll_interval=0.01, heartbeat_interval=60)
    await pool.start()
    try:
        await wait_until(lambda: len(job_queue.in_hand) == 2)
        pool.holding.hold()
        await pool.holding.kept()
        let_go["first"].set()
        await wait_until(lambda: len(job_queue.in_hand) == 1)
        assert told == [], "one still runs"
        let_go["second"].set()
        await wait_until(lambda: told == [0])
        pool.holding.release()
        await pool.holding.kept()
        assert told == [0], "a resume is no pause"
        pool.holding.hold()
        await pool.holding.kept()
        assert told == [0, 0], "with nothing running it has landed already"
    finally:
        await pool.stop()
