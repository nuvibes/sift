# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pool and a copy a task found gone: marked before the task ends, said when it cannot be."""

from __future__ import annotations

from typing import Any

import pytest
from structlog.testing import capture_logs

from sift.kernel.content import ContentStore, LibraryStore, Location, LocationStatus
from sift.kernel.ingress import ALLOWED_MEDIA
from sift.kernel.jobs import (
    JobContext,
    JobQueue,
    JobState,
    SystemCapabilities,
    WorkerPool,
    register_handler,
)
from sift.kernel.media_sources import CopiesGone
from sift.kernel.tests.jobs_helpers import drain
from sift.testing.fixtures import LibraryRoot

pytestmark = pytest.mark.usefixtures("clean_handlers")


async def _a_file_gone_from_the_disk(content: ContentStore, root: LibraryRoot) -> Location:
    """A recorded copy that is not on the disk, in a folder that still holds something."""
    (root.path / "other.mp4").write_bytes(b"x")
    asset, _new = await content.upsert_asset(digest="gone", media=ALLOWED_MEDIA[0], size_bytes=1)
    return await content.add_location(
        asset_id=asset.id, root_id=root.id, rel_path="gone.mp4", size_bytes=1, mtime=1
    )


@pytest.mark.integration
async def test_a_copy_a_task_found_gone_is_marked_missing_before_the_task_ends(
    job_queue: JobQueue,
    content_store: ContentStore,
    library_store: LibraryStore,
    library_root: LibraryRoot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The run's next page is claimed once the task has ended, and would be owed the file again."""
    copy = await _a_file_gone_from_the_disk(content_store, library_root)
    as_it_ended: list[LocationStatus] = []
    fail = job_queue.fail

    async def seen(*args: Any, **kwargs: Any) -> Any:
        as_it_ended.extend(one.status for one in await content_store.locations(copy.asset_id))
        return await fail(*args, **kwargs)

    async def finds_it_gone(context: JobContext) -> None:
        raise CopiesGone("no copy is where it was", gone=[copy])

    monkeypatch.setattr(job_queue, "fail", seen)
    register_handler("probe", finds_it_gone, name="Test job")
    job_id = await job_queue.enqueue("probe", {"asset_id": copy.asset_id})

    capabilities = SystemCapabilities(content=content_store, library=library_store)
    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01, capabilities=capabilities)
    await pool.start()
    try:
        await drain(job_queue)
    finally:
        await pool.stop()

    assert as_it_ended == [LocationStatus.MISSING]
    job = await job_queue.get(job_id)
    assert job is not None
    assert (job.state, job.error) == (JobState.FAILED, "no copy is where it was")


@pytest.mark.integration
async def test_a_gone_copy_that_cannot_be_marked_is_said_and_the_task_keeps_its_own_reason(
    job_queue: JobQueue,
    content_store: ContentStore,
    library_store: LibraryStore,
    library_root: LibraryRoot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy = await _a_file_gone_from_the_disk(content_store, library_root)

    async def refused(_copies: object) -> int:
        raise OSError("disk full")

    async def finds_it_gone(context: JobContext) -> None:
        raise CopiesGone("no copy is where it was", gone=[copy])

    monkeypatch.setattr(content_store, "mark_gone", refused)
    register_handler("probe", finds_it_gone, name="Test job")
    job_id = await job_queue.enqueue("probe", {"asset_id": copy.asset_id}, max_attempts=3)

    capabilities = SystemCapabilities(content=content_store, library=library_store)
    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01, capabilities=capabilities)
    with capture_logs() as logs:
        await pool.start()
        try:
            await drain(job_queue)
        finally:
            await pool.stop()

    job = await job_queue.get(job_id)
    assert job is not None
    assert (job.state, job.error) == (JobState.FAILED, "no copy is where it was")
    assert job.attempts == 1, "a retry would find the copy no better"
    said = [one for one in logs if one["event"] == "job.gone_copies_unmarked"]
    assert [(one["job_id"], one["log_level"]) for one in said] == [(job_id, "error")]
