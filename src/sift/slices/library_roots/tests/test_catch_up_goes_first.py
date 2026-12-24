# SPDX-License-Identifier: AGPL-3.0-or-later
"""What changed while Sift was off is read ahead of the passes' waiting per-file work, and behind
anything a person waits on; what changed just now goes ahead of a press's per-file work too."""

from __future__ import annotations

from pathlib import Path

from sift.kernel.config import Settings
from sift.kernel.content import LibraryStore, Root
from sift.kernel.jobs import Family, JobContext, JobQueue, JobState, register_handler
from sift.kernel.jobs.tuning import (
    CATCH_UP_PRIORITY,
    DEFAULT_PRIORITY,
    JUST_CHANGED_PRIORITY,
    WAITED_ON_PRIORITY,
)
from sift.slices.library_roots import jobs
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.tests.conftest import VIDEO_SECONDS, RecordingReindexer, draw
from sift.slices.library_roots.tests.test_jobs import Context, finished
from sift.slices.library_roots.watcher import LibraryWatcher


async def test_the_catch_ups_named_scans_and_walks_wait_ahead_of_the_passes_per_file_work(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    job_queue: JobQueue,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "clips" / "old.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    draw(root_path / "stills" / "old.mp4", "testsrc=size=64x48:rate=5", VIDEO_SECONDS)
    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)
    await finished(first)

    draw(root_path / "clips" / "arrived.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    draw(root_path / "stills" / "deeper" / "new.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    catching_up = await context_for(jobs.RECONCILE, {"root_id": root.id})
    await jobs.reconcile(catching_up, service=service)

    scans = (await job_queue.list(job_type=jobs.SCAN, limit=200, state=JobState.QUEUED)).jobs
    assert {"paths" in scan.payload for scan in scans} == {True, False}
    assert all(scan.priority == CATCH_UP_PRIORITY for scan in scans)
    assert WAITED_ON_PRIORITY < CATCH_UP_PRIORITY < DEFAULT_PRIORITY


async def test_the_check_a_start_asks_for_waits_where_its_scans_do(
    root: Root, job_queue: JobQueue, library_store: LibraryStore, handlers: None
) -> None:
    watcher = LibraryWatcher(library_store, job_queue)
    await watcher.start()
    try:
        await watcher.watching()
        checks = (await job_queue.list(job_type=jobs.RECONCILE, limit=10)).jobs
    finally:
        await watcher.stop()

    assert [(check.payload, check.priority) for check in checks] == [
        ({"root_id": root.id}, CATCH_UP_PRIORITY)
    ]


async def test_a_start_with_passes_waiting_checks_and_scans_what_changed_before_them(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    job_queue: JobQueue,
    library_store: LibraryStore,
    reindexer: RecordingReindexer,
) -> None:
    async def nothing(context: JobContext) -> None:
        return None

    register_handler("generate_file", nothing, name="Test job", family=Family.GENERATE)
    draw(root_path / "clips" / "old.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)
    await finished(first)
    for number in range(3):
        await job_queue.enqueue("generate_file", {"asset_id": str(number)})
    draw(root_path / "clips" / "added.mp4", "testsrc=size=64x48:rate=5", VIDEO_SECONDS)

    watcher = LibraryWatcher(library_store, job_queue)
    await watcher.start()
    try:
        await watcher.watching()
    finally:
        await watcher.stop()

    check = await job_queue.claim("worker")
    assert check is not None
    assert check.type == jobs.RECONCILE
    catching_up = JobContext(
        job=check, worker_id="worker", queue=job_queue, capabilities=first.capabilities
    )
    await jobs.reconcile(catching_up, service=service)
    await finished(catching_up)

    scan = await job_queue.claim("worker")
    assert scan is not None
    assert (scan.type, scan.payload.get("paths")) == (jobs.SCAN, ["clips/added.mp4"])
    waiting = (await job_queue.list(job_type="generate_file", limit=10)).jobs
    assert [one.state for one in waiting] == [JobState.QUEUED] * 3


async def test_a_change_just_seen_is_scanned_first_and_its_files_are_read_in_turn(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    job_queue: JobQueue,
    library_store: LibraryStore,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "new" / "clip.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    watcher = LibraryWatcher(library_store, job_queue)
    await watcher._scan(root.id, "new", {"new/clip.mp4"})
    await watcher._scan(root.id, "", None)

    scans = (await job_queue.list(job_type=jobs.SCAN, limit=10, state=JobState.QUEUED)).jobs
    assert [scan.priority for scan in scans] == [JUST_CHANGED_PRIORITY] * 2
    assert JUST_CHANGED_PRIORITY < WAITED_ON_PRIORITY

    asked = await context_for(jobs.SCAN, scans[0].payload, priority=JUST_CHANGED_PRIORITY)
    await jobs.scan(asked, settings=settings, service=service, reindexer=reindexer)

    probes = (await job_queue.list(job_type="probe", limit=10, state=JobState.QUEUED)).jobs
    assert [probe.priority for probe in probes] == [DEFAULT_PRIORITY]
