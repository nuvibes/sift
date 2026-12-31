# SPDX-License-Identifier: AGPL-3.0-or-later
"""A run that finished inside a request, written down as a settled row: listed like any other run,
never taken by a worker, never put back in the line, and forgotten by the same retention."""

from __future__ import annotations

import pytest

from sift.kernel.jobs import Ending, JobQueue, JobState
from sift.kernel.jobs.tuning import SETTLED_RETENTION_SECONDS
from sift.kernel.tests.jobs_helpers import WORKER

KIND = "recorded_kind"


async def _recorded(queue: JobQueue, *, failed: bool = False, by: str | None = "user-1") -> str:
    return await queue.record_settled(
        KIND,
        {"title": "Delete 3 files from disk", "mode": "disk"},
        requested_by=by,
        units=3,
        started_at=int(queue._now()) - 5,
        note="Deleted 1 file from disk.",
        error="2 files failed." if failed else None,
        ending=None if failed else Ending.PARTLY,
    )


@pytest.mark.integration
async def test_a_recorded_run_is_settled_with_what_it_did_and_who_pressed(
    job_queue: JobQueue,
) -> None:
    job_id = await _recorded(job_queue)

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.DONE
    assert job.payload["title"] == "Delete 3 files from disk"
    assert job.note == "Deleted 1 file from disk."
    assert (job.units, job.progress, job.requested_by) == (3, 1.0, "user-1")
    assert job.started_at == job.created_at
    assert job.started_at is not None and job.updated_at >= job.started_at
    assert (job.parent_id, job.error, job.ending) == (None, None, Ending.PARTLY)


@pytest.mark.integration
async def test_a_recorded_failure_says_why_and_keeps_its_note(job_queue: JobQueue) -> None:
    job = await job_queue.get(await _recorded(job_queue, failed=True))

    assert job is not None
    assert job.state is JobState.FAILED
    assert job.error == "2 files failed."
    assert job.note == "Deleted 1 file from disk."


@pytest.mark.integration
async def test_a_recorded_run_is_never_claimed_nor_counted_as_waiting(job_queue: JobQueue) -> None:
    await _recorded(job_queue)
    await _recorded(job_queue, failed=True)

    assert await job_queue.claim(WORKER) is None
    assert await job_queue.outstanding(KIND) == 0


@pytest.mark.integration
async def test_a_recorded_failure_is_never_put_back_in_the_line(job_queue: JobQueue) -> None:
    """Nothing is left to run: the work happened before the row was written."""
    job_id = await _recorded(job_queue, failed=True)

    assert await job_queue.retry(job_id) is False
    assert (await job_queue.retry_failed()).rows == 0
    job = await job_queue.get(job_id)
    assert job is not None and job.state is JobState.FAILED
    assert (await job_queue.clear_failed()).rows == 1


@pytest.mark.integration
async def test_a_recorded_run_is_forgotten_by_the_same_retention(job_queue: JobQueue) -> None:
    old = await _recorded(job_queue)
    newer = await _recorded(job_queue)
    cutoff = int(job_queue._now()) - SETTLED_RETENTION_SECONDS - 60
    async with job_queue._db.write() as connection:
        await connection.execute(
            "UPDATE jobs SET created_at = ?, started_at = ?, updated_at = ? WHERE id = ?",
            (cutoff, cutoff, cutoff, old),
        )

    assert await job_queue.prune_settled() == 1
    assert await job_queue.get(old) is None
    assert await job_queue.get(newer) is not None


@pytest.mark.integration
async def test_a_recorded_payload_is_checked_as_a_queued_one(job_queue: JobQueue) -> None:
    with pytest.raises(ValueError, match="path"):
        await job_queue.record_settled(
            KIND, {"title": "C:\\Users\\someone\\clip.mp4"}, units=1, started_at=0
        )
