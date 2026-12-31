# SPDX-License-Identifier: AGPL-3.0-or-later
"""Scan pressed while a library folder is still being scanned: files added to it since are found by
one more scan of that folder, which starts once the running one has ended."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, LibraryStore, Root
from sift.kernel.jobs import (
    Job,
    JobContext,
    JobHeld,
    JobQueue,
    JobState,
    SystemCapabilities,
    WorkerPool,
)
from sift.kernel.jobs.failure_words import in_plain_words
from sift.kernel.jobs.quiet_hours import AT_NOW, AT_QUIET
from sift.slices.library_roots import jobs, walking
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.tests.conftest import VIDEO_SECONDS, RecordingReindexer, draw
from sift.testing.eventually import EVENTUALLY_SECONDS, until

pytestmark = pytest.mark.integration

Context = Callable[..., Awaitable[JobContext]]
Scan = Callable[[JobContext], Awaitable[None]]

WAITING = "Waiting for an earlier scan of this library folder to finish."


class Walks:
    """The walks of the disk: each is counted once it has listed, and none ends before `go`."""

    def __init__(self) -> None:
        self.listed = 0
        self.now = 0
        self.most = 0
        self.go = asyncio.Event()


@pytest.fixture
def walks(monkeypatch: pytest.MonkeyPatch) -> Walks:
    walks = Walks()
    really = jobs._walk_for_scan

    async def held(*args: Any) -> Any:
        found = await really(*args)
        walks.listed += 1
        walks.now += 1
        walks.most = max(walks.most, walks.now)
        try:
            await walks.go.wait()
        finally:
            walks.now -= 1
        return found

    monkeypatch.setattr(jobs, "_walk_for_scan", held)
    return walks


@pytest.fixture
def scan(settings: Settings, service: LibraryService, reindexer: RecordingReindexer) -> Scan:
    async def run(context: JobContext) -> None:
        await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    return run


@asynccontextmanager
async def _scanning(
    context_for: Context, scan: Scan, walks: Walks, payload: dict[str, object]
) -> AsyncIterator[JobContext]:
    """A scan that has listed its folder and is still reading it."""
    context = await context_for(jobs.SCAN, payload)
    before = walks.listed
    running = asyncio.ensure_future(scan(context))
    try:
        await until(lambda: walks.listed > before)
        yield context
    finally:
        walks.go.set()
        await running


async def _press(context_for: Context, payload: dict[str, object] | None = None) -> JobContext:
    context = await context_for(jobs.LIBRARY_SCAN, payload or {})
    await jobs.scan_everything(context)
    return context


async def _scans(queue: JobQueue, state: JobState) -> list[Job]:
    page = await queue.list(job_type=jobs.SCAN, limit=100)
    return [one for one in page.jobs if one.state is state]


async def _note(queue: JobQueue, context: JobContext) -> str | None:
    job = await queue.get(context.job.id)
    assert job is not None
    return job.note


async def test_a_press_while_a_folder_is_scanned_asks_for_one_more_scan_of_it(
    context_for: Context,
    root: Root,
    job_queue: JobQueue,
    library_store: LibraryStore,
    scan: Scan,
    walks: Walks,
) -> None:
    top = await library_store.root_folder(root.id)
    assert top is not None
    async with _scanning(context_for, scan, walks, {"root_id": root.id}):
        press = await _press(context_for)

        (again,) = await _scans(job_queue, JobState.QUEUED)
        assert again.parent_id == press.job.id and again.payload == {"root_id": root.id}
        assert await _note(job_queue, press) == (
            "Started scanning 0 of 1 folders. 1 folder is still being scanned. Sift "
            "scans it again afterwards."
        )
        said = await job_queue.get(press.job.id)
        assert said is not None
        assert said.payload["said"]["note"][2] == ["folder", top.id, "1 folder"]
        # Its files are the running scan's: none is counted a second time, or as still to count.
        assert (await job_queue.list(job_type=jobs.SCAN_COUNT)).total == 0
        left = await job_queue.files_to_read([jobs.SCAN])
        assert left.uncounted == 1, "only the running one has yet to say how many it reads"


async def test_a_second_press_while_it_is_scanned_adds_no_second_one(
    context_for: Context, root: Root, job_queue: JobQueue, scan: Scan, walks: Walks
) -> None:
    async with _scanning(context_for, scan, walks, {"root_id": root.id}):
        await _press(context_for)
        # Claimed to find the folder being scanned, it is running for a moment and still waits.
        claimed = await job_queue.claim("another worker")
        assert claimed is not None and claimed.type == jobs.SCAN
        during = await _press(context_for)
        await job_queue.hold(claimed.id, "another worker", WAITING, retry_in=60)
        after = await _press(context_for)

        assert [one.id for one in await _scans(job_queue, JobState.QUEUED)] == [claimed.id]
        for press in (during, after):
            assert "is still being scanned. Sift scans it again afterwards." in str(
                await _note(job_queue, press)
            )


async def test_two_presses_that_look_at_the_same_moment_ask_for_one(
    monkeypatch: pytest.MonkeyPatch,
    context_for: Context,
    root: Root,
    job_queue: JobQueue,
    scan: Scan,
    walks: Walks,
) -> None:
    async def nothing_yet(*_args: object, **_kwargs: object) -> bool:
        return False

    async with _scanning(context_for, scan, walks, {"root_id": root.id}):
        presses = [await context_for(jobs.LIBRARY_SCAN, {}) for _ in range(2)]
        monkeypatch.setattr(job_queue, "is_live", nothing_yet)
        for press in presses:
            await jobs.scan_everything(press)

        assert len(await _scans(job_queue, JobState.QUEUED)) == 1


async def test_a_press_while_the_scan_only_waits_asks_for_none(
    context_for: Context, root: Root, job_queue: JobQueue
) -> None:
    press = await context_for(jobs.LIBRARY_SCAN, {})
    waiting = await job_queue.enqueue(jobs.SCAN, {"root_id": root.id})

    await jobs.scan_everything(press)

    assert [one.id for one in await _scans(job_queue, JobState.QUEUED)] == [waiting]
    assert await _note(job_queue, press) == "Started scanning 0 of 1 folders."


async def test_a_press_starts_a_scan_that_was_held_to_quiet_hours(
    root: Root, job_queue: JobQueue, capabilities: SystemCapabilities, handlers: None
) -> None:
    waiting = await job_queue.enqueue(jobs.SCAN, {"root_id": root.id}, at=AT_QUIET, priority=90)
    asked = await job_queue.enqueue(jobs.LIBRARY_SCAN, {}, requested_by="someone")
    pressed = await job_queue.claim("a worker")
    assert pressed is not None and pressed.id == asked
    press = JobContext(
        job=pressed, worker_id="a worker", queue=job_queue, capabilities=capabilities
    )

    await jobs.scan_everything(press)

    (scan_of_it,) = await _scans(job_queue, JobState.QUEUED)
    assert (scan_of_it.id, scan_of_it.timing) == (waiting, AT_NOW)
    assert scan_of_it.priority < 90
    (count,) = (await job_queue.list(job_type=jobs.SCAN_COUNT)).jobs
    assert (count.payload, count.timing) == ({"scan_id": waiting}, AT_NOW)
    assert await _note(job_queue, press) == "Started scanning 1 of 1 folders."

    # Starting already, a press after that leaves it as it is.
    await jobs.scan_everything(press)

    assert [one.id for one in await _scans(job_queue, JobState.QUEUED)] == [waiting]
    assert await _note(job_queue, press) == "Started scanning 0 of 1 folders."


async def test_the_scan_that_follows_waits_and_then_imports_what_was_added(
    monkeypatch: pytest.MonkeyPatch,
    root: Root,
    root_path: Path,
    job_queue: JobQueue,
    capabilities: SystemCapabilities,
    content_store: ContentStore,
    handlers: None,
    walks: Walks,
) -> None:
    # Longer than the test may take: it starts because the running one ended.
    monkeypatch.setattr(walking, "ANOTHER_SCAN_WAIT", 3600.0)
    draw(root_path / "a.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    pool = WorkerPool(job_queue, capabilities=capabilities, concurrency=4, poll_interval=0.05)
    await pool.start()
    try:
        first = await job_queue.enqueue(jobs.SCAN, {"root_id": root.id})
        await until(lambda: walks.listed == 1)
        draw(root_path / "b.mp4", "testsrc=size=64x48:rate=5", VIDEO_SECONDS)
        press = await job_queue.enqueue(jobs.LIBRARY_SCAN, {}, requested_by="someone")

        async def put_off() -> Job | None:
            return next((one for one in await job_queue.children(press) if one.error), None)

        again = await until(put_off, "the second scan to wait")
        assert again.error == WAITING == in_plain_words(WAITING)
        assert (again.type, again.attempts, walks.listed) == (jobs.SCAN, 0, 1)
        walks.go.set()

        async def ended() -> bool:
            job = await job_queue.get(again.id)
            return job is not None and job.state is JobState.DONE

        await until(ended, "the second scan to end")
    finally:
        walks.go.set()
        await pool.stop()

    done = await job_queue.get(first)
    assert done is not None and done.state is JobState.DONE
    assert (walks.listed, walks.most) == (2, 1), "two walks of one folder ran at the same time"
    for name in ("a.mp4", "b.mp4"):
        assert await content_store.location_at(root.id, name) is not None, name


async def test_canceling_the_press_cancels_the_scan_that_follows_and_not_the_running_one(
    context_for: Context, root: Root, job_queue: JobQueue, scan: Scan, walks: Walks
) -> None:
    async with _scanning(context_for, scan, walks, {"root_id": root.id}) as running:
        press = await _press(context_for)
        (again,) = await _scans(job_queue, JobState.QUEUED)

        assert again.id in await job_queue.cancel(press.job.id)

        assert await _scans(job_queue, JobState.QUEUED) == []
        assert [one.id for one in await _scans(job_queue, JobState.RUNNING)] == [running.job.id]


@pytest.mark.parametrize("pressed", [{}, {"scan_only": True}])
async def test_the_scan_that_follows_is_the_one_the_press_asked_for(
    pressed: dict[str, object],
    context_for: Context,
    root: Root,
    job_queue: JobQueue,
    scan: Scan,
    walks: Walks,
) -> None:
    """Reading only and reading and building are two asks, whichever is under way."""
    async with _scanning(context_for, scan, walks, {"root_id": root.id, "scan_only": True}):
        await _press(context_for, pressed)

        (again,) = await _scans(job_queue, JobState.QUEUED)
        assert again.payload == {"root_id": root.id, **pressed}


async def test_only_a_scan_of_the_whole_folder_waits_for_another(
    context_for: Context, root: Root, scan: Scan, walks: Walks
) -> None:
    async with _scanning(context_for, scan, walks, {"root_id": root.id}):
        whole = await context_for(jobs.SCAN, {"root_id": root.id, "scan_only": True})
        with pytest.raises(JobHeld, match="earlier scan"):
            await asyncio.wait_for(scan(whole), EVENTUALLY_SECONDS)
        named: dict[str, object] = {"root_id": root.id, "paths": ["a.mp4"]}
        async with _scanning(context_for, scan, walks, named):
            assert walks.now == 2, "a few named files waited for the whole folder"

    # Ended, the first holds nothing back.
    await scan(whole)


async def test_a_press_counts_the_folders_another_scan_follows_in(
    context_for: Context,
    root: Root,
    job_queue: JobQueue,
    library_store: LibraryStore,
    tmp_path: Path,
    scan: Scan,
    walks: Walks,
) -> None:
    more = []
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
        more.append(await library_store.create_root(name=name, abs_path=tmp_path / name))
    async with (
        _scanning(context_for, scan, walks, {"root_id": root.id}),
        _scanning(context_for, scan, walks, {"root_id": more[0].id}),
    ):
        press = await _press(context_for)

    assert await _note(job_queue, press) == (
        "Started scanning 1 of 3 folders. Sift is still scanning 2 folders. It "
        "scans them again afterwards."
    )
    job = await job_queue.get(press.job.id)
    tops = [await library_store.root_folder(one.id) for one in (root, more[0])]
    # Nothing in the note is named, so the row lists the folders instead.
    assert job is not None
    which = job.payload["said"]["which"]
    assert set(which["ids"]) == {one.id for one in tops if one is not None}
    assert which["total"] == 2
