# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import errno
import os
import shutil
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, LocationStatus, Root, VerdictProduct
from sift.kernel.db import Database, Row
from sift.kernel.ingress import Origin, verify_ingress
from sift.kernel.jobs import (
    JobQueue,
    register_handler,
)
from sift.slices.library_roots import jobs, sweeping, taking_in
from sift.slices.library_roots.schema import initialize_scan_memory
from sift.slices.library_roots.service import SKIPPED_COUNT, LibraryService
from sift.slices.library_roots.tests.conftest import (
    VIDEO_SECONDS,
    RecordingReindexer,
    draw,
    refused_file,
)
from sift.slices.library_roots.tests.test_jobs import (
    _SETTLES_INTO,
    Context,
    _nothing,
    assets_in,
    finished,
    scans_asked_for,
)
from sift.testing.denied_formats import make_sample


async def _remembered(service: LibraryService, root_id: str) -> list[Row]:
    return await service._db.fetch_all(
        "SELECT * FROM scan_rejections WHERE root_id = ? ORDER BY rel_path LIMIT 10", (root_id,)
    )


async def test_a_refused_file_is_never_opened_a_second_time(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    monkeypatch: pytest.MonkeyPatch,
    reindexer: RecordingReindexer,
) -> None:
    refused_file(root_path / "not-really.mp4")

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
    remembered = await _remembered(service, root.id)
    assert len(remembered) == 1
    assert remembered[0]["reason"]

    second = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(second, settings=settings, service=service, reindexer=reindexer)

    assert opened == 1, "the second pass must not read a file it has already refused"
    assert len(await _remembered(service, root.id)) == 1
    assert await service.rejection_count() == 1


async def test_a_refused_file_that_changes_is_looked_at_again(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    temp_db: Database,
    reindexer: RecordingReindexer,
) -> None:
    path = refused_file(root_path / "clip.mp4")
    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)
    assert await assets_in(temp_db) == 0

    path.unlink()
    draw(path, "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)

    second = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(second, settings=settings, service=service, reindexer=reindexer)

    assert await assets_in(temp_db) == 1, "a real file at a refused path is still a real file"
    assert await _remembered(service, root.id) == [], "and the refusal is stale"


async def test_the_catch_up_does_not_offer_a_refused_file_again(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    job_queue: JobQueue,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "clips" / "one.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    refused_file(root_path / "clips" / "not-really.mp4")
    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)
    await finished(first)
    assert len(await _remembered(service, root.id)) == 1

    shutil.copy(root_path / "clips" / "one.mp4", root_path / "clips" / "arrived.mp4")
    catching_up = await context_for(jobs.RECONCILE, {"root_id": root.id})
    await jobs.reconcile(catching_up, service=service)

    named: set[str] = set()
    for payload in await scans_asked_for(job_queue):
        carried = payload.get("paths", [])
        assert isinstance(carried, list)
        named.update(str(one) for one in carried)
    assert named == {"clips/arrived.mp4"}, "only the file that arrived is named"


async def test_a_refused_file_that_is_deleted_is_forgotten(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    gone = refused_file(root_path / "clips" / "not-really.mp4")
    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)
    assert await service.rejection_count() == 1
    gone.unlink()

    elsewhere = await context_for(jobs.SCAN, {"root_id": root.id, "paths": ["clips/other.mp4"]})
    await jobs.scan(elsewhere, settings=settings, service=service, reindexer=reindexer)
    assert await service.rejection_count() == 1, "a scan handed another path concluded nothing"

    again = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(again, settings=settings, service=service, reindexer=reindexer)
    assert await service.rejection_count() == 0, "the refusal of a file that has gone is forgotten"


async def test_a_refused_file_the_walk_did_not_list_but_is_still_there_is_not_forgotten(
    root_path: Path, service: LibraryService, monkeypatch: pytest.MonkeyPatch
) -> None:
    refused_file(root_path / "clips" / "still-here.mp4")
    forgets: list[str] = []

    async def counting_forget(*, root_id: str, rel_path: str) -> None:
        forgets.append(rel_path)

    monkeypatch.setattr(service, "forget_rejection", counting_forget)

    await sweeping._forget_gone_refusals(
        service,
        root_id="01R",
        root_abs=root_path,
        under="",
        refused={"clips/still-here.mp4": (1, 1)},
        walked=set(),
        only=None,
    )

    assert forgets == []


def test_only_a_definite_absence_counts_as_gone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "here.mp4").write_bytes(b"x")
    (root / "locked.mp4").write_bytes(b"x")
    real_stat = os.stat

    def stat(path: Any, *args: Any, **kwargs: Any) -> Any:
        if Path(path).name == "locked.mp4":
            raise PermissionError(errno.EACCES, "access is denied", str(path))
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", stat)

    gone = sweeping._definitely_gone(
        root, ["here.mp4", "locked.mp4", "../outside.mp4", "never-was.mp4"]
    )

    assert gone == ["never-was.mp4"]


async def test_a_whole_library_pass_that_is_switched_off_is_not_asked_for_and_the_scan_finishes(
    context_for: Context,
    root: Root,
    settings: Settings,
    service: LibraryService,
    job_queue: JobQueue,
    reindexer: RecordingReindexer,
) -> None:
    from sift.kernel.jobs.switchboard import Switch

    register_handler(_SETTLES_INTO, _nothing, name="Test job")

    async def off() -> bool:
        return False

    job_queue.switchboard.declare(
        Switch(key="test.off", refusal="switched off", on=off), _SETTLES_INTO
    )

    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(
        context,
        settings=settings,
        service=service,
        reindexer=reindexer,
        settles_into=(_SETTLES_INTO,),
    )

    assert (await job_queue.list(job_type=_SETTLES_INTO, limit=10)).total == 0


async def test_the_skipped_count_reads_its_own_index_and_never_the_removed_rows(
    temp_db: Database,
) -> None:
    await temp_db.initialize_schema()
    plan = await temp_db.fetch_all(
        "EXPLAIN QUERY PLAN " + SKIPPED_COUNT,  # nosemgrep: sift-no-string-built-sql
        (),
    )

    assert [row["detail"] for row in plan] == [
        "SCAN scan_rejections USING COVERING INDEX ix_scan_rejections_listed"
    ]


async def test_a_library_from_before_gains_the_index_of_listed_files_and_the_step_runs_twice(
    temp_db: Database,
) -> None:
    await temp_db.initialize_schema()
    await temp_db.execute("DROP INDEX ix_scan_rejections_listed")
    for _ in range(2):
        async with temp_db.write() as connection:
            await initialize_scan_memory(connection, on_disk=6)

    found = await temp_db.fetch_all(
        "SELECT name FROM sqlite_master WHERE name = 'ix_scan_rejections_listed'", ()
    )
    assert len(found) == 1


async def test_a_refused_format_that_cannot_be_read_again_just_now_is_not_remembered(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
    reindexer: RecordingReindexer,
) -> None:

    async def gone(_checked: object) -> str:
        raise OSError(errno.EIO, "the share went")

    make_sample("cfhd", root_path)
    with monkeypatch.context() as patched:
        patched.setattr(taking_in, "identity_file", gone)
        first = await context_for(jobs.SCAN, {"root_id": root.id})
        await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)
    assert await _remembered(service, root.id) == []
    second = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(second, settings=settings, service=service, reindexer=reindexer)
    (kept,) = await _remembered(service, root.id)
    assert (kept["reason"], kept["detected"]) == ("format_not_processed", "CineForm")
    assert await assets_in(temp_db) == 0


async def test_a_file_already_in_sift_stays_and_is_not_read_again_once_given_up_on(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    content_store: ContentStore,
    job_queue: JobQueue,
    temp_db: Database,
    reindexer: RecordingReindexer,
) -> None:
    path = make_sample("cfhd", root_path)
    held = await content_store.ingest(
        verify_ingress(path, origin=Origin.SCAN, settings=settings),
        root_id=root.id,
        rel_path=path.name,
    )
    await content_store.record_verdict(
        held.asset.id, VerdictProduct.PROBE, code="format_not_processed", reason="given up on"
    )
    os.utime(path, (1_700_000_000, 1_700_000_000))
    for _ in range(2):
        context = await context_for(jobs.SCAN, {"root_id": root.id})
        await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)
    assert await _remembered(service, root.id) == []
    assert await assets_in(temp_db) == 1
    location = await content_store.location_at(root.id, path.name)
    assert location is not None and location.status is LocationStatus.PRESENT
    assert (await job_queue.list(job_type=taking_in.PROBE, limit=10)).jobs == []
