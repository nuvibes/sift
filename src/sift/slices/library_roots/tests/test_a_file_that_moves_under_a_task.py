# SPDX-License-Identifier: AGPL-3.0-or-later
"""A task whose file moves while it runs starts again at the new path: nothing about the file is wrong,
and its work is still to do."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, cast

import pytest

from sift.kernel.content import ContentStore, FolderRow, LibraryStore, Location, LocationStatus
from sift.kernel.ingress import ALLOWED_MEDIA
from sift.kernel.jobs import (
    Job,
    JobContext,
    JobFailedPermanently,
    JobQueue,
    JobState,
    SystemCapabilities,
    WorkerPool,
    register_handler,
)
from sift.kernel.jobs.file_gone import MOVED_MEANWHILE, being_moved, found_at, held_if_moved
from sift.kernel.jobs.queue_rows import JobBlocked, JobHeld
from sift.kernel.lanes import StoppedAnswering
from sift.kernel.ledger import Actor
from sift.kernel.media_sources import resolve
from sift.kernel.vocabulary import VIA_FOLDER
from sift.slices.library_roots.service import LibraryService
from sift.testing.eventually import until
from sift.testing.fixtures import LibraryRoot

pytestmark = [pytest.mark.usefixtures("clean_handlers"), pytest.mark.integration]


@pytest.fixture
async def top(library_store: LibraryStore, tmp_path: Path) -> LibraryRoot:
    path = tmp_path / "top"
    path.mkdir()
    root = await library_store.create_root(name="top", abs_path=path)
    return LibraryRoot(root.id, path)


@pytest.fixture
async def filed(
    content_store: ContentStore, library_store: LibraryStore, top: LibraryRoot
) -> tuple[FolderRow, Location]:
    """One file in a folder of a library folder."""
    folder = await library_store.upsert_folder(top.id, "harbor")
    (top.path / "harbor").mkdir()
    (top.path / "harbor/clip.mp4").write_bytes(b"x")
    asset, _new = await content_store.upsert_asset(
        digest="clip", media=ALLOWED_MEDIA[0], size_bytes=1
    )
    located = await content_store.add_location(
        asset_id=asset.id,
        root_id=top.id,
        rel_path="harbor/clip.mp4",
        folder_id=folder.id,
        size_bytes=1,
        mtime=1,
    )
    return folder, located


Running = Callable[[Callable[[JobContext], Awaitable[None]]], Any]


@pytest.fixture
def running(
    job_queue: JobQueue, content_store: ContentStore, library_store: LibraryStore
) -> Running:
    @asynccontextmanager
    async def runs(work: Callable[[JobContext], Awaitable[None]]) -> AsyncIterator[None]:
        register_handler("thumbnail", work, name="Test job")
        pool = WorkerPool(
            job_queue,
            concurrency=1,
            poll_interval=0.01,
            capabilities=SystemCapabilities(content=content_store, library=library_store),
        )
        await pool.start()
        try:
            yield
        finally:
            await pool.stop()

    return runs


async def _job(queue: JobQueue, job_id: str) -> Job:
    job = await queue.get(job_id)
    assert job is not None
    return job


async def test_a_task_whose_folder_moves_while_it_reads_ends_done_and_not_failed(
    job_queue: JobQueue,
    content_store: ContentStore,
    service: LibraryService,
    filed: tuple[FolderRow, Location],
    running: Running,
) -> None:
    folder, located = filed
    read: list[Path] = []

    async def reads(context: JobContext) -> None:
        source = await resolve(content_store, str(context.payload["asset_id"]))
        read.append(source.path)
        if len(read) == 1:
            await service.move_folder(
                folder_id=folder.id, parent_id=None, name="quay", actor=Actor.sift(VIA_FOLDER)
            )
            raise JobFailedPermanently("Sift couldn't read the file.")

    async with running(reads):
        job_id = await job_queue.enqueue("thumbnail", {"asset_id": located.asset_id})
        ended = await until(lambda: _ended(job_queue, job_id))

    assert (ended.state, ended.attempts, ended.error) == (JobState.DONE, 1, None)
    assert [one.parent.name for one in read] == ["harbor", "quay"]


async def _ended(queue: JobQueue, job_id: str) -> Job | None:
    job = await _job(queue, job_id)
    return job if job.state in (JobState.DONE, JobState.FAILED) else None


async def test_a_file_on_its_way_is_waited_for_and_never_marked_missing(
    job_queue: JobQueue,
    content_store: ContentStore,
    library_store: LibraryStore,
    top: LibraryRoot,
    filed: tuple[FolderRow, Location],
    running: Running,
) -> None:
    """The folder is at its new place on the disk a moment before the library says so. Marked missing
    then, the file would leave every screen until the next scan."""
    folder, located = filed

    async def reads(context: JobContext) -> None:
        await resolve(content_store, str(context.payload["asset_id"]))

    async with running(reads):
        with being_moved(top.id, "harbor"):
            (top.path / "harbor").rename(top.path / "quay")
            job_id = await job_queue.enqueue("thumbnail", {"asset_id": located.asset_id})

            async def waits() -> bool:
                return (await _job(job_queue, job_id)).error == MOVED_MEANWHILE

            await until(waits)
            (copy,) = await content_store.locations(located.asset_id)
            assert copy.status is LocationStatus.PRESENT
            await library_store.move_folder(folder, "quay", actor=Actor.sift(VIA_FOLDER))
        ended = await until(lambda: _ended(job_queue, job_id))

    assert (ended.state, ended.error) == (JobState.DONE, None)


async def _held(
    content: ContentStore, job: Job, error: Exception, places: list[Location]
) -> JobHeld | None:
    """What a task that read the file at these places and failed is held with, or None."""
    try:
        async with held_if_moved(content, job):
            for one in places:
                found_at(one)
            raise error
    except Exception as ended:
        return None if ended is error else cast(JobHeld, ended)


async def test_a_folder_is_on_its_way_until_the_library_is_told(
    library_store: LibraryStore,
    content_store: ContentStore,
    job_queue: JobQueue,
    service: LibraryService,
    filed: tuple[FolderRow, Location],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder, located = filed

    async def nothing(_context: JobContext) -> None:
        return None

    register_handler("thumbnail", nothing, name="Test job")
    job = await _job(
        job_queue, await job_queue.enqueue("thumbnail", {"asset_id": located.asset_id})
    )
    another = await _job(job_queue, await job_queue.enqueue("thumbnail", {"asset_id": "another"}))
    failed = RuntimeError("no such file")
    told = library_store.move_folder
    meanwhile: list[object] = []

    async def telling(*args: Any, **kwargs: Any) -> Any:
        meanwhile.append(await _held(content_store, job, failed, [located]))
        meanwhile.append(await _held(content_store, another, failed, [located]))
        for other in (JobBlocked("sealed"), StoppedAnswering(Path("x"), "share")):
            meanwhile.append(await _held(content_store, job, other, [located]))
        return await told(*args, **kwargs)

    monkeypatch.setattr(library_store, "move_folder", telling)
    assert await _held(content_store, job, failed, [located]) is None
    await service.move_folder(
        folder_id=folder.id, parent_id=None, name="quay", actor=Actor.sift(VIA_FOLDER)
    )

    assert isinstance(meanwhile[0], JobHeld)
    assert meanwhile[1:] == [None] * 3
    moved = await content_store.location(located.id)
    assert moved is not None
    assert await _held(content_store, job, failed, [moved]) is None, "the move is over"


async def test_a_file_that_did_not_move_fails_as_it_did(
    job_queue: JobQueue,
    content_store: ContentStore,
    top: LibraryRoot,
    filed: tuple[FolderRow, Location],
    running: Running,
) -> None:
    _folder, located = filed
    (top.path / "harbor/clip.mp4").unlink()

    async def reads(context: JobContext) -> None:
        await resolve(content_store, str(context.payload["asset_id"]))

    async with running(reads):
        job_id = await job_queue.enqueue("thumbnail", {"asset_id": located.asset_id})
        ended = await until(lambda: _ended(job_queue, job_id))

    assert ended.state is JobState.FAILED
    assert "is where it was" in str(ended.error)


async def test_a_move_the_library_could_not_be_told_of_is_taken_back(
    library_store: LibraryStore,
    service: LibraryService,
    filed: tuple[FolderRow, Location],
    top: LibraryRoot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder, _located = filed

    async def busy(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("database is locked")

    monkeypatch.setattr(library_store, "move_folder", busy)
    with pytest.raises(RuntimeError, match="locked"):
        await service.move_folder(
            folder_id=folder.id, parent_id=None, name="quay", actor=Actor.sift(VIA_FOLDER)
        )
    assert [one.name for one in top.path.iterdir()] == ["harbor"]
