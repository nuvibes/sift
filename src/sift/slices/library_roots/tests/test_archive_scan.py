# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import os
import time
import zipfile
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest
from structlog.testing import capture_logs

from sift.kernel import log as sift_log
from sift.kernel.archives import ArchiveRefused, extract_member
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, LocationStatus, Root
from sift.kernel.jobs import JobContext, JobQueue
from sift.slices.library_roots import jobs, taking_in
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.tests.conftest import RecordingReindexer, draw
from sift.testing.denied_formats import make_sample
from sift.testing.logs import uncached_log

Context = Callable[[str, dict[str, object]], Awaitable[JobContext]]


def gallery(where: Path, names: list[str], scratch: Path) -> Path:
    where.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(where, "w", compression=zipfile.ZIP_DEFLATED) as writing:
        for index, name in enumerate(names):
            made = scratch / f"{index}-{name}"
            draw(made, f"testsrc2=size={64 + index * 8}x48:rate=1")
            writing.write(made, name)
            made.unlink()
    return where


async def _scan(
    context_for: Context,
    root: Root,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    *,
    archive_settled: jobs.ArchiveSettled | None = None,
    paths: list[str] | None = None,
) -> None:
    named = {} if paths is None else {"paths": paths}
    context = await context_for(jobs.SCAN, {"root_id": root.id, **named})
    await jobs.scan(
        context,
        settings=settings,
        service=service,
        reindexer=reindexer,
        archive_settled=archive_settled,
    )


async def test_a_zip_of_pictures_becomes_pictures_and_never_an_asset_of_its_own(
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    content_store: ContentStore,
) -> None:
    gallery(root_path / "shoot.zip", ["01.png", "02.png", "03.png"], tmp_path)
    await _scan(context_for, root, settings, service, reindexer)

    locations = []
    for asset_id in reindexer.told:
        locations.extend(await content_store.locations(asset_id))
    assert len(reindexer.told) == 3
    assert {Path(one.rel_path).name for one in locations} == {"01.png", "02.png", "03.png"}
    assert all(one.inside_an_archive for one in locations)
    assert all(one.archive_rel_path == "shoot.zip" for one in locations)
    assert await content_store.location_at(root.id, "shoot.zip") is None, (
        "the archive itself was indexed as a file"
    )


async def test_nothing_is_unpacked_and_the_library_is_untouched(
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    gallery(root_path / "shoot.zip", ["01.png", "02.png", "03.png"], tmp_path)
    before = {
        path.relative_to(root_path): path.read_bytes()
        for path in sorted(root_path.rglob("*"))
        if path.is_file()
    }
    await _scan(context_for, root, settings, service, reindexer)

    after = {
        path.relative_to(root_path): path.read_bytes()
        for path in sorted(root_path.rglob("*"))
        if path.is_file()
    }
    assert after == before

    kept = list((settings.cache_dir / "incoming").rglob("*")) if settings.cache_dir.exists() else []
    assert [one for one in kept if one.is_file()] == [], "a member was left behind in the cache"
    materialised = settings.cache_dir / ContentStore.ARCHIVE_CACHE
    assert not materialised.exists(), "pictures were materialised before anybody looked at one"


async def test_a_picture_is_pulled_back_out_on_demand_and_then_kept(
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    content_store: ContentStore,
) -> None:
    gallery(root_path / "shoot.zip", ["01.png", "02.png", "03.png"], tmp_path)
    await _scan(context_for, root, settings, service, reindexer)

    location = (await content_store.locations(reindexer.told[0]))[0]
    first = await content_store.path_of(location)
    assert first.is_file()
    assert first.read_bytes()[:4] == b"\x89PNG"
    assert settings.cache_dir in first.parents

    marker = b"\x89PNG" + b"already-here"
    first.write_bytes(marker)
    again = await content_store.path_of(location)
    assert again == first
    assert again.read_bytes() == marker, "it went back to the archive for something already cached"


async def test_the_pictures_pulled_out_of_archives_cannot_fill_the_cache(
    monkeypatch: pytest.MonkeyPatch,
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    content_store: ContentStore,
) -> None:
    monkeypatch.setattr(ContentStore, "ARCHIVE_CACHE_BUDGET", 1)
    gallery(root_path / "shoot.zip", ["01.png", "02.png", "03.png"], tmp_path)
    await _scan(context_for, root, settings, service, reindexer)

    last = None
    for asset_id in reindexer.told:
        last = await content_store.path_of((await content_store.locations(asset_id))[0])

    assert last is not None and last.is_file(), "the cap deleted the picture it was asked for"
    held = [
        one for one in (settings.cache_dir / ContentStore.ARCHIVE_CACHE).rglob("*") if one.is_file()
    ]
    assert held == [last], "everything but the picture just asked for should have been dropped"


async def test_the_archive_is_offered_for_grouping_once_with_its_pictures_in_order(
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    gallery(root_path / "shoot.zip", ["01.png", "02.png", "03.png"], tmp_path)
    settled: list[tuple[str, str, str, list[str]]] = []

    async def remember(root_id: str, rel_path: str, name: str, asset_ids: list[str]) -> None:
        settled.append((root_id, rel_path, name, asset_ids))

    await _scan(context_for, root, settings, service, reindexer, archive_settled=remember)

    assert len(settled) == 1
    root_id, rel_path, name, asset_ids = settled[0]
    assert (rel_path, name) == ("shoot.zip", "shoot")
    assert root_id == root.id
    assert asset_ids == reindexer.told


async def test_a_grouping_that_fails_does_not_take_the_scan_down(
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    gallery(root_path / "shoot.zip", ["01.png", "02.png", "03.png"], tmp_path)

    async def refuses(root_id: str, rel_path: str, name: str, asset_ids: list[str]) -> None:
        raise RuntimeError("no")

    await _scan(context_for, root, settings, service, reindexer, archive_settled=refuses)
    assert len(reindexer.told) == 3


async def test_a_grouping_that_fails_says_why_in_the_log(
    monkeypatch: pytest.MonkeyPatch,
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    gallery(root_path / "shoot.zip", ["01.png", "02.png", "03.png"], tmp_path)

    async def refuses(root_id: str, rel_path: str, name: str, asset_ids: list[str]) -> None:
        raise RuntimeError("the set could not be made")

    uncached_log(monkeypatch, taking_in)
    with capture_logs() as logs:
        await _scan(context_for, root, settings, service, reindexer, archive_settled=refuses)

    (warning,) = [one for one in logs if one["event"] == "library.archive_settle_failed"]
    assert warning["error"] == "the set could not be made"
    assert warning["error_kind"] == "RuntimeError"


async def test_two_scans_meeting_one_archive_take_it_in_once(
    monkeypatch: pytest.MonkeyPatch,
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    where = gallery(root_path / "shoot.zip", ["01.png", "02.png", "03.png"], tmp_path)
    stale = time.time() - 3600
    os.utime(where, (stale, stale))
    pulled: list[str] = []
    original = extract_member

    def counting(archive: Path, member: str, *args: object, **kwargs: object) -> object:
        pulled.append(member)
        return original(archive, member, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(taking_in, "extract_member", counting)
    grouping = 0
    groupings: list[list[str]] = []

    async def remember(root_id: str, rel_path: str, name: str, asset_ids: list[str]) -> None:
        nonlocal grouping
        grouping += 1
        assert grouping == 1, "two scans asked for the same set at the same time"
        await asyncio.sleep(0.05)
        groupings.append(asset_ids)
        grouping -= 1

    watched = ["shoot.zip"]
    await asyncio.gather(
        _scan(context_for, root, settings, service, reindexer, archive_settled=remember),
        _scan(
            *(context_for, root, settings, service, reindexer),
            archive_settled=remember,
            paths=watched,
        ),
    )

    assert sorted(pulled) == ["01.png", "02.png", "03.png"]
    assert len(reindexer.told) == 3
    assert groupings == [reindexer.told, reindexer.told]
    assert taking_in._IN_HAND == {}, "a finished take-in kept its claim"


async def test_an_unchanged_archive_is_offered_for_grouping_again_on_the_next_scan(
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    where = gallery(root_path / "shoot.zip", ["01.png", "02.png", "03.png"], tmp_path)
    stale = time.time() - 3600
    os.utime(where, (stale, stale))
    await _scan(context_for, root, settings, service, reindexer)
    settled: list[list[str]] = []

    async def remember(root_id: str, rel_path: str, name: str, asset_ids: list[str]) -> None:
        settled.append(asset_ids)

    await _scan(context_for, root, settings, service, reindexer, archive_settled=remember)

    assert settled == [reindexer.told]
    assert len(reindexer.told) == 3


async def test_a_second_scan_takes_nothing_in_and_opens_nothing(
    monkeypatch: pytest.MonkeyPatch,
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    where = gallery(root_path / "shoot.zip", ["01.png", "02.png", "03.png"], tmp_path)
    stale = time.time() - 3600
    os.utime(where, (stale, stale))

    await _scan(context_for, root, settings, service, reindexer)
    assert len(reindexer.told) == 3

    def refuses(*args: object, **kwargs: object) -> int:
        raise AssertionError("an unchanged archive was opened and read again")

    monkeypatch.setattr(taking_in, "extract_member", refuses)
    reindexer.told.clear()
    await _scan(context_for, root, settings, service, reindexer)
    assert reindexer.told == []


async def test_deleting_the_archive_takes_its_pictures_off_the_wall(
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    content_store: ContentStore,
) -> None:
    gallery(root_path / "shoot.zip", ["01.png", "02.png", "03.png"], tmp_path)
    await _scan(context_for, root, settings, service, reindexer)
    assert len(reindexer.told) == 3
    await content_store.path_of((await content_store.locations(reindexer.told[0]))[0])

    (root_path / "shoot.zip").unlink()
    await _scan(context_for, root, settings, service, reindexer)

    for asset_id in reindexer.told:
        for location in await content_store.locations(asset_id):
            assert location.status is LocationStatus.MISSING, location.rel_path


async def test_deleting_the_archive_takes_its_pictures_off_the_wall_when_it_is_NAMED(
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    content_store: ContentStore,
) -> None:
    gallery(root_path / "shoot.zip", ["01.png", "02.png", "03.png"], tmp_path)
    await _scan(context_for, root, settings, service, reindexer)
    assert len(reindexer.told) == 3

    (root_path / "shoot.zip").unlink()
    named = await context_for(jobs.SCAN, {"root_id": root.id, "paths": ["shoot.zip"]})
    await jobs.scan(named, settings=settings, service=service, reindexer=reindexer)

    for asset_id in reindexer.told:
        for location in await content_store.locations(asset_id):
            assert location.status is LocationStatus.MISSING, location.rel_path


async def test_a_picture_taken_out_of_an_archive_that_is_still_there_goes_missing_too(
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    content_store: ContentStore,
) -> None:
    gallery(root_path / "shoot.zip", ["01.png", "02.png", "03.png"], tmp_path)
    await _scan(context_for, root, settings, service, reindexer)
    kept = list(reindexer.told)

    gallery(root_path / "shoot.zip", ["01.png", "02.png"], tmp_path)
    await _scan(context_for, root, settings, service, reindexer)

    missing = [
        location.rel_path
        for asset_id in kept
        for location in await content_store.locations(asset_id)
        if location.status is LocationStatus.MISSING
    ]
    assert len(missing) == 1, missing


async def test_an_archive_that_is_refused_leaves_the_rest_of_the_library_indexed(
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    (root_path / "broken.zip").write_bytes(b"not an archive at all")
    draw(root_path / "photo.png", "testsrc2=size=64x48:rate=1")

    await _scan(context_for, root, settings, service, reindexer)
    assert len(reindexer.told) == 1


async def test_a_video_inside_an_archive_is_left_alone(
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    made = tmp_path / "clip.mp4"
    draw(made, "testsrc2=size=64x48:rate=5", 1)
    with zipfile.ZipFile(root_path / "mixed.zip", "w") as writing:
        writing.write(made, "clip.mp4")
        picture = tmp_path / "p.png"
        draw(picture, "testsrc2=size=64x48:rate=1")
        writing.write(picture, "a.png")

    await _scan(context_for, root, settings, service, reindexer)
    assert len(reindexer.told) == 1


@pytest.mark.parametrize("name", ["../escaped.png", "..\\escaped.png"])
async def test_an_archive_naming_a_file_outside_itself_indexes_nothing(
    name: str,
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    good = tmp_path / "good.png"
    draw(good, "testsrc2=size=64x48:rate=1")
    with zipfile.ZipFile(root_path / "slip.zip", "w") as writing:
        writing.write(good, "good.png")
        writing.write(good, name)

    await _scan(context_for, root, settings, service, reindexer)
    assert reindexer.told == []
    assert not (root_path.parent / "escaped.png").exists()


async def test_an_archive_that_was_refused_once_is_not_opened_again(
    monkeypatch: pytest.MonkeyPatch,
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    (root_path / "broken.zip").write_bytes(b"not an archive at all")
    await _scan(context_for, root, settings, service, reindexer)
    assert reindexer.told == []

    def refuses(*args: object, **kwargs: object) -> list[object]:
        raise AssertionError("a refused archive was opened again")

    monkeypatch.setattr(taking_in, "inspect_archive", refuses)
    await _scan(context_for, root, settings, service, reindexer)
    assert reindexer.told == []


async def test_an_archive_holding_nothing_worth_taking_is_not_an_error(
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    made = tmp_path / "clip.mp4"
    draw(made, "testsrc2=size=64x48:rate=5", 1)
    with zipfile.ZipFile(root_path / "footage.zip", "w") as writing:
        writing.write(made, "clip.mp4")
        writing.writestr("readme.txt", "nothing here")

    await _scan(context_for, root, settings, service, reindexer)

    assert reindexer.told == []


async def test_a_member_that_will_not_come_out_leaves_the_rest_of_the_archive_indexed(
    monkeypatch: pytest.MonkeyPatch,
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    gallery(root_path / "shoot.zip", ["01.png", "02.png"], tmp_path)
    real = extract_member
    calls: list[str] = []

    def one_bad(archive: Path, member: str, *args: object, **kwargs: object) -> int:
        calls.append(member)
        if member == "01.png":
            raise ArchiveRefused("that one will not come out")
        return real(archive, member, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(taking_in, "extract_member", one_bad)
    await _scan(context_for, root, settings, service, reindexer)

    assert calls == ["01.png", "02.png"]
    assert len(reindexer.told) == 1


async def test_a_member_the_ingress_gate_refuses_is_dropped_and_the_shoot_is_not(
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    good = tmp_path / "good.png"
    draw(good, "testsrc2=size=64x48:rate=1")
    with zipfile.ZipFile(root_path / "shoot.zip", "w") as writing:
        writing.write(good, "01.png")
        writing.writestr("02.png", b"\x89PNG\r\n\x1a\n" + b"not a picture" * 40)

    await _scan(context_for, root, settings, service, reindexer)

    assert len(reindexer.told) == 1


async def test_a_member_in_a_format_sift_leaves_out_is_dropped_whatever_its_name(
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    good = tmp_path / "good.png"
    draw(good, "testsrc2=size=64x48:rate=1")
    with zipfile.ZipFile(root_path / "shoot.zip", "w") as writing:
        writing.write(good, "01.png")
        writing.write(make_sample("cfhd", tmp_path), "02.png")

    await _scan(context_for, root, settings, service, reindexer)

    assert len(reindexer.told) == 1


async def test_members_refused_for_what_they_are_are_one_line_for_the_archive_never_a_warning_each(
    monkeypatch: pytest.MonkeyPatch,
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    good = tmp_path / "good.png"
    draw(good, "testsrc2=size=64x48:rate=1")
    with zipfile.ZipFile(root_path / "shoot.zip", "w") as writing:
        writing.write(good, "01.png")
        for index in range(3):
            writing.writestr(f"{index:02d}-plain.png", f"plain words {index} ".encode() * 40)
    uncached_log(monkeypatch, taking_in)
    monkeypatch.setattr(sift_log, "_security_log", None)

    with capture_logs() as logs:
        await _scan(context_for, root, settings, service, reindexer)

    assert [one for one in logs if one["event"] == "security.ingress_rejected"] == []
    (line,) = [one for one in logs if one["event"] == "library.archive_indexed"]
    assert (line["passed_over"], sum(line["refused"].values())) == (3, 3)


async def test_the_same_picture_twice_in_one_archive_is_one_asset_still_waiting_to_be_probed(
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    job_queue: JobQueue,
) -> None:
    made = tmp_path / "one.png"
    draw(made, "testsrc2=size=64x48:rate=1")
    with zipfile.ZipFile(root_path / "shoot.zip", "w") as writing:
        writing.write(made, "01.png")
        writing.write(made, "02.png")

    await _scan(context_for, root, settings, service, reindexer)

    assert len(reindexer.told) == 1
    page = await job_queue.list(job_type=taking_in.PROBE, limit=100)
    assert len(page.jobs) == 1, "the same file was queued for probing twice"


async def test_an_archive_that_cannot_be_opened_leaves_its_pictures_on_the_wall(
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    content_store: ContentStore,
) -> None:
    gallery(root_path / "shoot.zip", ["01.png", "02.png"], tmp_path)
    await _scan(context_for, root, settings, service, reindexer)
    kept = list(reindexer.told)
    assert len(kept) == 2

    (root_path / "shoot.zip").write_bytes(b"the file is there and it is rubbish")
    await _scan(context_for, root, settings, service, reindexer)

    for asset_id in kept:
        for location in await content_store.locations(asset_id):
            assert location.status is LocationStatus.PRESENT, location.rel_path


async def test_an_archive_that_cannot_be_read_at_all_leaves_its_pictures_on_the_wall(
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    content_store: ContentStore,
) -> None:
    gallery(root_path / "shoot.zip", ["01.png", "02.png"], tmp_path)
    await _scan(context_for, root, settings, service, reindexer)
    kept = list(reindexer.told)
    assert len(kept) == 2

    (root_path / "shoot.zip").write_bytes(b"there and unreadable")
    await _scan(context_for, root, settings, service, reindexer)

    for asset_id in kept:
        for location in await content_store.locations(asset_id):
            assert location.status is LocationStatus.PRESENT, location.rel_path


async def test_a_picture_already_read_once_is_not_queued_to_be_read_again(
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    content_store: ContentStore,
    job_queue: JobQueue,
) -> None:
    made = tmp_path / "one.png"
    draw(made, "testsrc2=size=64x48:rate=1")
    with zipfile.ZipFile(root_path / "first.zip", "w") as writing:
        writing.write(made, "01.png")
    await _scan(context_for, root, settings, service, reindexer)
    asset_id = reindexer.told[0]
    await content_store.record_probe(asset_id, width=64, height=48)
    before = len((await job_queue.list(job_type=taking_in.PROBE, limit=100)).jobs)

    with zipfile.ZipFile(root_path / "second.zip", "w") as writing:
        writing.write(made, "01.png")
    await _scan(context_for, root, settings, service, reindexer)

    locations = await content_store.locations(asset_id)
    assert {Path(one.archive_rel_path or "").name for one in locations} == {
        "first.zip",
        "second.zip",
    }
    after = len((await job_queue.list(job_type=taking_in.PROBE, limit=100)).jobs)
    assert after == before, "a file that had already been read was queued to be read again"


async def test_an_archive_refused_on_a_later_pass_keeps_the_pictures_it_already_gave(
    monkeypatch: pytest.MonkeyPatch,
    context_for: Context,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    content_store: ContentStore,
) -> None:
    gallery(root_path / "shoot.zip", ["01.png", "02.png"], tmp_path)
    await _scan(context_for, root, settings, service, reindexer)
    kept = list(reindexer.told)
    assert len(kept) == 2

    def refuses(*args: object, **kwargs: object) -> list[object]:
        raise ArchiveRefused("not this time")

    monkeypatch.setattr(taking_in, "inspect_archive", refuses)
    await _scan(context_for, root, settings, service, reindexer)

    for asset_id in kept:
        for location in await content_store.locations(asset_id):
            assert location.status is LocationStatus.PRESENT, location.rel_path
