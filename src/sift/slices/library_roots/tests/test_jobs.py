# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
import shutil
import time
from collections.abc import Awaitable, Callable, MutableMapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from structlog.testing import capture_logs

from sift.kernel.config import Settings
from sift.kernel.content import ROOT_REL_PATH, ContentStore, LibraryStore, Root, still_there
from sift.kernel.content.library import FolderRow
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.ingress import verify_ingress
from sift.kernel.jobs import (
    STOP_TO_CANCEL,
    JobCanceled,
    JobContext,
    JobQueue,
    JobState,
    register_handler,
)
from sift.kernel.jobs.tuning import DEFAULT_PRIORITY, WAITED_ON_PRIORITY
from sift.slices.library_roots import (
    asking_for_probes,
    jobs,
    quarantine,
    sweeping,
    taking_in,
    walking,
)
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.tests.conftest import (
    POSIX_ONLY,
    VIDEO_SECONDS,
    WINDOWS_ONLY,
    RecordingReindexer,
    draw,
    junction,
    refused_file,
)
from sift.testing.logs import uncached_log

Context = Callable[..., Awaitable[JobContext]]

_SETTLES_INTO = "settling_pass"


async def _nothing(context: JobContext) -> None:
    return None


def tree_state(root: Path) -> dict[str, tuple[int, int, bytes]]:
    state = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            stat = path.stat()
            state[str(path.relative_to(root))] = (stat.st_size, stat.st_mtime_ns, path.read_bytes())
    return state


async def assets_in(database: Database) -> int:
    rows = await database.fetch_all("SELECT COUNT(*) AS c FROM assets")
    return int(rows[0]["c"])


async def asset_ids_in(database: Database) -> set[str]:
    return {str(row["id"]) for row in await database.fetch_all("SELECT id FROM assets")}


async def probes_queued(queue: JobQueue) -> list[str]:
    page = await queue.list(job_type=taking_in.PROBE, limit=100)
    return [job.id for job in page.jobs]


async def probes_waiting(queue: JobQueue) -> list[str]:
    page = await queue.list(job_type=taking_in.PROBE, limit=100)
    return [job.id for job in page.jobs if job.state is JobState.QUEUED]


async def test_a_scan_changes_nothing_in_the_library(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "clips" / "holiday.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    draw(root_path / "photo.png", "testsrc2=size=64x48:rate=1")
    refused_file(root_path / "clips" / "not-really.mp4")
    before = tree_state(root_path)

    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    assert tree_state(root_path) == before


async def test_a_file_the_gate_refuses_is_left_exactly_where_it_is(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    temp_db: Database,
    reindexer: RecordingReindexer,
) -> None:
    disguised = refused_file(root_path / "not-really.mp4")
    original = disguised.read_bytes()

    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    assert disguised.exists(), "a refused file must stay where the Person put it"
    assert disguised.read_bytes() == original
    assert await assets_in(temp_db) == 0, "and it must not be indexed"

    quarantined = (
        list(settings.quarantine_dir.glob("*")) if settings.quarantine_dir.exists() else []
    )
    assert quarantined == [], "nothing found in a library is ever quarantined"


async def test_a_scan_indexes_what_it_finds_and_builds_the_folders(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    library_store: LibraryStore,
    content_store: ContentStore,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "clips" / "holiday" / "beach.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    draw(root_path / "photo.png", "testsrc2=size=64x48:rate=1")

    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    top = await library_store.root_folder(root.id)
    assert top is not None
    paths = [folder.rel_path for folder in await library_store.folders_under(top)]
    assert paths == ["clips", "clips/holiday"]


async def test_a_scan_writes_a_directorys_folder_chain_once_and_forgets_no_refusal_it_never_had(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    library_store: LibraryStore,
    temp_db: Database,
    reindexer: RecordingReindexer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settled = time.time() - 60
    for name, size in (("a", "64x48"), ("b", "64x64"), ("c", "48x48")):
        made = draw(
            root_path / "clips" / f"{name}.mp4", f"testsrc2=size={size}:rate=5", VIDEO_SECONDS
        )
        os.utime(made, (settled, settled))
    upserts: list[str] = []
    real_upsert = library_store.upsert_folder

    async def counting_upsert(root_id: str, rel_path: str) -> Any:
        upserts.append(rel_path)
        return await real_upsert(root_id, rel_path)

    monkeypatch.setattr(library_store, "upsert_folder", counting_upsert)
    forgets: list[str] = []

    async def counting_forget(*, root_id: str, rel_path: str) -> None:
        forgets.append(rel_path)

    monkeypatch.setattr(service, "forget_rejection", counting_forget)
    assert service.forget_rejection is counting_forget

    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    assert await assets_in(temp_db) == 3, "all three were taken in"
    assert upserts == ["clips"], "one folder chain for three files in one directory"
    assert forgets == [], "no refusal existed, so none was forgotten"


async def test_a_scan_ignores_what_is_not_media(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    temp_db: Database,
    reindexer: RecordingReindexer,
) -> None:
    (root_path / "notes.txt").write_text("not media")
    (root_path / "sheet.csv").write_text("a,b")
    draw(root_path / "real.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)

    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    assert await assets_in(temp_db) == 1


async def test_a_scan_asks_for_a_probe_and_nothing_else(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    job_queue: JobQueue,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "one.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    draw(root_path / "two.mp4", "testsrc2=size=32x32:rate=10", VIDEO_SECONDS)

    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    page = await job_queue.list(limit=100, parent_id=context.job.id)
    assert sorted(job.type for job in page.jobs) == [taking_in.PROBE, taking_in.PROBE]


async def test_a_scan_asks_for_the_whole_library_passes_although_it_read_nothing(
    context_for: Context,
    root: Root,
    settings: Settings,
    service: LibraryService,
    job_queue: JobQueue,
    reindexer: RecordingReindexer,
) -> None:
    register_handler(_SETTLES_INTO, _nothing, name="Test job")

    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(
        context,
        settings=settings,
        service=service,
        reindexer=reindexer,
        settles_into=(_SETTLES_INTO,),
    )
    assert (await job_queue.list(job_type=_SETTLES_INTO, limit=10)).total == 1

    again = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(
        again,
        settings=settings,
        service=service,
        reindexer=reindexer,
        settles_into=(_SETTLES_INTO,),
    )
    assert (await job_queue.list(job_type=_SETTLES_INTO, limit=10)).total == 1


async def test_a_scan_says_how_many_files_it_will_read_before_it_reads_them(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    job_queue: JobQueue,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "one.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    draw(root_path / "two.mp4", "testsrc2=size=32x32:rate=10", VIDEO_SECONDS)
    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)
    first = await job_queue.get(context.job.id)
    assert first is not None and first.units == 2

    again = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(again, settings=settings, service=service, reindexer=reindexer)
    second = await job_queue.get(again.job.id)
    assert second is not None and second.units == 0


async def test_a_scan_only_pass_marks_every_probe_it_hands_out(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    job_queue: JobQueue,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "one.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    draw(root_path / "two.mp4", "testsrc2=size=32x32:rate=10", VIDEO_SECONDS)

    context = await context_for(jobs.SCAN, {"root_id": root.id, "scan_only": True})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    page = await job_queue.list(limit=100, parent_id=context.job.id)
    probes = [job for job in page.jobs if job.type == taking_in.PROBE]
    assert len(probes) == 2
    assert all(job.payload.get("scan_only") is True for job in probes)


async def test_an_ordinary_scan_leaves_the_probe_payload_as_it_was(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    job_queue: JobQueue,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "one.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)

    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    page = await job_queue.list(limit=100, parent_id=context.job.id)
    probes = [job for job in page.jobs if job.type == taking_in.PROBE]
    assert len(probes) == 1
    assert "scan_only" not in probes[0].payload


async def test_a_scan_tells_the_search_index_what_it_took_in(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    temp_db: Database,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "one.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    draw(root_path / "two.mp4", "testsrc2=size=32x32:rate=10", VIDEO_SECONDS)

    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    assert len(reindexer.told) == 2, "the index was not told about everything the scan took in"
    assert set(reindexer.told) == await asset_ids_in(temp_db)


async def test_a_scan_makes_a_file_findable_by_name_through_the_real_index(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    temp_db: Database,
    job_queue: JobQueue,
) -> None:
    from sift.slices.search import Reindexer

    draw(root_path / "holiday.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)

    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(
        context,
        settings=settings,
        service=service,
        reindexer=Reindexer(database=temp_db, queue=job_queue),
    )

    indexed = await temp_db.fetch_all("SELECT filename FROM assets_fts")
    assert [str(row["filename"]) for row in indexed] == ["holiday.mp4"]


async def test_a_scan_that_finds_nothing_new_tells_the_index_nothing(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "one.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)
    assert reindexer.told, "the first pass should have taken the file in"

    reindexer.told.clear()
    again = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(again, settings=settings, service=service, reindexer=reindexer)

    assert reindexer.told == []


async def test_a_scan_that_runs_again_adds_nothing(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    temp_db: Database,
    job_queue: JobQueue,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "one.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)

    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)
    after_first = await probes_queued(job_queue)

    second = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(second, settings=settings, service=service, reindexer=reindexer)

    assert await assets_in(temp_db) == 1
    assert await probes_queued(job_queue) == after_first, "the second pass must queue no more work"


async def test_a_file_that_has_not_changed_is_not_read_again(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    monkeypatch: pytest.MonkeyPatch,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "one.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)

    opened = 0
    real_gate = verify_ingress

    def counting_gate(*args: object, **kwargs: object) -> object:
        nonlocal opened
        opened += 1
        return real_gate(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(taking_in, "verify_ingress", counting_gate)

    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)
    assert opened == 1

    second = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(second, settings=settings, service=service, reindexer=reindexer)

    assert opened == 1, "the second pass must not read a file it has already indexed"


async def test_a_file_that_has_not_changed_is_still_counted_as_seen(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    temp_db: Database,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "one.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)

    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)

    second = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(second, settings=settings, service=service, reindexer=reindexer)

    present = await temp_db.fetch_all("SELECT status FROM asset_locations")
    assert [row["status"] for row in present] == ["present"]


async def test_a_file_touched_at_the_same_size_is_read_again(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    monkeypatch: pytest.MonkeyPatch,
    reindexer: RecordingReindexer,
) -> None:
    target = root_path / "one.mp4"
    draw(target, "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)

    opened = 0
    real_gate = verify_ingress

    def counting_gate(*args: object, **kwargs: object) -> object:
        nonlocal opened
        opened += 1
        return real_gate(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(taking_in, "verify_ingress", counting_gate)

    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)
    assert opened == 1

    touched = target.stat().st_mtime + 3600
    os.utime(target, (touched, touched))

    second = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(second, settings=settings, service=service, reindexer=reindexer)

    assert opened == 2, "a file whose mtime moved has to be read again"


async def test_an_asset_whose_probe_was_lost_is_probed_again(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    job_queue: JobQueue,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "one.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)

    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)

    queued = await probes_waiting(job_queue)
    assert len(queued) == 1
    await job_queue.cancel(queued[0])

    second = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(second, settings=settings, service=service, reindexer=reindexer)

    again = await job_queue.list(job_type=taking_in.PROBE, limit=100, parent_id=second.job.id)
    assert [job.type for job in again.jobs] == [taking_in.PROBE], (
        "an asset that was never read has to be read, whatever the file did or did not do"
    )


async def test_a_scan_does_not_queue_a_second_probe_over_one_already_waiting(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    job_queue: JobQueue,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "one.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)

    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    assert len(await probes_waiting(job_queue)) == 1


async def test_a_file_that_changed_length_is_read_again_even_with_its_old_mtime(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    temp_db: Database,
    reindexer: RecordingReindexer,
) -> None:
    target = root_path / "one.mp4"
    draw(target, "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    was = target.stat().st_mtime

    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)
    assert await assets_in(temp_db) == 1

    target.unlink()
    draw(target, "testsrc2=size=32x32:rate=5", VIDEO_SECONDS + 1)
    os.utime(target, (was, was))

    second = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(second, settings=settings, service=service, reindexer=reindexer)

    assert await assets_in(temp_db) == 2, "a file of a different length is a different file"


async def test_the_same_file_in_two_places_is_one_asset_in_two_places(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    temp_db: Database,
    content_store: ContentStore,
    reindexer: RecordingReindexer,
) -> None:
    original = draw(root_path / "one.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    (root_path / "backup").mkdir()
    (root_path / "backup" / "one-copy.mp4").write_bytes(original.read_bytes())

    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    assert await assets_in(temp_db) == 1
    rows = await temp_db.fetch_all("SELECT COUNT(*) AS c FROM asset_locations")
    assert rows[0]["c"] == 2


async def test_a_folder_that_is_gone_is_asked_about_once_for_all_its_files(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    temp_db: Database,
    reindexer: RecordingReindexer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (root_path / "shelf").mkdir()
    for name in ("one", "two"):
        size = "64x48" if name == "one" else "48x64"
        draw(root_path / "shelf" / f"{name}.mp4", f"testsrc2=size={size}:rate=5", VIDEO_SECONDS)
    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)
    shutil.rmtree(root_path / "shelf")
    asked: list[object] = []

    async def each(*about: object) -> bool:
        asked.append(about)
        return False

    monkeypatch.setattr(still_there, "still_there", each)
    again = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(again, settings=settings, service=service, reindexer=reindexer)

    rows = await temp_db.fetch_all("SELECT status FROM asset_locations")
    assert [row["status"] for row in rows] == ["missing"] * 2
    assert asked == []


async def test_a_file_that_is_gone_goes_missing_and_keeps_its_asset(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    temp_db: Database,
    content_store: ContentStore,
    reindexer: RecordingReindexer,
) -> None:
    clip = draw(root_path / "one.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)
    clip.unlink()

    again = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(again, settings=settings, service=service, reindexer=reindexer)

    assert await assets_in(temp_db) == 1
    rows = await temp_db.fetch_all("SELECT status FROM asset_locations")
    assert [row["status"] for row in rows] == ["missing"]


async def test_a_moved_file_is_the_same_asset_with_its_tags(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    temp_db: Database,
    reindexer: RecordingReindexer,
) -> None:
    clip = draw(root_path / "one.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    rows = await temp_db.fetch_all("SELECT id FROM assets")
    asset_id = str(rows[0]["id"])
    tag_id = new_id()
    await temp_db.execute(
        "INSERT INTO tags (id, name, created_at) VALUES (?, 'holiday', 1)", (tag_id,)
    )
    await temp_db.execute(
        "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", (asset_id, tag_id)
    )

    (root_path / "sorted").mkdir()
    clip.rename(root_path / "sorted" / "renamed.mp4")

    again = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(again, settings=settings, service=service, reindexer=reindexer)

    assert await assets_in(temp_db) == 1, "the same bytes are the same asset"
    kept = await temp_db.fetch_all("SELECT tag_id FROM asset_tags WHERE asset_id = ?", (asset_id,))
    assert [row["tag_id"] for row in kept] == [tag_id]

    present = await temp_db.fetch_all(
        "SELECT rel_path FROM asset_locations WHERE status = 'present'"
    )
    assert [row["rel_path"] for row in present] == ["sorted/renamed.mp4"]


async def test_a_file_that_comes_back_is_present_again(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    temp_db: Database,
    reindexer: RecordingReindexer,
) -> None:
    clip = draw(root_path / "one.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    kept = clip.read_bytes()
    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    clip.unlink()
    gone = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(gone, settings=settings, service=service, reindexer=reindexer)

    clip.write_bytes(kept)
    back = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(back, settings=settings, service=service, reindexer=reindexer)

    rows = await temp_db.fetch_all("SELECT status FROM asset_locations")
    assert [row["status"] for row in rows] == ["present"]
    assert await assets_in(temp_db) == 1


async def test_a_scan_of_one_folder_leaves_the_rest_of_the_library_alone(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    temp_db: Database,
    library_store: LibraryStore,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "inbox" / "new.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    draw(root_path / "archive" / "old.mp4", "testsrc2=size=32x32:rate=10", VIDEO_SECONDS)

    whole = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(whole, settings=settings, service=service, reindexer=reindexer)
    assert await assets_in(temp_db) == 2

    inbox = await library_store.upsert_folder(root.id, "inbox")
    draw(root_path / "inbox" / "another.mp4", "testsrc2=size=16x16:rate=5", VIDEO_SECONDS)

    one = await context_for(jobs.SCAN, {"root_id": root.id, "folder_id": inbox.id})
    await jobs.scan(one, settings=settings, service=service, reindexer=reindexer)

    assert await assets_in(temp_db) == 3, "the new file in the scanned folder is indexed"
    rows = await temp_db.fetch_all("SELECT rel_path, status FROM asset_locations ORDER BY rel_path")
    assert [(row["rel_path"], row["status"]) for row in rows] == [
        ("archive/old.mp4", "present"),
        ("inbox/another.mp4", "present"),
        ("inbox/new.mp4", "present"),
    ], "nothing outside the scanned folder may be touched"


async def test_a_scan_of_one_folder_still_sweeps_that_folder(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    temp_db: Database,
    library_store: LibraryStore,
    reindexer: RecordingReindexer,
) -> None:
    gone = draw(root_path / "inbox" / "leaving.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    draw(root_path / "archive" / "staying.mp4", "testsrc2=size=32x32:rate=10", VIDEO_SECONDS)
    whole = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(whole, settings=settings, service=service, reindexer=reindexer)

    gone.unlink()
    inbox = await library_store.upsert_folder(root.id, "inbox")
    one = await context_for(jobs.SCAN, {"root_id": root.id, "folder_id": inbox.id})
    await jobs.scan(one, settings=settings, service=service, reindexer=reindexer)

    rows = await temp_db.fetch_all("SELECT rel_path, status FROM asset_locations ORDER BY rel_path")
    assert [(row["rel_path"], row["status"]) for row in rows] == [
        ("archive/staying.mp4", "present"),
        ("inbox/leaving.mp4", "missing"),
    ]


async def test_a_scan_of_a_folder_stores_paths_relative_to_the_root(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    temp_db: Database,
    library_store: LibraryStore,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "inbox" / "deep" / "new.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    inbox = await library_store.upsert_folder(root.id, "inbox")

    one = await context_for(jobs.SCAN, {"root_id": root.id, "folder_id": inbox.id})
    await jobs.scan(one, settings=settings, service=service, reindexer=reindexer)

    rows = await temp_db.fetch_all("SELECT rel_path FROM asset_locations")
    assert [row["rel_path"] for row in rows] == ["inbox/deep/new.mp4"]


async def test_a_scan_of_a_folder_in_a_different_library_is_refused(
    context_for: Context,
    root: Root,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    library_store: LibraryStore,
    reindexer: RecordingReindexer,
) -> None:
    elsewhere = tmp_path / "other"
    elsewhere.mkdir()
    other = await library_store.create_root(name="Other", abs_path=elsewhere)
    theirs = await library_store.upsert_folder(other.id, "clips")

    context = await context_for(jobs.SCAN, {"root_id": root.id, "folder_id": theirs.id})

    with pytest.raises(walking.FolderIsGone):
        await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)


async def test_a_scan_of_a_folder_that_is_gone_says_so(
    context_for: Context,
    root: Root,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    context = await context_for(jobs.SCAN, {"root_id": root.id, "folder_id": new_id()})

    with pytest.raises(walking.FolderIsGone):
        await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)


async def test_a_file_the_walk_could_not_see_is_not_declared_missing(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    temp_db: Database,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "open" / "seen.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    shut = root_path / "shut"
    draw(shut / "unseen.mp4", "testsrc2=size=32x32:rate=10", VIDEO_SECONDS)

    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)
    assert await assets_in(temp_db) == 2

    os.chmod(shut, 0o000)
    try:
        again = await context_for(jobs.SCAN, {"root_id": root.id})
        await jobs.scan(again, settings=settings, service=service, reindexer=reindexer)
    finally:
        os.chmod(shut, 0o755)  # noqa: S103

    rows = await temp_db.fetch_all("SELECT rel_path, status FROM asset_locations ORDER BY rel_path")
    assert [(row["rel_path"], row["status"]) for row in rows] == [
        ("open/seen.mp4", "present"),
        ("shut/unseen.mp4", "present"),
    ], "a file the walk could not reach is still on the disk, and still in the library"


@POSIX_ONLY
def test_walk_confined_skips_a_base_that_leaves_the_root(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.mp4").write_bytes(b"x")
    link = root / "link"
    os.symlink(outside, link)

    refused = walking._walk_confined(root, link)
    assert refused.files == ()
    assert refused.looked is False

    (root / "real.mp4").write_bytes(b"y")
    assert [walked.rel_path for walked in walking._walk_confined(root, root).files] == ["real.mp4"]


@WINDOWS_ONLY
def test_walk_confined_skips_a_junction_that_leaves_the_root(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.mp4").write_bytes(b"x")
    link = root / "link"
    junction(link, outside)

    refused = walking._walk_confined(root, link)
    assert refused.files == ()
    assert refused.looked is False

    (root / "real.mp4").write_bytes(b"y")
    assert [walked.rel_path for walked in walking._walk_confined(root, root).files] == ["real.mp4"]


def test_a_file_that_vanishes_between_being_listed_and_being_asked_about_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "going.mp4").write_bytes(b"x")
    (root / "staying.mp4").write_bytes(b"y")

    real_stat = os.DirEntry.stat

    def stat_that_loses_one(self: os.DirEntry[str], **kwargs: Any) -> os.stat_result:
        if self.name == "going.mp4":
            raise OSError(2, "No such file or directory")
        return real_stat(self, **kwargs)

    monkeypatch.setattr(walking, "_LISTER", walking._scanned)
    monkeypatch.setattr(os.DirEntry, "stat", stat_that_loses_one)

    assert [walked.rel_path for walked in walking._walk_confined(root, root).files] == [
        "staying.mp4"
    ]


async def test_a_scan_payload_naming_something_that_is_not_a_folder_id_is_refused(
    context_for: Context,
    root: Root,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    context = await context_for(jobs.SCAN, {"root_id": root.id, "folder_id": 12})

    with pytest.raises(ValueError, match="folder_id"):
        await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)


async def test_a_scan_of_a_root_whose_folder_row_is_gone_says_so(
    context_for: Context,
    root: Root,
    root_path: Path,
    temp_db: Database,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "orphan.mp4", "testsrc=size=64x64:rate=10", VIDEO_SECONDS)
    await temp_db.execute("DELETE FROM folders WHERE root_id = ?", (root.id,))
    context = await context_for(jobs.SCAN, {"root_id": root.id})

    with pytest.raises(LookupError, match="has no folder row"):
        await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    await temp_db.execute("DELETE FROM library_roots WHERE id = ?", (root.id,))
    with pytest.raises(walking.RootIsGone):
        await sweeping._folder_for(context, root.id, "orphan.mp4")


async def test_a_file_that_could_not_be_opened_just_now_is_looked_at_again_next_pass(
    context_for: Context,
    root: Root,
    root_path: Path,
    temp_db: Database,
    settings: Settings,
    service: LibraryService,
    monkeypatch: pytest.MonkeyPatch,
    reindexer: RecordingReindexer,
) -> None:
    from sift.kernel.ingress import IngressRejected, Reason

    draw(root_path / "held.mp4", "testsrc=size=64x64:rate=10", VIDEO_SECONDS)
    opened = 0
    real_gate = verify_ingress

    def gate_that_fails_once(*args: object, **kwargs: object) -> object:
        nonlocal opened
        opened += 1
        if opened == 1:
            raise IngressRejected(Reason.UNREADABLE)
        return real_gate(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(taking_in, "verify_ingress", gate_that_fails_once)

    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)
    refused = await temp_db.fetch_all("SELECT * FROM scan_rejections WHERE root_id = ?", (root.id,))
    assert refused == [], "a file that could not be opened just now is not a refused file"

    second = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(second, settings=settings, service=service, reindexer=reindexer)

    assert opened == 2, "the second pass reads it again"
    assert await assets_in(temp_db) == 1


async def test_a_scan_that_sees_a_file_again_clears_what_a_moment_said_about_it(
    context_for: Context,
    root: Root,
    root_path: Path,
    temp_db: Database,
    settings: Settings,
    service: LibraryService,
    content_store: ContentStore,
    reindexer: RecordingReindexer,
) -> None:
    from sift.kernel.content import VerdictProduct

    draw(root_path / "seen.mp4", "testsrc=size=64x64:rate=10", VIDEO_SECONDS)
    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)
    rows = await temp_db.fetch_all("SELECT id FROM assets", ())
    asset_id = str(rows[0]["id"])
    await content_store.record_verdict(
        asset_id, VerdictProduct.FACES, code="no_copy", reason="away", transient=True
    )
    await content_store.record_verdict(
        asset_id, VerdictProduct.THUMBNAILS, code="no_frame", reason="none", transient=False
    )

    second = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(second, settings=settings, service=service, reindexer=reindexer)

    assert [v.product for v in await content_store.verdicts_of(asset_id)] == ["thumbnails"]


async def test_a_file_that_has_stayed_empty_is_remembered_and_one_just_made_is_not(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    old = root_path / "old.mp4"
    old.write_bytes(b"")
    long_ago = time.time_ns() - (taking_in.EMPTY_SETTLED_SECONDS + 60) * 1_000_000_000
    os.utime(old, ns=(long_ago, long_ago))
    (root_path / "new.mp4").write_bytes(b"")

    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    remembered = await service._db.fetch_all(
        "SELECT rel_path, reason FROM scan_rejections WHERE root_id = ? ORDER BY rel_path",
        (root.id,),
    )
    assert [(row["rel_path"], row["reason"]) for row in remembered] == [("old.mp4", "empty")]


async def test_a_file_still_being_written_is_left_for_the_next_pass_not_recorded_as_refused(
    context_for: Context,
    root: Root,
    root_path: Path,
    temp_db: Database,
    settings: Settings,
    service: LibraryService,
    content_store: ContentStore,
    monkeypatch: pytest.MonkeyPatch,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "growing.mp4", "testsrc=size=64x64:rate=10", VIDEO_SECONDS)

    from sift.kernel.content import FileStillChanging

    async def still_growing(*args: object, **kwargs: object) -> None:
        raise FileStillChanging("the file is still being written")

    monkeypatch.setattr(content_store, "ingest", still_growing)

    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    refused = await temp_db.fetch_all("SELECT * FROM scan_rejections WHERE root_id = ?", (root.id,))
    assert refused == [], "a file that was still being written is not a file that was refused"


async def test_a_file_the_walk_missed_but_which_is_really_there_is_left_alone(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "seen.mp4", "testsrc=size=64x64:rate=10", VIDEO_SECONDS)
    draw(root_path / "hidden.mp4", "testsrc=size=64x64:rate=10", VIDEO_SECONDS)
    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    real_walk = walking._walk_confined
    monkeypatch.setattr(
        jobs,
        "_walk_confined",
        lambda base, start, moved=None: _without(real_walk(base, start, moved), "hidden.mp4"),
    )
    again = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(again, settings=settings, service=service, reindexer=reindexer)

    rows = await temp_db.fetch_all("SELECT rel_path, status FROM asset_locations ORDER BY rel_path")
    assert [(row["rel_path"], row["status"]) for row in rows] == [
        ("hidden.mp4", "present"),
        ("seen.mp4", "present"),
    ]


def _without(walk: walking.Walk, name: str) -> walking.Walk:
    return walking.Walk(
        files=tuple(one for one in walk.files if one.rel_path != name),
        directories=walk.directories,
        looked=walk.looked,
    )


async def test_a_file_already_known_to_be_missing_is_not_swept_again(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    temp_db: Database,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "gone.mp4", "testsrc=size=64x64:rate=10", VIDEO_SECONDS)
    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)

    (root_path / "gone.mp4").unlink()
    second = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(second, settings=settings, service=service, reindexer=reindexer)

    third = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(third, settings=settings, service=service, reindexer=reindexer)

    rows = await temp_db.fetch_all("SELECT rel_path, status FROM asset_locations")
    assert [(row["rel_path"], row["status"]) for row in rows] == [("gone.mp4", "missing")]


async def test_the_scan_memory_is_left_alone_when_it_is_already_current(
    temp_db: Database, service: LibraryService, root: Root
) -> None:
    from sift.slices.library_roots.schema import SCAN_MEMORY_VERSION, initialize_scan_memory

    await temp_db.execute(
        "INSERT INTO scan_rejections"
        " (id, root_id, rel_path, size_bytes, mtime_ns, reason, detected, first_seen_at,"
        " last_seen_at) VALUES ('r', ?, 'a.mp4', 1, 1, 'why', 'what', 0, 0)",
        (root.id,),
    )

    async with temp_db.write() as connection:
        await initialize_scan_memory(connection, on_disk=SCAN_MEMORY_VERSION)

    survivors = await temp_db.fetch_all("SELECT id FROM scan_rejections")
    assert [row["id"] for row in survivors] == ["r"]


_REFUSALS_AT_2 = """
CREATE TABLE scan_rejections (
  id            TEXT PRIMARY KEY,
  root_id       TEXT NOT NULL REFERENCES library_roots(id) ON DELETE CASCADE,
  rel_path      TEXT NOT NULL,
  size_bytes    INTEGER NOT NULL,
  mtime_ns      INTEGER NOT NULL,
  reason        TEXT NOT NULL,
  detected      TEXT,
  first_seen_at INTEGER NOT NULL,
  last_seen_at  INTEGER NOT NULL,
  UNIQUE(root_id, rel_path)
)
"""


async def test_an_older_scan_memory_gets_its_later_columns_and_keeps_its_rows(
    temp_db: Database, root: Root
) -> None:
    from sift.slices.library_roots.schema import initialize_scan_memory

    async with temp_db.write() as connection:
        await connection.execute("DROP TABLE scan_rejections")
        await connection.execute(_REFUSALS_AT_2)
        await connection.execute(
            "INSERT INTO scan_rejections"
            " (id, root_id, rel_path, size_bytes, mtime_ns, reason, detected, first_seen_at,"
            " last_seen_at) VALUES ('r', ?, 'a.mp4', 1, 1, 'why', 'what', 0, 0)",
            (root.id,),
        )
        await initialize_scan_memory(connection, on_disk=2)

    rows = await temp_db.fetch_all("SELECT id, identity, on_disk, asset_id FROM scan_rejections")
    assert [tuple(row) for row in rows] == [("r", None, 1, None)]


async def test_a_refusal_under_the_retired_name_rule_is_forgotten_once_so_a_scan_reads_it_again(
    temp_db: Database, service: LibraryService, root: Root
) -> None:
    from sift.slices.library_roots.schema import initialize_scan_memory

    for row_id, reason in (
        ("named", "extension_contradicts_signature"),
        ("noise", "signature_not_allowed"),
    ):
        await temp_db.execute(
            "INSERT INTO scan_rejections"
            " (id, root_id, rel_path, size_bytes, mtime_ns, reason, detected, first_seen_at,"
            " last_seen_at) VALUES (?, ?, ?, 1, 1, ?, NULL, 0, 0)",
            (row_id, root.id, f"{row_id}.jpg", reason),
        )

    async with temp_db.write() as connection:
        await initialize_scan_memory(connection, on_disk=1)

    survivors = await temp_db.fetch_all("SELECT id FROM scan_rejections")
    assert [row["id"] for row in survivors] == ["noise"]
    assert await service.rejections_of_root(root.id) == {"noise.jpg": (1, 1)}


async def test_a_picture_refused_under_the_retired_rule_is_taken_in_by_the_next_scan(
    context_for: Context,
    temp_db: Database,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    from sift.slices.library_roots.schema import initialize_scan_memory

    drawn = root_path / "poster.png"
    draw(drawn, "testsrc2=size=64x48:rate=1")
    picture = drawn.rename(root_path / "poster.jpg")
    held = picture.stat()
    await temp_db.execute(
        "INSERT INTO scan_rejections"
        " (id, root_id, rel_path, size_bytes, mtime_ns, reason, detected, first_seen_at,"
        " last_seen_at) VALUES ('r', ?, 'poster.jpg', ?, ?, 'extension_contradicts_signature',"
        " 'image/png', 0, 0)",
        (root.id, held.st_size, held.st_mtime_ns),
    )
    async with temp_db.write() as connection:
        await initialize_scan_memory(connection, on_disk=1)

    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    rows = await temp_db.fetch_all(
        "SELECT a.mime FROM asset_locations l JOIN assets a ON a.id = l.asset_id"
        " WHERE l.rel_path = 'poster.jpg'"
    )
    assert [row["mime"] for row in rows] == ["image/png"]
    assert await service.rejection_count() == 0


async def test_a_second_copy_of_an_unprobed_file_asks_for_the_probe_that_was_lost(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    job_queue: JobQueue,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "one.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)

    queued = await probes_waiting(job_queue)
    assert len(queued) == 1
    await job_queue.cancel(queued[0])

    (root_path / "one.mp4").rename(root_path / "two.mp4")

    second = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(second, settings=settings, service=service, reindexer=reindexer)

    again = await job_queue.list(job_type=taking_in.PROBE, limit=100, parent_id=second.job.id)
    assert [job.type for job in again.jobs] == [taking_in.PROBE]


async def test_the_recovery_says_nothing_about_a_path_that_is_not_indexed(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    job_queue: JobQueue,
) -> None:
    context = await context_for(jobs.SCAN, {"root_id": root.id})

    await asking_for_probes._probe_if_it_never_was(
        context, root_id=root.id, rel_path="never-indexed.mp4"
    )

    assert await probes_waiting(job_queue) == []


async def test_a_file_that_has_already_been_read_is_not_read_again(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    content_store: ContentStore,
    temp_db: Database,
    job_queue: JobQueue,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "one.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)

    for job_id in await probes_waiting(job_queue):
        await job_queue.cancel(job_id)

    rows = await temp_db.fetch_all("SELECT id FROM assets")
    await content_store.record_probe(str(rows[0]["id"]), width=64, height=48)

    (root_path / "two.mp4").write_bytes((root_path / "one.mp4").read_bytes())

    second = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(second, settings=settings, service=service, reindexer=reindexer)

    assert await probes_waiting(job_queue) == []


async def test_a_folder_that_indexed_nothing_is_still_a_folder_sift_knows(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    library_store: LibraryStore,
) -> None:
    refused_file(root_path / "rejects" / "not-really.mp4")
    draw(root_path / "shoot" / "a.png", "testsrc2=size=64x48:rate=1")

    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    for name in ("rejects", "shoot"):
        assert await library_store.folder_at(root.id, name) is not None, name


class _Retention:
    def __init__(self, days: object) -> None:
        self._days = days

    async def get_app(self, key: str) -> object:
        return self._days if key == quarantine.KEEP_DAYS_KEY else None

    async def get_user(self, user_id: str, key: str) -> object:
        return None


def _quarantine(settings: Settings, name: str, *, at: int) -> Path:
    import json

    from sift.kernel.ingress import NOTE_SUFFIX

    settings.quarantine_dir.mkdir(parents=True, exist_ok=True)
    target = settings.quarantine_dir / name
    target.write_bytes(b"refused bytes")
    target.with_name(target.name + NOTE_SUFFIX).write_text(
        json.dumps({"reason": "not_decodable", "quarantined_at": at}), encoding="utf-8"
    )
    return target


async def test_the_sweep_removes_what_is_past_the_rule_and_leaves_the_next_run_to_the_scheduler(
    settings: Settings, job_queue: JobQueue, context_for: Context
) -> None:
    import time as clock

    now = int(clock.time())
    old = _quarantine(settings, "old.bin", at=now - 40 * 86_400)
    recent = _quarantine(settings, "recent.bin", at=now - 3 * 86_400)
    context = await context_for(jobs.QUARANTINE_PRUNE, {})

    await jobs.prune_quarantine(
        context, settings=settings, preferences=_Retention(30), queue=job_queue
    )

    assert not old.exists()
    assert recent.exists(), "and what is inside the rule is left alone"
    waiting = await job_queue.list(job_type=jobs.QUARANTINE_PRUNE, state=JobState.QUEUED, limit=5)
    assert waiting.total == 0, "the next run is the scheduler's to place, not the sweep's"


async def test_the_sweep_deletes_nothing_when_retention_is_off(
    settings: Settings, job_queue: JobQueue, context_for: Context
) -> None:
    kept = _quarantine(settings, "old.bin", at=0)
    context = await context_for(jobs.QUARANTINE_PRUNE, {})

    await jobs.prune_quarantine(
        context, settings=settings, preferences=_Retention(0), queue=job_queue
    )

    assert kept.exists(), "nothing is removed with the rule switched off"


@pytest.mark.unit
def test_a_walk_of_the_roots_own_top_folder_is_the_whole_root(root: Root) -> None:
    top = FolderRow(id="01HQTOP", root_id=root.id, parent_id=None, rel_path=ROOT_REL_PATH, name="m")

    assert jobs.scan_shape(root.id, top) == jobs.scan_shape(root.id) == {"root_id": root.id}


@pytest.mark.unit
def test_a_walk_of_a_folder_inside_the_root_stays_a_job_of_its_own(root: Root) -> None:
    one = FolderRow(id="01HQA", root_id=root.id, parent_id="01HQTOP", rel_path="a", name="a")
    two = FolderRow(id="01HQB", root_id=root.id, parent_id="01HQTOP", rel_path="b", name="b")

    assert jobs.scan_shape(root.id, one) == {"root_id": root.id, "folder_id": "01HQA"}
    assert jobs.scan_shape(root.id, one) != jobs.scan_shape(root.id, two)
    assert jobs.scan_shape(root.id, one) != jobs.scan_shape(root.id)


async def test_a_press_and_a_watchers_whole_root_walk_are_one_run(
    root: Root, job_queue: JobQueue, handlers: None
) -> None:
    _ = handlers
    top = FolderRow(id="01HQTOP", root_id=root.id, parent_id=None, rel_path=ROOT_REL_PATH, name="m")

    pressed = await job_queue.enqueue(jobs.SCAN, jobs.scan_shape(root.id), dedupe=True)
    watched = await job_queue.enqueue(jobs.SCAN, jobs.scan_shape(root.id, top), dedupe=True)

    assert pressed == watched
    assert (await job_queue.list(job_type=jobs.SCAN)).total == 1


async def test_two_different_sub_folders_are_two_runs(
    root: Root, job_queue: JobQueue, handlers: None
) -> None:
    _ = handlers
    one = FolderRow(id="01HQA", root_id=root.id, parent_id="01HQTOP", rel_path="a", name="a")
    two = FolderRow(id="01HQB", root_id=root.id, parent_id="01HQTOP", rel_path="b", name="b")

    await job_queue.enqueue(jobs.SCAN, jobs.scan_shape(root.id, one), dedupe=True)
    await job_queue.enqueue(jobs.SCAN, jobs.scan_shape(root.id, two), dedupe=True)

    assert (await job_queue.list(job_type=jobs.SCAN)).total == 2


async def test_a_pressed_library_scan_is_claimed_before_a_queued_machine_job(
    context_for: Context,
    root: Root,
    job_queue: JobQueue,
) -> None:
    _ = root
    behind = await job_queue.enqueue("probe", {"asset_id": "01HQ00000000000000000000AA"})

    context = await context_for(jobs.LIBRARY_SCAN, {}, priority=WAITED_ON_PRIORITY)
    await jobs.scan_everything(context)

    claimed = await job_queue.claim("worker-one")
    assert claimed is not None
    assert claimed.type == jobs.SCAN, "the pressed walk waited behind a file read"
    assert claimed.priority == WAITED_ON_PRIORITY
    assert claimed.id != behind


async def test_a_machine_started_library_scan_leaves_its_parts_at_the_ordinary_priority(
    context_for: Context,
    root: Root,
    job_queue: JobQueue,
) -> None:
    _ = root
    context = await context_for(jobs.LIBRARY_SCAN, {})
    await jobs.scan_everything(context)

    page = await job_queue.list(limit=10, parent_id=context.job.id)
    assert [one.priority for one in page.jobs] == [DEFAULT_PRIORITY]


async def _sweep_one_gone_copy(
    tmp_path: Path,
    *,
    marked: bool,
    copies: int = 1,
    canceled_after: int | None = None,
    writes: list[int] | None = None,
) -> list[int]:
    writes = [] if writes is None else writes
    read = 0

    async def locations(root_id: str, *, under: str) -> Any:
        nonlocal read
        for n in range(copies):
            read += 1
            yield SimpleNamespace(
                id=f"copy-{n}",
                rel_path=f"holiday-{n}.mp4",
                inside_an_archive=False,
                archive_rel_path=None,
            )

    def stopping() -> str | None:
        return STOP_TO_CANCEL if canceled_after is not None and read > canceled_after else None

    async def path_of(copy: Any) -> Path:
        return tmp_path / str(copy.rel_path)

    async def mark_many_missing(location_ids: list[str]) -> int:
        writes.append(len(location_ids))
        return len(location_ids) if marked else 0

    context = SimpleNamespace(
        library=SimpleNamespace(iter_locations_in_root=locations),
        content=SimpleNamespace(path_of=path_of, mark_many_missing=mark_many_missing),
        stopping=stopping,
        called_off=lambda: stopping() is not None,
        job=SimpleNamespace(id="the-scan"),
    )
    await sweeping._sweep(context, root_id="a-root", root_abs=tmp_path, under="", seen=set())  # type: ignore[arg-type]
    return writes


async def test_a_sweep_canceled_part_way_stops_at_the_next_row_keeping_its_marks(
    tmp_path: Path,
) -> None:
    writes: list[int] = []
    with pytest.raises(JobCanceled):
        await _sweep_one_gone_copy(
            tmp_path, marked=True, copies=450, canceled_after=250, writes=writes
        )
    assert writes == [200]


async def test_a_moved_folder_s_old_copies_are_marked_missing_a_page_to_a_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    uncached_log(monkeypatch, sweeping)
    with capture_logs() as logs:
        writes = await _sweep_one_gone_copy(tmp_path, marked=True, copies=450)

    assert writes == [200, 200, 50]
    assert [entry["files"] for entry in _marked_missing_events(logs)] == [450]


def _marked_missing_events(
    logs: list[MutableMapping[str, Any]],
) -> list[MutableMapping[str, Any]]:
    return [entry for entry in logs if entry["event"] == "library.scan_marked_missing"]


async def test_a_sweep_counts_the_copies_it_marked_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    uncached_log(monkeypatch, sweeping)
    with capture_logs() as logs:
        await _sweep_one_gone_copy(tmp_path, marked=True)

    assert [entry["files"] for entry in _marked_missing_events(logs)] == [1]


async def test_a_sweep_does_not_count_a_copy_another_pass_already_marked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    uncached_log(monkeypatch, sweeping)
    with capture_logs() as logs:
        await _sweep_one_gone_copy(tmp_path, marked=False)

    assert _marked_missing_events(logs) == []


async def finished(context: JobContext) -> None:
    assert await context.queue.complete(context.job.id, context.worker_id)


async def scans_asked_for(queue: JobQueue) -> list[dict[str, object]]:
    page = await queue.list(job_type=jobs.SCAN, limit=200)
    return [job.payload for job in page.jobs]
