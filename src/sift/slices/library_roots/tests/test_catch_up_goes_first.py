# SPDX-License-Identifier: AGPL-3.0-or-later
"""What changed while Sift was off is read ahead of the passes' waiting per-file work, and behind
anything a person waits on."""

from __future__ import annotations

from pathlib import Path

from sift.kernel.config import Settings
from sift.kernel.content import Root
from sift.kernel.jobs import JobQueue, JobState
from sift.kernel.jobs.tuning import CATCH_UP_PRIORITY, DEFAULT_PRIORITY, WAITED_ON_PRIORITY
from sift.slices.library_roots import jobs
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.tests.conftest import VIDEO_SECONDS, RecordingReindexer, draw
from sift.slices.library_roots.tests.test_jobs import Context, finished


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
