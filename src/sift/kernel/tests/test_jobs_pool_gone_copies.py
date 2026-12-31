# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pool and a copy a task found gone: marked before the task ends, said when it cannot be."""

from __future__ import annotations

from typing import Any

import pytest
from structlog.testing import capture_logs

from sift.kernel.content import ContentStore, LibraryStore, Location, LocationStatus
from sift.kernel.db import Database
from sift.kernel.ingress import ALLOWED_MEDIA
from sift.kernel.jobs import (
    JobContext,
    JobFailedPermanently,
    JobQueue,
    JobState,
    SystemCapabilities,
    WorkerPool,
    register_handler,
    worker_pool,
)
from sift.kernel.jobs.file_gone import (
    NOT_IN_THE_LIBRARY,
    NOT_ON_ITS_DISK,
    being_deleted,
    ended_with_its_file,
)
from sift.kernel.jobs.queue_rows import Ended, Ending, JobBlocked, JobHeld, JobPaused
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
    complete = job_queue.complete

    async def seen(*args: Any, **kwargs: Any) -> Any:
        as_it_ended.extend(one.status for one in await content_store.locations(copy.asset_id))
        return await complete(*args, **kwargs)

    async def finds_it_gone(context: JobContext) -> None:
        raise CopiesGone("no copy is where it was", gone=[copy])

    monkeypatch.setattr(job_queue, "complete", seen)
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
    assert (job.state, job.ending, job.error) == (JobState.DONE, "no_longer_applies", None)
    assert job.note == NOT_ON_ITS_DISK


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


@pytest.mark.integration
@pytest.mark.parametrize(
    ("error", "file_stays", "ends"),
    [
        (JobFailedPermanently("the picture was cut short"), False, "no_longer_applies"),
        (RuntimeError("no such file"), False, "no_longer_applies"),
        (JobFailedPermanently("the picture was cut short"), True, None),
    ],
)
async def test_a_task_whose_file_is_removed_under_it_ends_with_it_whatever_it_was_doing(
    job_queue: JobQueue,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    library_root: LibraryRoot,
    error: Exception,
    file_stays: bool,
    ends: str | None,
) -> None:
    """Its picture was half read when the file was removed: the task did not fail, and is not tried
    again. One whose file is still here fails as before."""
    copy = await _a_file_gone_from_the_disk(content_store, library_root)

    async def loses_its_file(context: JobContext) -> None:
        if not file_stays:
            await temp_db.execute("DELETE FROM library_roots WHERE id = ?", (library_root.id,))
        raise error

    register_handler("thumbnail", loses_its_file, name="Test job")
    job_id = await job_queue.enqueue("thumbnail", {"asset_id": copy.asset_id})
    capabilities = SystemCapabilities(content=content_store, library=library_store)
    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01, capabilities=capabilities)
    await pool.start()
    try:
        await drain(job_queue)
    finally:
        await pool.stop()

    job = await job_queue.get(job_id)
    assert job is not None
    assert (job.ending, job.attempts) == (ends, 1)
    assert job.state is (JobState.FAILED if file_stays else JobState.DONE)
    assert job.note == (None if file_stays else NOT_IN_THE_LIBRARY)


@pytest.mark.integration
async def test_a_task_that_outlives_its_file_and_a_wait_of_any_task_are_left_as_they_are(
    job_queue: JobQueue, content_store: ContentStore
) -> None:
    async def nothing(_context: JobContext) -> None:
        return None

    register_handler("picture_of_a_creator", nothing, name="Test job", outlives_its_file=True)
    register_handler("thumbnail", nothing, name="Test job")

    async def ends(kind: str, error: Exception) -> Ended | None:
        job = await job_queue.get(await job_queue.enqueue(kind, {"asset_id": "gone"}))
        assert job is not None
        return await ended_with_its_file(content_store, job, error)

    failed = RuntimeError("no such file")
    assert await ends("thumbnail", failed) == Ended(Ending.NO_LONGER_APPLIES, NOT_IN_THE_LIBRARY)
    assert await ends("picture_of_a_creator", failed) is None
    for waits in (JobHeld("the share is away", retry_in=60), JobBlocked("sealed"), JobPaused()):
        assert await ends("thumbnail", waits) is None


@pytest.mark.integration
async def test_a_task_that_finds_no_file_while_a_delete_takes_it_did_not_fail(
    job_queue: JobQueue, content_store: ContentStore, library_root: LibraryRoot
) -> None:
    """The file leaves the disk a moment before Sift forgets it: four thumbnails and four
    fingerprints of 400 files deleted from disk failed, and the row was red."""

    async def nothing(_context: JobContext) -> None:
        return None

    register_handler("thumbnail", nothing, name="Test job")
    copy = await _a_file_gone_from_the_disk(content_store, library_root)
    job = await job_queue.get(await job_queue.enqueue("thumbnail", {"asset_id": copy.asset_id}))
    assert job is not None
    failed = RuntimeError("no such file")
    gone = Ended(Ending.NO_LONGER_APPLIES, NOT_IN_THE_LIBRARY)

    assert await ended_with_its_file(content_store, job, failed) is None, "nobody deletes it"
    with being_deleted([copy.asset_id]):
        with being_deleted([copy.asset_id]):
            assert await ended_with_its_file(content_store, job, failed) == gone
        assert await ended_with_its_file(content_store, job, failed) == gone
        (library_root.path / "gone.mp4").write_bytes(b"x")
        assert await ended_with_its_file(content_store, job, failed) is None, "it is still there"
    (library_root.path / "gone.mp4").unlink()
    assert await ended_with_its_file(content_store, job, failed) is None


@pytest.mark.integration
async def test_a_failure_stands_where_the_library_cannot_be_asked_about_its_file(
    job_queue: JobQueue,
    content_store: ContentStore,
    library_store: LibraryStore,
    library_root: LibraryRoot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy = await _a_file_gone_from_the_disk(content_store, library_root)

    async def cut_short(_context: JobContext) -> None:
        raise JobFailedPermanently("the picture was cut short")

    async def unasked(*_args: Any) -> None:
        raise RuntimeError("database is locked")

    monkeypatch.setattr(worker_pool, "ended_with_its_file", unasked)
    register_handler("thumbnail", cut_short, name="Test job")
    job_id = await job_queue.enqueue("thumbnail", {"asset_id": copy.asset_id})
    capabilities = SystemCapabilities(content=content_store, library=library_store)
    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01, capabilities=capabilities)
    await pool.start()
    try:
        await drain(job_queue)
    finally:
        await pool.stop()

    job = await job_queue.get(job_id)
    assert job is not None and job.state is JobState.FAILED
