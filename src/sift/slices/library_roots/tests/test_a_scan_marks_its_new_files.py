# SPDX-License-Identifier: AGPL-3.0-or-later
"""A scan counts no file new itself: each file it imports is handed to a probe marked new, which
counts it new where it counts it as a file."""

from __future__ import annotations

import zipfile
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from sift.kernel.config import Settings
from sift.kernel.content import Root
from sift.kernel.jobs import JobContext, JobQueue
from sift.slices.library_roots import asking_for_probes, jobs, taking_in
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.tests.conftest import VIDEO_SECONDS, RecordingReindexer, draw

Context = Callable[[str, dict[str, Any]], Awaitable[JobContext]]


async def test_a_scan_hands_each_new_file_to_a_probe_marked_new_and_counts_none_itself(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    job_queue: JobQueue,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "one.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    draw(root_path / "two.mp4", "testsrc=size=64x48:rate=5", VIDEO_SECONDS)

    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    page = await job_queue.list(limit=100, parent_id=context.job.id)
    probes = [job for job in page.jobs if job.type == taking_in.PROBE]
    assert len(probes) == 2
    assert all(probe.payload.get(taking_in.NEW_FILE) is True for probe in probes)
    assert context.files_arrived == 0


async def test_a_file_whose_new_probe_waits_is_not_read_twice(
    context_for: Context, job_queue: JobQueue
) -> None:
    context = await context_for(jobs.SCAN, {"root_id": "a root"})
    waiting = {"asset_id": "01HQ00000000000000000000AA", taking_in.NEW_FILE: True}
    await job_queue.enqueue(taking_in.PROBE, waiting)

    await asking_for_probes._probe_unless_already_coming(context, "01HQ00000000000000000000AA")

    page = await job_queue.list(limit=100)
    assert [job.payload for job in page.jobs if job.type == taking_in.PROBE] == [waiting]


async def test_each_new_picture_in_an_archive_goes_to_a_probe_marked_new(
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    job_queue: JobQueue,
    reindexer: RecordingReindexer,
) -> None:
    with zipfile.ZipFile(root_path / "shoot.zip", "w") as writing:
        for index in range(2):
            made = tmp_path / f"{index}.png"
            draw(made, f"testsrc2=size={64 + index * 8}x48:rate=1")
            writing.write(made, made.name)

    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    page = await job_queue.list(job_type=taking_in.PROBE, limit=100)
    assert len(page.jobs) == 2
    assert all(probe.payload.get(taking_in.NEW_FILE) is True for probe in page.jobs)
