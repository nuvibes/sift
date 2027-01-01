# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
import zipfile
from pathlib import Path

import pytest

from sift.kernel.access import Effect, ObjectType, Repository
from sift.kernel.config import Settings
from sift.kernel.content import LibraryStore, Root
from sift.kernel.db import Database
from sift.kernel.library_write import forget_folder
from sift.slices.library_roots import jobs, moved_folders, walking
from sift.slices.library_roots.service import LibraryService
from sift.testing.fixtures import Actors

from .conftest import RecordingReindexer, draw
from .test_jobs import Context


async def _scan(
    context_for: Context,
    root: Root,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)


async def test_a_folder_with_nothing_in_it_is_a_folder(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    library_store: LibraryStore,
) -> None:
    (root_path / "new-folder").mkdir()

    await _scan(context_for, root, settings, service, reindexer)

    assert await library_store.folder_at(root.id, "new-folder") is not None


async def test_a_folder_holding_only_files_sift_will_not_open_is_still_a_folder(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    library_store: LibraryStore,
) -> None:
    (root_path / "paperwork").mkdir()
    (root_path / "paperwork" / "notes.txt").write_text("nothing to index", encoding="utf-8")

    await _scan(context_for, root, settings, service, reindexer)

    assert await library_store.folder_at(root.id, "paperwork") is not None


async def test_a_renamed_folder_is_the_same_folder(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    library_store: LibraryStore,
) -> None:
    draw(root_path / "holidays" / "a.png", "testsrc2=size=64x48:rate=1")
    draw(root_path / "holidays" / "b.png", "testsrc2=size=48x64:rate=1")
    await _scan(context_for, root, settings, service, reindexer)
    before = await library_store.folder_at(root.id, "holidays")
    assert before is not None

    (root_path / "holidays").rename(root_path / "trips")
    await _scan(context_for, root, settings, service, reindexer)

    after = await library_store.folder_at(root.id, "trips")
    assert after is not None
    assert after.id == before.id
    assert after.name == "trips"
    assert await library_store.folder_at(root.id, "holidays") is None


async def test_a_renamed_folder_keeps_what_it_was_shared_with(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    library_store: LibraryStore,
    access: Repository,
    actors: Actors,
) -> None:
    draw(root_path / "holidays" / "a.png", "testsrc2=size=64x48:rate=1")
    draw(root_path / "holidays" / "b.png", "testsrc2=size=48x64:rate=1")
    await _scan(context_for, root, settings, service, reindexer)
    folder = await library_store.folder_at(root.id, "holidays")
    assert folder is not None
    await access.grant(ObjectType.FOLDER, folder.id, actors.guest.id, Effect.SHARE)

    (root_path / "holidays").rename(root_path / "trips")
    await _scan(context_for, root, settings, service, reindexer)

    moved = await library_store.folder_at(root.id, "trips")
    assert moved is not None
    kept = await access.grants_on(ObjectType.FOLDER, moved.id)
    assert [one.subject_user_id for one in kept] == [actors.guest.id]


async def test_a_renamed_folder_does_not_re_read_its_files(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    library_store: LibraryStore,
    temp_db: Database,
) -> None:
    draw(root_path / "holidays" / "a.png", "testsrc2=size=64x48:rate=1")
    draw(root_path / "holidays" / "b.png", "testsrc2=size=48x64:rate=1")
    await _scan(context_for, root, settings, service, reindexer)
    before = {
        (row["id"], row["asset_id"])
        for row in await temp_db.fetch_all("SELECT id, asset_id FROM asset_locations")
    }

    (root_path / "holidays").rename(root_path / "trips")
    reindexer.told.clear()
    await _scan(context_for, root, settings, service, reindexer)

    rows = await temp_db.fetch_all("SELECT id, asset_id, rel_path, status FROM asset_locations")
    assert {(row["id"], row["asset_id"]) for row in rows} == before
    assert sorted(str(row["rel_path"]) for row in rows) == ["trips/a.png", "trips/b.png"]
    assert {str(row["status"]) for row in rows} == {"present"}
    assert reindexer.told == []


async def test_a_folder_moved_deeper_takes_what_is_under_it(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    library_store: LibraryStore,
) -> None:
    draw(root_path / "shoot" / "inner" / "a.png", "testsrc2=size=64x48:rate=1")
    draw(root_path / "shoot" / "inner" / "b.png", "testsrc2=size=48x64:rate=1")
    await _scan(context_for, root, settings, service, reindexer)
    inner = await library_store.folder_at(root.id, "shoot/inner")
    assert inner is not None

    (root_path / "archive").mkdir()
    (root_path / "shoot").rename(root_path / "archive" / "shoot")
    await _scan(context_for, root, settings, service, reindexer)

    moved = await library_store.folder_at(root.id, "archive/shoot/inner")
    assert moved is not None
    assert moved.id == inner.id
    assert moved.name == "inner"


async def test_an_empty_folder_renamed_beside_nothing_else_is_recognised(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    library_store: LibraryStore,
) -> None:
    (root_path / "pending").mkdir()
    await _scan(context_for, root, settings, service, reindexer)
    before = await library_store.folder_at(root.id, "pending")
    assert before is not None

    (root_path / "pending").rename(root_path / "ready")
    await _scan(context_for, root, settings, service, reindexer)

    after = await library_store.folder_at(root.id, "ready")
    assert after is not None
    assert after.id == before.id


async def test_two_folders_that_swap_names_are_not_guessed_at(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    library_store: LibraryStore,
) -> None:
    (root_path / "one").mkdir()
    (root_path / "two").mkdir()
    await _scan(context_for, root, settings, service, reindexer)
    first = await library_store.folder_at(root.id, "one")
    second = await library_store.folder_at(root.id, "two")
    assert first is not None and second is not None

    (root_path / "one").rename(root_path / "three")
    (root_path / "two").rename(root_path / "four")
    await _scan(context_for, root, settings, service, reindexer)

    third = await library_store.folder_at(root.id, "three")
    fourth = await library_store.folder_at(root.id, "four")
    assert third is not None and fourth is not None
    assert {third.id, fourth.id} & {first.id, second.id} == set()


async def test_a_folder_copied_rather_than_moved_is_not_the_original(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    library_store: LibraryStore,
) -> None:
    draw(root_path / "shoot" / "a.png", "testsrc2=size=64x48:rate=1")
    draw(root_path / "shoot" / "b.png", "testsrc2=size=48x64:rate=1")
    await _scan(context_for, root, settings, service, reindexer)
    original = await library_store.folder_at(root.id, "shoot")
    assert original is not None

    copy = root_path / "copy"
    copy.mkdir()
    for name in ("a.png", "b.png"):
        (copy / name).write_bytes((root_path / "shoot" / name).read_bytes())
    await _scan(context_for, root, settings, service, reindexer)

    made = await library_store.folder_at(root.id, "copy")
    assert made is not None
    assert made.id != original.id
    assert await library_store.folder_at(root.id, "shoot") is not None


async def test_a_new_folder_the_walk_could_not_list_is_not_an_empty_folder_renamed(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    library_store: LibraryStore,
    access: Repository,
    actors: Actors,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (root_path / "pending").mkdir()
    await _scan(context_for, root, settings, service, reindexer)
    folder = await library_store.folder_at(root.id, "pending")
    assert folder is not None
    await access.grant(ObjectType.FOLDER, folder.id, actors.guest.id, Effect.SHARE)

    (root_path / "pending").rmdir()
    (root_path / "locked").mkdir()
    real = os.scandir

    def scandir(directory: Path) -> object:
        if Path(directory).name == "locked":
            raise PermissionError(13, "Access is denied")
        return real(directory)

    monkeypatch.setattr(walking, "_LISTER", walking._scanned)
    monkeypatch.setattr(os, "scandir", scandir)
    await _scan(context_for, root, settings, service, reindexer)

    locked = await library_store.folder_at(root.id, "locked")
    assert locked is not None
    assert locked.id != folder.id
    assert await access.grants_on(ObjectType.FOLDER, locked.id) == []


async def test_a_deleted_folder_loses_its_row_and_its_grants(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    library_store: LibraryStore,
    access: Repository,
    actors: Actors,
    temp_db: Database,
) -> None:
    (root_path / "gone").mkdir()
    await _scan(context_for, root, settings, service, reindexer)
    folder = await library_store.folder_at(root.id, "gone")
    assert folder is not None
    await access.grant(ObjectType.FOLDER, folder.id, actors.guest.id, Effect.SHARE)

    (root_path / "gone").rmdir()
    await _scan(context_for, root, settings, service, reindexer)

    assert await library_store.folder_at(root.id, "gone") is None
    left = await temp_db.fetch_all(
        "SELECT id FROM acl_grants WHERE object_type = ? AND object_id = ?",
        (ObjectType.FOLDER.value, folder.id),
    )
    assert left == []


async def test_a_walk_that_could_not_look_removes_nothing(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    library_store: LibraryStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    draw(root_path / "shoot" / "a.png", "testsrc2=size=64x48:rate=1")
    await _scan(context_for, root, settings, service, reindexer)
    before = await library_store.folder_at(root.id, "shoot")
    assert before is not None

    monkeypatch.setattr(
        jobs,
        "_walk_confined",
        lambda base, start, *_: walking.Walk(files=(), directories=(), looked=False),
    )
    await _scan(context_for, root, settings, service, reindexer)

    after = await library_store.folder_at(root.id, "shoot")
    assert after is not None
    assert after.id == before.id


async def test_a_scan_of_one_folder_leaves_the_rest_of_the_library_alone(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    library_store: LibraryStore,
) -> None:
    draw(root_path / "one" / "a.png", "testsrc2=size=64x48:rate=1")
    draw(root_path / "two" / "b.png", "testsrc2=size=48x64:rate=1")
    await _scan(context_for, root, settings, service, reindexer)
    other = await library_store.folder_at(root.id, "two")
    assert other is not None

    narrow = await library_store.folder_at(root.id, "one")
    assert narrow is not None
    context = await context_for(jobs.SCAN, {"root_id": root.id, "folder_id": narrow.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    still = await library_store.folder_at(root.id, "two")
    assert still is not None
    assert still.id == other.id


async def test_a_small_folder_is_not_mistaken_for_a_large_one_that_swallowed_it(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    library_store: LibraryStore,
) -> None:
    draw(root_path / "pair" / "a.png", "testsrc2=size=64x48:rate=1")
    draw(root_path / "pair" / "b.png", "testsrc2=size=48x64:rate=1")
    await _scan(context_for, root, settings, service, reindexer)
    small = await library_store.folder_at(root.id, "pair")
    assert small is not None

    big = root_path / "everything"
    big.mkdir()
    for index in range(12):
        draw(big / f"{index}.png", f"testsrc2=size={72 + index * 8}x48:rate=1")
    for name in ("a.png", "b.png"):
        (root_path / "pair" / name).rename(big / name)
    (root_path / "pair").rmdir()
    await _scan(context_for, root, settings, service, reindexer)

    landed = await library_store.folder_at(root.id, "everything")
    assert landed is not None
    assert landed.id != small.id


async def test_a_moved_folder_hangs_off_the_row_it_is_really_inside(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    library_store: LibraryStore,
) -> None:
    draw(root_path / "shoot" / "a.png", "testsrc2=size=64x48:rate=1")
    draw(root_path / "shoot" / "b.png", "testsrc2=size=48x64:rate=1")
    await _scan(context_for, root, settings, service, reindexer)

    (root_path / "archive").mkdir()
    (root_path / "shoot").rename(root_path / "archive" / "shoot")
    await _scan(context_for, root, settings, service, reindexer)

    holder = await library_store.folder_at(root.id, "archive")
    moved = await library_store.folder_at(root.id, "archive/shoot")
    assert holder is not None and moved is not None
    assert moved.parent_id == holder.id


async def test_a_renamed_folder_takes_its_archives_with_it(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    tmp_path: Path,
    temp_db: Database,
) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    where = root_path / "galleries" / "shoot.zip"
    where.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(where, "w", compression=zipfile.ZIP_DEFLATED) as writing:
        for index, name in enumerate(["one.png", "two.png"]):
            made = scratch / f"{index}-{name}"
            draw(made, f"testsrc2=size={64 + index * 8}x48:rate=1")
            writing.write(made, name)
            made.unlink()
    await _scan(context_for, root, settings, service, reindexer)

    (root_path / "galleries").rename(root_path / "shoots")
    await _scan(context_for, root, settings, service, reindexer)

    rows = await temp_db.fetch_all(
        "SELECT rel_path, archive_rel_path FROM asset_locations ORDER BY rel_path"
    )
    assert [str(row["archive_rel_path"]) for row in rows] == [
        "shoots/shoot.zip",
        "shoots/shoot.zip",
    ]
    assert all(str(row["rel_path"]).startswith("shoots/shoot.zip/") for row in rows)


async def test_two_folders_holding_the_same_thing_are_not_guessed_at(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    library_store: LibraryStore,
) -> None:
    for folder in ("left", "right"):
        for name, source in (("a.png", "size=64x48"), ("b.png", "size=48x64")):
            draw(root_path / folder / name, f"testsrc2={source}:rate=1")
    await _scan(context_for, root, settings, service, reindexer)
    before = {
        (await library_store.folder_at(root.id, "left")),
        (await library_store.folder_at(root.id, "right")),
    }
    assert None not in before

    (root_path / "left").rename(root_path / "one")
    (root_path / "right").rename(root_path / "two")
    await _scan(context_for, root, settings, service, reindexer)

    after = [
        await library_store.folder_at(root.id, "one"),
        await library_store.folder_at(root.id, "two"),
    ]
    assert all(one is not None for one in after)
    assert {one.id for one in after if one} & {one.id for one in before if one} == set()


async def test_a_deleted_folder_whose_files_are_deeper_is_not_matched_to_a_new_empty_one(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    library_store: LibraryStore,
    access: Repository,
    actors: Actors,
) -> None:
    draw(root_path / "shoot" / "inner" / "a.png", "testsrc2=size=64x48:rate=1")
    await _scan(context_for, root, settings, service, reindexer)
    shoot = await library_store.folder_at(root.id, "shoot")
    assert shoot is not None
    await access.grant(ObjectType.FOLDER, shoot.id, actors.guest.id, Effect.SHARE)

    (root_path / "shoot" / "inner" / "a.png").unlink()
    (root_path / "shoot" / "inner").rmdir()
    (root_path / "shoot").rmdir()
    (root_path / "somewhere-else").mkdir()
    await _scan(context_for, root, settings, service, reindexer)

    landed = await library_store.folder_at(root.id, "somewhere-else")
    assert landed is not None
    assert landed.id != shoot.id
    assert await access.grants_on(ObjectType.FOLDER, landed.id) == []


def test_a_recorded_file_that_is_not_on_the_disk_at_all_counts_for_nothing() -> None:
    assert moved_folders._overlap({("gone.png", 10)}, {("here.png", 10)}) == 0
    assert moved_folders._overlap({("gone.png", 10), ("here.png", 10)}, {("here.png", 10)}) == 1


def test_a_file_of_the_same_name_and_a_different_size_is_not_the_same_file() -> None:
    assert moved_folders._overlap({("cover.jpg", 10)}, {("cover.jpg", 99)}) == 0


def test_a_file_whose_size_nobody_knows_is_matched_on_its_name() -> None:
    assert moved_folders._overlap({("gallery.zip", None)}, {("gallery.zip", 4096)}) == 1
    assert moved_folders._overlap({("gallery.zip", 4096)}, {("gallery.zip", None)}) == 1


async def test_a_folder_is_not_recognised_onto_a_path_something_else_already_holds(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    library_store: LibraryStore,
) -> None:
    draw(root_path / "holidays" / "a.png", "testsrc2=size=64x48:rate=1")
    draw(root_path / "trips" / "b.png", "testsrc2=size=48x64:rate=1")
    await _scan(context_for, root, settings, service, reindexer)
    holidays = await library_store.folder_at(root.id, "holidays")
    trips = await library_store.folder_at(root.id, "trips")
    assert holidays is not None and trips is not None

    (root_path / "trips" / "b.png").unlink()
    (root_path / "trips").rmdir()
    (root_path / "holidays").rename(root_path / "trips")
    await _scan(context_for, root, settings, service, reindexer)

    after = await library_store.folder_at(root.id, "trips")
    assert after is not None
    assert after.id == trips.id, "the row already there keeps the path, rather than being replaced"


async def test_a_folder_is_not_recognised_onto_a_path_another_recognition_just_took(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    library_store: LibraryStore,
) -> None:
    draw(root_path / "alpha" / "a.png", "testsrc2=size=64x48:rate=1")
    draw(root_path / "beta" / "b.png", "testsrc2=size=48x64:rate=1")
    await _scan(context_for, root, settings, service, reindexer)
    alpha = await library_store.folder_at(root.id, "alpha")
    beta = await library_store.folder_at(root.id, "beta")
    assert alpha is not None and beta is not None

    (root_path / "alpha").rename(root_path / "held")
    (root_path / "beta").rename(root_path / "x")
    (root_path / "held").rename(root_path / "x" / "y")
    await _scan(context_for, root, settings, service, reindexer)

    inside = await library_store.folder_at(root.id, "x/y")
    assert inside is not None
    assert inside.id == alpha.id, "the one that got there first is recognised"

    outer = await library_store.folder_at(root.id, "x")
    assert outer is not None
    assert outer.id != beta.id, "and the one that arrived second is a new folder, not that one"


async def test_forgetting_a_folder_takes_the_grants_before_the_row(
    library_store: LibraryStore, access: Repository, actors: Actors, root: Root
) -> None:
    top = await library_store.upsert_folder(root.id, "clips")
    under = await library_store.upsert_folder(root.id, "clips/holiday")
    await access.grant(ObjectType.FOLDER, top.id, actors.guest.id, Effect.SHARE)
    await access.grant(ObjectType.FOLDER, under.id, actors.guest.id, Effect.SHARE)

    assert await forget_folder(library_store, access, top.id) is True

    assert await library_store.get_folder(top.id) is None
    assert await library_store.get_folder(under.id) is None, "the row under it cascaded"
    assert await access.grants_on(ObjectType.FOLDER, top.id) == []
    assert await access.grants_on(ObjectType.FOLDER, under.id) == [], (
        "a grant on a folder that has gone is a share waiting for whoever is given that id next"
    )


async def test_forgetting_a_folder_that_has_already_gone_is_not_a_failure(
    library_store: LibraryStore, access: Repository, root: Root
) -> None:
    top = await library_store.upsert_folder(root.id, "clips")
    under = await library_store.upsert_folder(root.id, "clips/holiday")
    await forget_folder(library_store, access, top.id)

    assert await forget_folder(library_store, access, under.id) is False
