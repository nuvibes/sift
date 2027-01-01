# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest

from sift.kernel.db import Database
from sift.kernel.jobs import (
    MAX_ERROR_CHARACTERS,
    JobQueue,
    JobState,
    WorkerPool,
    folded_state,
    recover,
    retrying,
    sweep,
)
from sift.kernel.jobs.queue_rows import UNLOCK_WAIT, WAITING_FOR_LOGIN, WAITS_FOR_A_SIGN_IN
from sift.kernel.tests.jobs_helpers import (
    OTHER_WORKER,
    WORKER,
    _a_job,
    noop_handler,
)
from sift.testing.fixtures import FakeClock

pytestmark = pytest.mark.usefixtures("clean_handlers")


@pytest.mark.integration
async def test_a_completed_job_is_done_and_finished(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler())
    await job_queue.claim(WORKER)

    assert await job_queue.complete(job_id, WORKER) is True

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.DONE
    assert job.progress == 1.0
    assert job.claimed_by is None


@pytest.mark.integration
async def test_a_failure_with_attempts_left_goes_back_in_the_queue(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler(), max_attempts=3)
    await job_queue.claim(WORKER)

    assert await job_queue.fail(job_id, WORKER, "it broke") is JobState.QUEUED

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.QUEUED
    assert job.attempts == 1
    assert job.error == "it broke"


@pytest.mark.integration
async def test_a_failure_that_waits_lands_queued_for_later_and_a_last_one_does_not(
    job_queue: JobQueue,
) -> None:
    kind = noop_handler()
    job_id = await job_queue.enqueue(kind, max_attempts=2)
    await job_queue.claim(WORKER)
    assert await job_queue.fail(job_id, WORKER, "dropped", retry_in=30) is JobState.QUEUED
    job = await job_queue.get(job_id)
    assert job is not None and job.run_after == job.updated_at + 30
    plain = await job_queue.enqueue(kind, max_attempts=1)
    await job_queue.claim(WORKER)
    assert await job_queue.fail(plain, WORKER, "gone", retry_in=30) is JobState.FAILED
    last = await job_queue.get(plain)
    assert last is not None and last.run_after is None, "a failed job waits for nothing"


@pytest.mark.integration
async def test_a_job_that_runs_out_of_attempts_fails(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler(), max_attempts=2)

    await job_queue.claim(WORKER)
    assert await job_queue.fail(job_id, WORKER, "once") is JobState.QUEUED
    await job_queue.claim(WORKER)
    assert await job_queue.fail(job_id, WORKER, "twice") is JobState.FAILED

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.attempts == 2
    assert job.state is JobState.FAILED


@pytest.mark.integration
async def test_a_failure_no_retry_can_fix_does_not_get_retried(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler(), max_attempts=5)
    await job_queue.claim(WORKER)

    assert await job_queue.fail(job_id, WORKER, "gone", permanent=True) is JobState.FAILED

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.FAILED
    assert job.attempts == 1


@pytest.mark.integration
async def test_the_claim_clears_the_previous_run_s_error(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler())
    await job_queue.claim(WORKER)
    await job_queue.fail(job_id, WORKER, "the first time")

    claimed = await job_queue.claim(WORKER)

    assert claimed is not None
    assert claimed.error is None


@pytest.mark.integration
async def test_a_job_can_be_cancelled_while_queued(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler())

    assert await job_queue.cancel(job_id) == [job_id]

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.CANCELED
    assert await job_queue.claim(WORKER) is None


@pytest.mark.integration
async def test_a_job_can_be_cancelled_while_running(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler())
    await job_queue.claim(WORKER)

    assert await job_queue.cancel(job_id) == [job_id]

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.CANCELED


@pytest.mark.integration
async def test_a_finished_job_cannot_be_cancelled(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler())
    await job_queue.claim(WORKER)
    await job_queue.complete(job_id, WORKER)

    assert await job_queue.cancel(job_id) == []

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.DONE


@pytest.mark.integration
async def test_cancelling_a_job_that_does_not_exist_does_nothing(job_queue: JobQueue) -> None:
    assert await job_queue.cancel("01HQNOSUCHJOB0000000000000") == []


@pytest.mark.integration
async def test_a_failed_job_can_be_retried_with_a_fresh_set_of_attempts(
    job_queue: JobQueue,
) -> None:
    job_id = await job_queue.enqueue(noop_handler(), max_attempts=1)
    await job_queue.claim(WORKER)
    await job_queue.fail(job_id, WORKER, "it broke")

    assert await job_queue.retry(job_id) is True

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.QUEUED
    assert job.attempts == 0
    assert job.error is None
    assert await job_queue.claim(WORKER) is not None


@pytest.mark.integration
async def test_a_cancelled_job_can_be_retried(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler())
    await job_queue.cancel(job_id)

    assert await job_queue.retry(job_id) is True

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.QUEUED


@pytest.mark.integration
async def test_a_running_job_cannot_be_retried_out_from_under_its_worker(
    job_queue: JobQueue,
) -> None:
    job_id = await job_queue.enqueue(noop_handler())
    await job_queue.claim(WORKER)

    assert await job_queue.retry(job_id) is False

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.RUNNING


@pytest.mark.integration
async def test_everything_that_failed_can_be_put_back_in_one_go(job_queue: JobQueue) -> None:
    handler = noop_handler()
    failed = []
    for _ in range(3):
        job_id = await job_queue.enqueue(handler, max_attempts=1)
        await job_queue.claim(WORKER)
        await job_queue.fail(job_id, WORKER, "it broke")
        failed.append(job_id)

    assert (await job_queue.retry_failed()).rows == 3

    for job_id in failed:
        job = await job_queue.get(job_id)
        assert job is not None
        assert job.state is JobState.QUEUED
        assert job.attempts == 0
        assert job.error is None


@pytest.mark.integration
async def test_putting_the_failures_back_leaves_everything_else_alone(job_queue: JobQueue) -> None:
    handler = noop_handler()
    stopped = await job_queue.enqueue(handler)
    await job_queue.cancel(stopped)

    running = await job_queue.enqueue(handler)
    await job_queue.claim(WORKER)

    broken = await job_queue.enqueue(handler, max_attempts=1)
    await job_queue.claim(WORKER)
    await job_queue.fail(broken, WORKER, "it broke")

    assert (await job_queue.retry_failed()).rows == 1

    async def state_of(job_id: str) -> JobState:
        job = await job_queue.get(job_id)
        assert job is not None
        return job.state

    assert await state_of(stopped) is JobState.CANCELED
    assert await state_of(running) is JobState.RUNNING
    assert await state_of(broken) is JobState.QUEUED


@pytest.mark.integration
async def test_everything_that_was_stopped_can_be_started_again(job_queue: JobQueue) -> None:
    handler = noop_handler()
    stopped = [await job_queue.enqueue(handler) for _ in range(3)]
    assert (await job_queue.cancel_everything()).rows == 3

    assert (await job_queue.retry_canceled()).rows == 3

    for job_id in stopped:
        job = await job_queue.get(job_id)
        assert job is not None
        assert job.state is JobState.QUEUED
        assert job.attempts == 0
    assert await job_queue.claim(WORKER) is not None


@pytest.mark.integration
async def test_starting_what_was_stopped_leaves_the_failures_where_they_are(
    job_queue: JobQueue,
) -> None:
    handler = noop_handler()
    stopped = await job_queue.enqueue(handler)
    await job_queue.cancel(stopped)

    broken = await job_queue.enqueue(handler, max_attempts=1)
    await job_queue.claim(WORKER)
    await job_queue.fail(broken, WORKER, "it broke")

    assert (await job_queue.retry_canceled()).rows == 1

    async def state_of(job_id: str) -> JobState:
        job = await job_queue.get(job_id)
        assert job is not None
        return job.state

    assert await state_of(stopped) is JobState.QUEUED
    assert await state_of(broken) is JobState.FAILED


@pytest.mark.integration
async def test_starting_what_was_stopped_when_nothing_was_is_not_an_error(
    job_queue: JobQueue,
) -> None:
    assert (await job_queue.retry_canceled()).rows == 0


@pytest.mark.integration
async def test_the_run_is_not_pinned_by_work_that_is_waiting_for_a_time(
    temp_db: Database,
) -> None:
    await temp_db.initialize_schema()
    queue = JobQueue(temp_db, summary_fresh_for=0)
    handler = noop_handler()
    tomorrow = await queue.enqueue(handler, run_after=int(time.time()) + 86_400)
    assert tomorrow is not None

    summary = await queue.work_summary()

    assert summary.since is None, "a job waiting for a time started a run on its own"

    now_job = await queue.enqueue(handler)
    assert now_job is not None
    started = await queue.work_summary()
    assert started.since is not None


@pytest.mark.integration
async def test_the_whole_table_is_not_scanned_once_per_read(temp_db: Database) -> None:
    clock = FakeClock(1000)
    await temp_db.initialize_schema()
    queue = JobQueue(temp_db, clock=clock.now, summary_fresh_for=5)
    handler = noop_handler()

    await queue.enqueue(handler)
    first = await queue.work_summary()
    assert first.states[handler]["queued"] == 1

    await queue.enqueue(handler)
    held = await queue.work_summary()
    assert held.states[handler]["queued"] == 1, "the summary was recomputed on every read"

    clock.advance(5)
    fresh = await queue.work_summary()
    assert fresh.states[handler]["queued"] == 2, "the summary never went stale, so it never updates"


@pytest.mark.integration
async def test_the_run_counts_this_batch_and_not_the_whole_table(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    clock = FakeClock(1000)
    queue = JobQueue(temp_db, clock=clock.now)
    handler = noop_handler()

    for _ in range(2):
        old_job = await queue.enqueue(handler)
        await queue.claim(WORKER)
        await queue.complete(old_job, WORKER)

    quiet = await queue.work_summary()
    assert quiet.since is None
    assert quiet.run[handler].done == 0, "a finished batch is still being counted as a run"
    assert quiet.states[handler]["done"] == 2

    clock.advance(3600)
    fresh = await queue.enqueue(handler)
    await queue.claim(WORKER)
    await queue.complete(fresh, WORKER)
    await queue.enqueue(handler)

    summary = await queue.work_summary()

    assert summary.run[handler].done == 1
    assert summary.run[handler].outstanding == 1
    assert summary.states[handler]["done"] == 3


@pytest.mark.integration
async def test_clearing_the_stopped_ones_takes_a_whole_tree(job_queue: JobQueue) -> None:
    noop_handler("scan")
    noop_handler("probe")
    parent = await job_queue.enqueue("scan")
    child = await job_queue.enqueue("probe", parent_id=parent)
    await job_queue.enqueue("probe", parent_id=child)
    await job_queue.cancel(parent)

    assert (await job_queue.clear_canceled()).rows == 3

    assert await job_queue.counts() == {}
    assert await job_queue.get(parent) is None


@pytest.mark.integration
async def test_clearing_the_stopped_ones_leaves_the_other_piles_alone(job_queue: JobQueue) -> None:
    handler = noop_handler()
    stopped = await job_queue.enqueue(handler)
    await job_queue.cancel(stopped)

    broken = await job_queue.enqueue(handler, max_attempts=1)
    await job_queue.claim(WORKER)
    await job_queue.fail(broken, WORKER, "it broke")

    noop_handler("scan")
    kept = await job_queue.enqueue("scan")
    taken = await job_queue.claim(WORKER)
    assert taken is not None and taken.id == kept
    finished = await job_queue.enqueue(handler, parent_id=kept)
    taken = await job_queue.claim(WORKER)
    assert taken is not None and taken.id == finished
    await job_queue.complete(finished, WORKER)
    await job_queue.cancel(kept)

    assert (await job_queue.clear_canceled()).rows == 1

    assert await job_queue.get(stopped) is None
    assert await job_queue.get(broken) is not None
    assert await job_queue.get(finished) is not None
    assert await job_queue.get(kept) is not None


@pytest.mark.integration
async def test_clearing_the_stopped_ones_when_there_are_none_is_not_an_error(
    job_queue: JobQueue,
) -> None:
    assert (await job_queue.clear_canceled()).rows == 0


@pytest.mark.integration
async def test_putting_the_failures_back_when_there_are_none_is_not_an_error(
    job_queue: JobQueue,
) -> None:
    assert (await job_queue.retry_failed()).rows == 0


@pytest.mark.integration
@pytest.mark.regression
async def test_a_worker_cannot_finish_a_job_that_was_taken_from_it(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler())
    await job_queue.claim(WORKER)

    await job_queue.reclaim(stale_after=None, error="hung")
    await job_queue.claim(OTHER_WORKER)

    assert await job_queue.complete(job_id, WORKER) is False
    assert await job_queue.fail(job_id, WORKER, "late") is None
    assert await job_queue.block(job_id, WORKER, "late") is False
    assert await job_queue.heartbeat(job_id, WORKER) is False
    assert await job_queue.set_progress(job_id, WORKER, 0.5) is False

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.RUNNING
    assert job.claimed_by == OTHER_WORKER


@pytest.mark.integration
async def test_a_worker_cannot_finish_a_job_it_never_claimed(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler())

    assert await job_queue.complete(job_id, WORKER) is False


@pytest.mark.integration
async def test_the_owning_worker_heartbeats_and_reports_progress(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler())
    await job_queue.claim(WORKER)

    assert await job_queue.heartbeat(job_id, WORKER) is True
    assert await job_queue.set_progress(job_id, WORKER, 0.25) is True

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.progress == 0.25


@pytest.mark.integration
async def test_a_job_says_how_many_files_it_is_about_and_is_weighed_by_them(
    job_queue: JobQueue,
) -> None:
    job_type = noop_handler("scan")
    job_id = await job_queue.enqueue(job_type)
    await job_queue.claim(WORKER)

    job = await job_queue.get(job_id)
    assert job is not None and job.units == 1, "an ordinary job is about one file"
    assert await job_queue.set_units(job_id, WORKER, 174) is True
    await job_queue.set_progress(job_id, WORKER, 0.5)

    job = await job_queue.get(job_id)
    assert job is not None and job.units == 174
    summary = await job_queue.work_summary()
    assert summary.run[job_type].left_units == pytest.approx(87.0)


@pytest.mark.integration
async def test_only_the_owning_worker_may_say_how_many_files(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler())
    await job_queue.claim(WORKER)
    assert await job_queue.set_units(job_id, "somebody-else", 5) is False


@pytest.mark.integration
async def test_a_waiting_job_is_told_its_files_and_a_claimed_one_is_not(
    job_queue: JobQueue,
) -> None:
    job_type = noop_handler("scan")
    job_id = await job_queue.enqueue(job_type)

    assert await job_queue.set_waiting_units(job_id, 120) is True
    summary = await job_queue.work_summary()
    assert summary.run[job_type].left_units == pytest.approx(120.0)

    await job_queue.claim(WORKER)
    assert await job_queue.set_waiting_units(job_id, 7) is False
    job = await job_queue.get(job_id)
    assert job is not None and job.units == 120


@pytest.mark.integration
@pytest.mark.parametrize(("given_", "stored"), [(-1.0, 0.0), (2.0, 1.0), (0.5, 0.5)])
async def test_progress_stays_between_nothing_and_everything(
    job_queue: JobQueue, given_: float, stored: float
) -> None:
    job_id = await job_queue.enqueue(noop_handler())
    await job_queue.claim(WORKER)

    await job_queue.set_progress(job_id, WORKER, given_)

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.progress == stored


@pytest.mark.integration
async def test_a_job_that_needs_a_login_waits_instead_of_failing(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler("download"), max_attempts=3)
    await job_queue.claim(WORKER)

    assert await job_queue.block(job_id, WORKER, "nobody is logged in") is True

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.BLOCKED
    assert job.attempts == 0


@pytest.mark.integration
async def test_a_blocked_job_is_not_claimable(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler("download"))
    await job_queue.claim(WORKER)
    await job_queue.block(job_id, WORKER, "nobody is logged in")

    assert await job_queue.claim(OTHER_WORKER) is None


@pytest.mark.integration
async def test_logging_in_returns_blocked_jobs_to_the_queue(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler("download"))
    await job_queue.claim(WORKER)
    await job_queue.block(job_id, WORKER, "nobody is logged in")

    assert await job_queue.unblock() == [job_id]

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.QUEUED
    assert job.error is None
    assert await job_queue.claim(WORKER) is not None


@pytest.mark.integration
async def test_blocking_and_unblocking_forever_never_exhausts_the_attempts(
    job_queue: JobQueue,
) -> None:
    job_id = await job_queue.enqueue(noop_handler("download"), max_attempts=3)

    for _ in range(10):
        await job_queue.claim(WORKER)
        await job_queue.block(job_id, WORKER, "nobody is logged in")
        await job_queue.unblock()

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.QUEUED
    assert job.attempts == 0


@pytest.mark.integration
async def test_unblocking_one_kind_of_work_leaves_the_rest_parked(job_queue: JobQueue) -> None:
    scan = await job_queue.enqueue(noop_handler("face_scan"))
    login = await job_queue.enqueue(noop_handler("download"))
    for job_id in (scan, login):
        await job_queue.claim(WORKER)
        await job_queue.block(job_id, WORKER, "waiting")

    assert await job_queue.unblock(job_type="face_scan") == [scan]

    released = await job_queue.get(scan)
    parked = await job_queue.get(login)
    assert released is not None and released.state is JobState.QUEUED
    assert parked is not None and parked.state is JobState.BLOCKED
    assert parked.error == "waiting"


@pytest.mark.integration
async def test_unblocking_by_what_is_waited_for_leaves_the_rest_parked(job_queue: JobQueue) -> None:
    waits = {
        "models": "The models aren't downloaded yet.",
        "lookup": f"{UNLOCK_WAIT}the AcoustID key.",
        "older": WAITING_FOR_LOGIN,
    }
    ids = {kind: await job_queue.enqueue(noop_handler(kind)) for kind in waits}
    for _ in waits:
        job = await job_queue.claim(WORKER)
        assert job is not None
        await job_queue.block(job.id, WORKER, waits[job.type])

    released = [
        one for words in WAITS_FOR_A_SIGN_IN for one in await job_queue.unblock(waiting_for=words)
    ]

    assert released == [ids["lookup"], ids["older"]]
    parked = await job_queue.get(ids["models"])
    assert parked is not None and parked.state is JobState.BLOCKED
    assert await job_queue.unblock(waiting_for=waits["models"]) == [ids["models"]]


@pytest.mark.integration
async def test_unblocking_with_nothing_blocked_does_nothing(job_queue: JobQueue) -> None:
    assert await job_queue.unblock() == []


@pytest.mark.integration
async def test_a_blocked_job_can_be_cancelled(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler("download"))
    await job_queue.claim(WORKER)
    await job_queue.block(job_id, WORKER, "nobody is logged in")

    assert await job_queue.cancel(job_id) == [job_id]


@pytest.mark.integration
async def test_boot_recovery_puts_a_running_job_back(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler())
    await job_queue.claim(WORKER)

    requeued, failed = await recover(job_queue)

    assert requeued == [job_id]
    assert failed == []

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.QUEUED
    assert job.claimed_by is None
    assert job.heartbeat_at is None
    assert job.attempts == 1


@pytest.mark.integration
async def test_an_orderly_stop_cut_short_charges_no_attempt_and_the_next_claim_clears_the_note(
    job_queue: JobQueue,
) -> None:
    job_id = await job_queue.enqueue(noop_handler())
    await job_queue.claim(WORKER)
    assert await job_queue.mark_stopping() == [job_id]

    requeued, failed = await recover(job_queue)

    assert requeued == [job_id] and failed == []
    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.QUEUED
    assert job.attempts == 0

    await job_queue.claim(WORKER)
    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.RUNNING
    assert job.note is None
    assert job.attempts == 1


@pytest.mark.integration
async def test_a_stop_an_earlier_version_marked_is_handed_back_too(temp_db: Database) -> None:
    queue = JobQueue(temp_db)
    await temp_db.initialize_schema()
    job_id = await queue.enqueue(noop_handler())
    await queue.claim(WORKER)
    earlier = "Sift was stopping while this ran; if it did not finish, it is queued again."
    async with temp_db.write() as connection:
        await connection.execute("UPDATE jobs SET note = ? WHERE id = ?", (earlier, job_id))

    assert await queue.refund_stopped() == [job_id]


@pytest.mark.integration
async def test_boot_recovery_leaves_finished_and_waiting_jobs_alone(job_queue: JobQueue) -> None:
    done = await job_queue.enqueue(noop_handler())
    await job_queue.claim(WORKER)
    await job_queue.complete(done, WORKER)

    blocked = await job_queue.enqueue(noop_handler("download"))
    await job_queue.claim(WORKER)
    await job_queue.block(blocked, WORKER, "nobody is logged in")

    await recover(job_queue)

    assert await job_queue.counts() == {"done": 1, "blocked": 1}


@pytest.mark.integration
async def test_boot_recovery_with_nothing_running_is_a_no_op(job_queue: JobQueue) -> None:
    assert await recover(job_queue) == ([], [])


@pytest.mark.integration
async def test_an_orderly_shutdown_hands_a_running_job_back_without_charging_it(
    job_queue: JobQueue,
) -> None:
    job_id = await job_queue.enqueue(noop_handler())
    await job_queue.claim(WORKER)

    released = await job_queue.release_running()

    assert released == [job_id]
    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.QUEUED
    assert job.claimed_by is None
    assert job.heartbeat_at is None
    assert job.attempts == 0, "a restart is not an attempt"
    assert job.note is not None


@pytest.mark.integration
async def test_a_job_survives_more_restarts_than_it_has_attempts(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler(), max_attempts=3)

    for _ in range(5):
        await job_queue.claim(WORKER)
        await job_queue.release_running()

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.QUEUED
    assert job.attempts == 0


@pytest.mark.integration
async def test_handing_back_leaves_finished_and_waiting_jobs_alone(job_queue: JobQueue) -> None:
    done = await job_queue.enqueue(noop_handler())
    await job_queue.claim(WORKER)
    await job_queue.complete(done, WORKER)

    blocked = await job_queue.enqueue(noop_handler("download"))
    await job_queue.claim(WORKER)
    await job_queue.block(blocked, WORKER, "nobody is logged in")

    assert await job_queue.release_running() == []
    assert await job_queue.counts() == {"done": 1, "blocked": 1}


@pytest.mark.integration
async def test_a_worker_cannot_report_on_a_job_that_was_handed_back(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler())
    await job_queue.claim(WORKER)
    await job_queue.release_running()

    assert await job_queue.complete(job_id, WORKER) is False

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.QUEUED


@pytest.mark.integration
async def test_a_job_can_say_what_it_did(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler())
    await job_queue.claim(WORKER)

    assert await job_queue.set_note(job_id, WORKER, "Nothing to do.") is True

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.note == "Nothing to do."


@pytest.mark.integration
async def test_a_note_from_a_worker_that_no_longer_holds_the_job_lands_on_nothing(
    job_queue: JobQueue,
) -> None:
    job_id = await job_queue.enqueue(noop_handler())
    await job_queue.claim(WORKER)

    assert await job_queue.set_note(job_id, "somebody-else", "I did this") is False

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.note is None


@pytest.mark.integration
async def test_a_note_is_scrubbed_the_way_an_error_is(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler())
    await job_queue.claim(WORKER)

    await job_queue.set_note(job_id, WORKER, f"Swept {Path.home()}/Library and found nothing")

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.note is not None
    assert str(Path.home()) not in job.note


@pytest.mark.integration
async def test_a_job_that_takes_the_process_down_every_time_eventually_fails(
    job_queue: JobQueue,
) -> None:
    job_id = await job_queue.enqueue(noop_handler(), max_attempts=2)

    for _ in range(2):
        await job_queue.claim(WORKER)
        await recover(job_queue)

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.FAILED
    assert job.error == "Sift was restarted while this task was running"


@pytest.mark.integration
async def test_the_watchdog_takes_back_a_job_whose_worker_went_quiet(temp_db: Database) -> None:
    clock = FakeClock()
    queue = JobQueue(temp_db, clock=clock.now)
    await temp_db.initialize_schema()
    job_id = await queue.enqueue(noop_handler())
    await queue.claim(WORKER)

    clock.advance(300)
    await sweep(queue, stale_after=120)

    job = await queue.get(job_id)
    assert job is not None
    assert job.state is JobState.QUEUED


@pytest.mark.integration
async def test_the_watchdog_leaves_a_job_that_is_merely_slow(temp_db: Database) -> None:
    clock = FakeClock()
    queue = JobQueue(temp_db, clock=clock.now)
    await temp_db.initialize_schema()
    job_id = await queue.enqueue(noop_handler())
    await queue.claim(WORKER)

    clock.advance(60)
    await queue.heartbeat(job_id, WORKER)
    clock.advance(60)
    await sweep(queue, stale_after=120)

    job = await queue.get(job_id)
    assert job is not None
    assert job.state is JobState.RUNNING
    assert job.claimed_by == WORKER


@pytest.mark.integration
async def test_a_hung_job_eventually_fails_rather_than_hanging_the_next_worker(
    temp_db: Database,
) -> None:
    clock = FakeClock()
    queue = JobQueue(temp_db, clock=clock.now)
    await temp_db.initialize_schema()
    job_id = await queue.enqueue(noop_handler(), max_attempts=2)

    for _ in range(2):
        await queue.claim(WORKER)
        clock.advance(300)
        await sweep(queue, stale_after=120)

    job = await queue.get(job_id)
    assert job is not None
    assert job.state is JobState.FAILED
    assert job.error == "This task stopped responding, so Sift canceled it."


@pytest.mark.integration
async def test_a_watchdog_sweep_with_nothing_stale_is_a_no_op(job_queue: JobQueue) -> None:
    await job_queue.enqueue(noop_handler())

    await sweep(job_queue)

    assert await job_queue.counts() == {"queued": 1}


async def run_one(queue: JobQueue, job_id: str, *, outcome: str = "done") -> None:
    claimed = await queue.claim(WORKER)
    assert claimed is not None
    assert claimed.id == job_id
    if outcome == "done":
        await queue.complete(job_id, WORKER)
    else:
        await queue.fail(job_id, WORKER, outcome)


@pytest.mark.integration
async def test_a_parent_s_progress_is_its_own_and_its_children_are_counted_apart(
    job_queue: JobQueue,
) -> None:
    noop_handler("scan")
    noop_handler("probe")
    parent = await job_queue.enqueue("scan", {"root_id": "01HQ"})
    children = [
        await job_queue.enqueue("probe", {"n": index}, parent_id=parent) for index in range(4)
    ]

    await run_one(job_queue, parent)

    parent_job = await job_queue.get(parent)
    assert parent_job is not None
    assert parent_job.state is JobState.DONE
    assert parent_job.progress == 1.0

    for child in children[:2]:
        await run_one(job_queue, child)

    parent_job = await job_queue.get(parent)
    assert parent_job is not None
    assert parent_job.progress == 1.0
    counted = (await job_queue.step_counts([parent]))[parent]
    assert counted.by_state == {"done": 2, "queued": 2}


@pytest.mark.integration
async def test_a_child_that_fails_still_counts_towards_the_parent_s_progress(
    job_queue: JobQueue,
) -> None:
    noop_handler("scan")
    noop_handler("probe")
    parent = await job_queue.enqueue("scan")
    good = await job_queue.enqueue("probe", parent_id=parent, max_attempts=1)
    bad = await job_queue.enqueue("probe", parent_id=parent, max_attempts=1)

    await run_one(job_queue, parent)
    await run_one(job_queue, good)
    await run_one(job_queue, bad, outcome="corrupt")

    parent_job = await job_queue.get(parent)
    assert parent_job is not None
    assert parent_job.progress == 1.0


@pytest.mark.integration
async def test_a_child_that_is_retried_is_counted_again_and_leaves_its_parent_alone(
    job_queue: JobQueue,
) -> None:
    noop_handler("scan")
    noop_handler("probe")
    parent = await job_queue.enqueue("scan")
    child = await job_queue.enqueue("probe", parent_id=parent, max_attempts=1)

    await run_one(job_queue, parent)
    await run_one(job_queue, child, outcome="corrupt")

    parent_job = await job_queue.get(parent)
    assert parent_job is not None
    assert parent_job.progress == 1.0

    await job_queue.retry(child)

    parent_job = await job_queue.get(parent)
    assert parent_job is not None
    assert parent_job.progress == 1.0
    assert (await job_queue.step_counts([parent]))[parent].by_state == {"queued": 1}


@pytest.mark.integration
async def test_cancelling_a_parent_cancels_everything_under_it(job_queue: JobQueue) -> None:
    noop_handler("scan")
    noop_handler("probe")
    parent = await job_queue.enqueue("scan")
    child = await job_queue.enqueue("probe", parent_id=parent)
    grandchild = await job_queue.enqueue("probe", parent_id=child)

    canceled = await job_queue.cancel(parent)

    assert set(canceled) == {parent, child, grandchild}
    assert await job_queue.counts() == {"canceled": 3}


@pytest.mark.integration
async def test_stopping_a_pass_whose_head_had_finished_calls_the_head_off_too(
    job_queue: JobQueue,
) -> None:
    noop_handler("scan")
    noop_handler("probe")
    head = await job_queue.enqueue("scan")
    await job_queue.claim(WORKER)
    waiting = await job_queue.enqueue("probe", parent_id=head)
    await job_queue.complete(head, WORKER)

    assert await job_queue.cancel(head) == [waiting]

    stopped = await job_queue.get(head)
    assert stopped is not None and stopped.state is JobState.CANCELED
    assert folded_state(stopped.state, {"canceled": 1}) is JobState.CANCELED


@pytest.mark.integration
async def test_a_pass_that_had_finished_is_not_called_off_by_a_stop(job_queue: JobQueue) -> None:
    noop_handler("scan")
    noop_handler("probe")
    head = await job_queue.enqueue("scan")
    await job_queue.claim(WORKER)
    step = await job_queue.enqueue("probe", parent_id=head)
    await job_queue.complete(head, WORKER)
    await job_queue.claim(WORKER)
    await job_queue.complete(step, WORKER)

    assert await job_queue.cancel(head) == []

    finished = await job_queue.get(head)
    assert finished is not None and finished.state is JobState.DONE


@pytest.mark.integration
async def test_cancelling_a_child_leaves_its_parent_alone(job_queue: JobQueue) -> None:
    noop_handler("scan")
    noop_handler("probe")
    parent = await job_queue.enqueue("scan")
    child = await job_queue.enqueue("probe", parent_id=parent)

    assert await job_queue.cancel(child) == [child]

    parent_job = await job_queue.get(parent)
    assert parent_job is not None
    assert parent_job.state is JobState.QUEUED
    assert parent_job.progress == 0.0
    assert (await job_queue.step_counts([parent]))[parent].by_state == {"canceled": 1}


@pytest.mark.integration
async def test_children_are_listed_oldest_first(temp_db: Database) -> None:
    clock = FakeClock()
    queue = JobQueue(temp_db, clock=clock.now)
    await temp_db.initialize_schema()
    noop_handler("scan")
    noop_handler("probe")
    parent = await queue.enqueue("scan")

    expected = []
    for index in range(3):
        clock.advance(1)
        expected.append(await queue.enqueue("probe", {"n": index}, parent_id=parent))

    assert [child.id for child in await queue.children(parent)] == expected


@pytest.mark.integration
async def test_a_job_with_no_children_has_none(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler())

    assert await job_queue.children(job_id) == []


@pytest.mark.integration
@pytest.mark.regression
async def test_a_failure_message_keeps_the_facts_and_loses_the_name(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler())
    await job_queue.claim(WORKER)

    await job_queue.fail(
        job_id, WORKER, "ffmpeg: /home/kate/Videos/holiday.mp4: Invalid data found"
    )

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.error is not None
    assert "kate" not in job.error
    assert "[redacted]" in job.error
    assert "holiday.mp4" in job.error
    assert "Invalid data found" in job.error


@pytest.mark.integration
@pytest.mark.regression
async def test_a_failure_message_is_not_allowed_to_be_enormous(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler())
    await job_queue.claim(WORKER)

    await job_queue.fail(job_id, WORKER, ("noise " * 100_000) + "Error: the codec broke.")

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.error is not None
    assert job.error.endswith("Error: the codec broke.")
    assert job.error.startswith("(truncated) ...")
    assert len(job.error) < MAX_ERROR_CHARACTERS + 100


@pytest.mark.integration
@pytest.mark.regression
async def test_a_failure_message_never_carries_a_credential(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler())
    await job_queue.claim(WORKER)

    await job_queue.fail(job_id, WORKER, "rejected: Bearer abc.DEF-123_ghi and it stopped")

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.error is not None
    assert "abc.DEF-123_ghi" not in job.error


@pytest.mark.integration
async def test_a_finished_jobs_settle_waits_out_a_held_database_and_is_done_once(
    job_queue: JobQueue, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel

    noop_handler("finished")
    job_id = await job_queue.enqueue("finished")
    job = await job_queue.claim(WORKER)
    assert job is not None and job.id == job_id
    waits: list[float] = []
    real_sleep = asyncio.sleep

    async def counted(seconds: float) -> None:
        waits.append(seconds)
        await real_sleep(seconds)

    monkeypatch.setattr(asyncio, "sleep", counted)
    other = sqlite3.connect(tmp_path / "test.sqlite3", timeout=0, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    try:
        settling = asyncio.create_task(
            WorkerPool(job_queue, concurrency=1)._record(job, WORKER, None)
        )
        async with asyncio.timeout(60):
            while not waits and not settling.done():
                await real_sleep(0.05)
        assert not settling.done(), "the write waits for the lock rather than giving up"
    finally:
        other.execute("ROLLBACK")
        other.close()
    assert await settling == "done"
    row = await job_queue.get(job_id)
    assert row is not None and row.state is JobState.DONE and row.attempts == 1


@pytest.mark.integration
async def test_a_settle_write_gives_up_on_anything_but_a_busy_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel

    tries: list[int] = []

    async def broken() -> None:
        tries.append(1)
        raise sqlite3.OperationalError("no such table: jobs")

    with pytest.raises(sqlite3.OperationalError):
        await retrying.through_a_busy_database(_a_job(), broken)
    assert tries == [1]

    async def locked() -> None:
        tries.append(1)
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(retrying, "SETTLE_PATIENCE_SECONDS", 0.0)
    with pytest.raises(sqlite3.OperationalError):
        await retrying.through_a_busy_database(_a_job(), locked)
    assert tries == [1, 1], "past its patience it gives up after one try"


@pytest.mark.integration
@pytest.mark.usefixtures("clean_handlers")
async def test_a_job_that_stops_itself_on_finding_it_was_canceled_ends_with_its_line(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    from structlog.testing import capture_logs

    from sift.kernel.jobs import JobCanceled, JobContext, WorkerPool, register_handler
    from sift.kernel.tests.jobs_helpers import drain
    from sift.testing.eventually import until

    async def never_notices(pool: WorkerPool, context: JobContext, wake: asyncio.Event) -> None:
        await asyncio.Event().wait()

    monkeypatch.setattr(WorkerPool, "_beat", never_notices)

    async def finds_itself_canceled(context: JobContext) -> None:
        await job_queue.cancel(context.job.id)
        raise JobCanceled("no longer this worker's")

    register_handler("sum_canceled", finds_itself_canceled, name="Test job")
    job_id = await job_queue.enqueue("sum_canceled")
    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01)
    with capture_logs() as said:
        await pool.start()
        try:
            await drain(job_queue)
            await until(lambda: any(line["event"] == "job.summary" for line in said))
        finally:
            await pool.stop()

    job = await job_queue.get(job_id)
    assert job is not None and job.state is JobState.CANCELED and job.error is None
    lines = {line["event"]: line for line in said if line["event"] in ("job.lost", "job.summary")}
    assert (lines["job.lost"]["job_id"], lines["job.lost"]["why"]) == (job_id, "canceled")
    assert (lines["job.summary"]["job_id"], lines["job.summary"]["outcome"]) == (job_id, "lost")
