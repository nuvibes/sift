# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath
from typing import cast

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel import lanes
from sift.kernel.access import Role
from sift.kernel.access.history_events import events_of_entity, events_recent
from sift.kernel.config import Settings
from sift.kernel.content import (
    LibraryError,
    LibraryStore,
    NotAFolder,
    NotWritable,
    ReservedPath,
    RootKind,
    RootOverlap,
    check_name,
    check_not_reserved,
    overlaps,
    subtree_prefix,
)
from sift.kernel.content import library as library_module
from sift.kernel.content.dashboard_names import names_for_assets, names_for_roots
from sift.kernel.content.library import keep_whole_places_named, named_after
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor
from sift.kernel.storage_waits import NOT_ANSWERING
from sift.kernel.tests.silent_disk import SilentDisk
from sift.testing.fixtures import Actors, create_user, hide
from sift.testing.steps import Counted

pytestmark = pytest.mark.usefixtures("library_store")


@pytest.fixture
def library(tmp_path: Path) -> Path:
    directory = tmp_path / "library"
    directory.mkdir()
    return directory


async def make_asset(database: Database, root_id: str, folder_id: str | None, path: str) -> str:
    asset_id = new_id()
    await database.execute(
        "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'video', 1)",
        (asset_id, f"digest-{asset_id}"),
    )
    await database.execute(
        "INSERT INTO asset_locations "
        "(id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at) "
        "VALUES (?, ?, ?, ?, ?, ?, 1, 1)",
        (new_id(), asset_id, root_id, folder_id, path, path.rsplit("/", 1)[-1]),
    )
    return asset_id


async def rel_paths(database: Database) -> list[str]:
    rows = await database.fetch_all("SELECT rel_path FROM asset_locations ORDER BY rel_path")
    return [str(row["rel_path"]) for row in rows]


@pytest.mark.parametrize(
    ("place", "name"),
    [
        (PureWindowsPath("D:/media"), "media"),
        (PureWindowsPath("D:/"), "D:"),
        (PureWindowsPath("//10.0.0.9/Stash"), "Stash"),
        (PureWindowsPath("//10.0.0.9/Stash/films"), "films"),
        (PurePosixPath("/mnt/films"), "films"),
        (PurePosixPath("/"), "/"),
    ],
)
def test_a_whole_drive_or_share_is_named_without_its_computer(place: PurePath, name: str) -> None:
    assert named_after(place) == name


@pytest.mark.skipif(sys.platform != "win32", reason="a share's path is a Windows one")
async def test_a_whole_share_named_by_its_path_is_renamed_at_start(
    library_store: LibraryStore, temp_db: Database, library: Path
) -> None:
    root = await library_store.create_root(name="Videos", abs_path=library)
    async with temp_db.write() as connection:
        await connection.execute(
            "UPDATE library_roots SET name = ?, abs_path = ? WHERE id = ?",
            ("\\\\10.0.0.9\\Stash\\", "\\\\10.0.0.9\\Stash\\", root.id),
        )
        await keep_whole_places_named(connection)
        await keep_whole_places_named(connection)
    assert (await library_store.roots())[0].name == "Stash"
    folder = await library_store.root_folder(root.id)
    assert folder is not None and folder.name == "Stash"


def test_a_folder_inside_another_overlaps_it() -> None:
    assert overlaps(Path("/media/clips"), Path("/media")) is True


def test_a_folder_that_contains_another_overlaps_it() -> None:
    assert overlaps(Path("/media"), Path("/media/clips")) is True


def test_a_folder_overlaps_itself() -> None:
    assert overlaps(Path("/media"), Path("/media")) is True


def test_siblings_do_not_overlap() -> None:
    assert overlaps(Path("/media/clips"), Path("/media/photos")) is False


def test_a_name_that_shares_a_prefix_is_not_inside_anything() -> None:
    assert overlaps(Path("/media2"), Path("/media")) is False


def test_a_root_folder_has_an_empty_prefix_because_everything_is_under_it() -> None:
    assert subtree_prefix("") == ""
    assert subtree_prefix("clips") == "clips/"


def test_a_root_needs_a_name() -> None:
    with pytest.raises(LibraryError):
        check_name("   ")


def test_a_name_is_trimmed() -> None:
    assert check_name("  Videos  ") == "Videos"


def test_a_name_cannot_run_on_forever() -> None:
    with pytest.raises(LibraryError):
        check_name("x" * 500)


def test_a_name_cannot_carry_a_line_break() -> None:
    with pytest.raises(LibraryError):
        check_name("Videos\nand more")


async def test_a_new_root_gets_a_folder_row_standing_for_itself(
    library_store: LibraryStore, library: Path
) -> None:
    root = await library_store.create_root(name="Videos", abs_path=library)

    folder = await library_store.root_folder(root.id)
    assert folder is not None
    assert folder.parent_id is None
    assert folder.rel_path == ""
    assert folder.name == "Videos"
    assert folder.root_id == root.id


async def test_a_root_on_this_machine_is_local(library_store: LibraryStore, library: Path) -> None:
    root = await library_store.create_root(name="Videos", abs_path=library)
    assert root.kind is RootKind.LOCAL


async def test_a_relative_path_is_refused(library_store: LibraryStore) -> None:
    with pytest.raises(NotAFolder):
        await library_store.create_root(name="Videos", abs_path=Path("media/clips"))


async def test_a_folder_that_is_not_there_is_refused(
    library_store: LibraryStore, tmp_path: Path
) -> None:
    with pytest.raises(NotAFolder):
        await library_store.create_root(name="Videos", abs_path=tmp_path / "nowhere")


async def test_a_file_is_not_a_folder(library_store: LibraryStore, library: Path) -> None:
    clip = library / "clip.mp4"
    clip.write_bytes(b"data")

    with pytest.raises(NotAFolder):
        await library_store.create_root(name="Videos", abs_path=clip)


@pytest.mark.skipif(
    sys.platform == "win32",
    reason=(
        "Creating a symbolic link needs a privilege an ordinary Windows account does not hold "
        "(WinError 1314). The same resolution is proved there by the junction test below, which "
        "needs no privilege"
    ),
)
async def test_a_root_is_stored_as_the_directory_it_really_is(
    library_store: LibraryStore, tmp_path: Path, library: Path
) -> None:
    link = tmp_path / "shortcut"
    link.symlink_to(library)

    root = await library_store.create_root(name="Videos", abs_path=link)

    assert root.abs_path == str(library)


@pytest.mark.skipif(sys.platform != "win32", reason="a junction is a Windows reparse point")
async def test_a_root_behind_a_junction_is_stored_as_the_directory_it_really_is(
    library_store: LibraryStore, tmp_path: Path, library: Path
) -> None:
    link = tmp_path / "shortcut"
    made = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(library)],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert made.returncode == 0, made.stderr

    root = await library_store.create_root(name="Videos", abs_path=link)

    assert root.abs_path == str(library)
    with pytest.raises(RootOverlap):
        await library_store.create_root(name="Again", abs_path=library)


async def test_a_root_inside_an_existing_root_is_refused(
    library_store: LibraryStore, library: Path
) -> None:
    inner = library / "clips"
    inner.mkdir()
    await library_store.create_root(name="Videos", abs_path=library)

    with pytest.raises(RootOverlap):
        await library_store.create_root(name="Clips", abs_path=inner)


async def test_a_root_that_contains_an_existing_root_is_refused(
    library_store: LibraryStore, library: Path
) -> None:
    inner = library / "clips"
    inner.mkdir()
    await library_store.create_root(name="Clips", abs_path=inner)

    with pytest.raises(RootOverlap):
        await library_store.create_root(name="Videos", abs_path=library)


async def test_the_same_folder_twice_is_refused(library_store: LibraryStore, library: Path) -> None:
    await library_store.create_root(name="Videos", abs_path=library)

    with pytest.raises(RootOverlap) as refused:
        await library_store.create_root(name="Videos again", abs_path=library)
    assert str(refused.value) == ("That folder is already in your library as 'Videos'.")


async def test_a_library_folder_moved_onto_another_is_told_which_one_is_there(
    library_store: LibraryStore, tmp_path: Path, library: Path
) -> None:
    other = tmp_path / "photos"
    other.mkdir()
    await library_store.create_root(name="Videos", abs_path=library)
    photos = await library_store.create_root(name="Photos", abs_path=other)

    with pytest.raises(RootOverlap) as refused:
        await library_store.repoint_root(photos.id, library)
    assert (
        str(refused.value)
        == "That folder is already in your library as 'Videos'. Choose another folder."
    )

    with pytest.raises(RootOverlap) as both:
        await library_store.relocate_roots({photos.id: (library, RootKind.LOCAL)})
    assert "'Videos'" in str(both.value) and "'Photos'" in str(both.value)
    assert (
        "' would have the same location. Deselect one of them, or choose another location."
        in str(both.value)
    )
    assert [root.abs_path for root in await library_store.roots()] == [
        str(library.resolve()),
        str(other.resolve()),
    ]


@pytest.mark.parametrize("inside", [True, False], ids=["inside it", "around it"])
async def test_a_library_folder_is_not_moved_inside_or_around_another(
    library_store: LibraryStore, tmp_path: Path, library: Path, inside: bool
) -> None:
    clips = library / "clips"
    clips.mkdir()
    other = tmp_path / "photos"
    other.mkdir()
    there, wanted = (library, clips) if inside else (clips, library)
    await library_store.create_root(name="Videos", abs_path=there)
    photos = await library_store.create_root(name="Photos", abs_path=other)

    with pytest.raises(RootOverlap) as refused:
        await library_store.repoint_root(photos.id, wanted)

    assert "', which is already in your library. Choose a folder outside '" in str(refused.value)
    assert "', which is already in your library. Choose a folder outside '" in str(refused.value)
    still = await library_store.get_root(photos.id)
    assert still is not None and still.abs_path == str(other.resolve())


async def test_two_roots_beside_each_other_are_fine(
    library_store: LibraryStore, tmp_path: Path, library: Path
) -> None:
    other = tmp_path / "photos"
    other.mkdir()

    await library_store.create_root(name="Videos", abs_path=library)
    await library_store.create_root(name="Photos", abs_path=other)

    assert [root.name for root in await library_store.roots()] == ["Videos", "Photos"]


async def test_two_roots_added_at_the_same_time_cannot_both_win(
    library_store: LibraryStore, library: Path
) -> None:
    inner = library / "clips"
    inner.mkdir()

    results = await asyncio.gather(
        library_store.create_root(name="Videos", abs_path=library),
        library_store.create_root(name="Clips", abs_path=inner),
        return_exceptions=True,
    )

    refused = [result for result in results if isinstance(result, RootOverlap)]
    assert len(refused) == 1, f"exactly one of the two must be refused, got {results}"
    assert len(await library_store.roots()) == 1


async def test_sifts_own_directory_cannot_be_a_root(
    library_store: LibraryStore, settings: Settings
) -> None:
    settings.cache_dir.mkdir(parents=True)

    with pytest.raises(ReservedPath):
        await library_store.create_root(name="Cache", abs_path=settings.cache_dir)


async def test_a_root_that_would_contain_sifts_own_directory_is_refused(
    library_store: LibraryStore, tmp_path: Path, settings: Settings
) -> None:
    settings.cache_dir.mkdir(parents=True)

    with pytest.raises(ReservedPath):
        await library_store.create_root(name="Everything", abs_path=tmp_path)


async def test_a_root_inside_sifts_own_directory_is_refused(
    library_store: LibraryStore, settings: Settings
) -> None:
    inside = settings.cache_dir / "media"
    inside.mkdir(parents=True)

    with pytest.raises(ReservedPath):
        await library_store.create_root(name="Media", abs_path=inside)


async def test_every_directory_sift_writes_to_is_covered(
    library_store: LibraryStore, settings: Settings
) -> None:
    for owned in settings.managed_dirs:
        owned.mkdir(parents=True, exist_ok=True)
        with pytest.raises(ReservedPath):
            await library_store.create_root(name="Mine", abs_path=owned)


async def test_an_id_that_is_not_an_id_is_simply_not_a_root(library_store: LibraryStore) -> None:
    assert await library_store.get_root("../../etc") is None
    assert await library_store.delete_root("../../etc", actor=Actor.sift("folder")) is False


async def test_removing_a_root_forgets_the_rows_and_keeps_the_files(
    library_store: LibraryStore, temp_db: Database, library: Path
) -> None:
    root = await library_store.create_root(name="Videos", abs_path=library)
    clips = await library_store.upsert_folder(root.id, "clips")
    clip = library / "clips" / "a.mp4"
    clip.parent.mkdir()
    clip.write_bytes(b"bytes")
    await make_asset(temp_db, root.id, clips.id, "clips/a.mp4")

    assert await library_store.delete_root(root.id, actor=Actor.sift("folder")) is True

    folders = await temp_db.fetch_all("SELECT COUNT(*) AS c FROM folders")
    locations = await temp_db.fetch_all("SELECT COUNT(*) AS c FROM asset_locations")
    assets = await temp_db.fetch_all("SELECT COUNT(*) AS c FROM assets")
    assert folders[0]["c"] == 0
    assert locations[0]["c"] == 0
    assert assets[0]["c"] == 1
    assert clip.read_bytes() == b"bytes"
    (row,) = await temp_db.fetch_all("SELECT stranded_at FROM assets")
    assert row["stranded_at"] is not None


async def test_removing_an_EMPTY_root_strands_nothing_and_writes_nothing(
    library_store: LibraryStore, temp_db: Database, library: Path
) -> None:
    root = await library_store.create_root(name="Empty", abs_path=library)
    before = await temp_db.fetch_all(
        "SELECT COUNT(*) AS c FROM assets WHERE stranded_at IS NOT NULL"
    )

    assert await library_store.delete_root(root.id, actor=Actor.sift("folder")) is True

    after = await temp_db.fetch_all(
        "SELECT COUNT(*) AS c FROM assets WHERE stranded_at IS NOT NULL"
    )
    assert (before[0]["c"], after[0]["c"]) == (0, 0)
    assert await library_store.roots() == []


async def test_removing_a_root_that_is_not_there_is_not_an_error(
    library_store: LibraryStore,
) -> None:
    assert await library_store.delete_root(new_id(), actor=Actor.sift("folder")) is False


async def test_the_folders_of_a_root_can_be_listed_before_it_goes(
    library_store: LibraryStore, library: Path
) -> None:
    root = await library_store.create_root(name="Videos", abs_path=library)
    await library_store.upsert_folder(root.id, "clips/holiday")

    ids = await library_store.folder_ids_in_root(root.id)

    root_folder = await library_store.root_folder(root.id)
    assert root_folder is not None
    assert root_folder.id in ids, "the root's own folder row is grantable and must be listed"
    assert len(ids) == 3


async def test_a_folder_deep_in_a_tree_creates_every_folder_above_it(
    library_store: LibraryStore, library: Path
) -> None:
    root = await library_store.create_root(name="Videos", abs_path=library)

    leaf = await library_store.upsert_folder(root.id, "clips/holiday/2024")

    assert leaf.rel_path == "clips/holiday/2024"
    assert leaf.name == "2024"

    top = await library_store.root_folder(root.id)
    assert top is not None
    under = await library_store.folders_under(top)
    assert [folder.rel_path for folder in under] == [
        "clips",
        "clips/holiday",
        "clips/holiday/2024",
    ]


async def test_every_folder_in_a_library_comes_back_in_one_answer(
    library_store: LibraryStore, library: Path
) -> None:
    root = await library_store.create_root(name="Videos", abs_path=library)
    await library_store.upsert_folder(root.id, "clips/holiday")
    await library_store.upsert_folder(root.id, "photos")

    everything = await library_store.folders_in_root(root.id)

    assert sorted(folder.rel_path for folder in everything) == [
        "",
        "clips",
        "clips/holiday",
        "photos",
    ]


async def test_what_a_folder_looked_like_when_it_was_walked_is_remembered(
    library_store: LibraryStore, library: Path
) -> None:
    root = await library_store.create_root(name="Videos", abs_path=library)
    folder = await library_store.upsert_folder(root.id, "clips")

    await library_store.record_folder_mtime(folder.id, 1_700_000_000.5)
    written = await library_store.get_folder(folder.id)
    assert written is not None
    assert written.seen_mtime == 1_700_000_000.5

    await library_store.record_folder_mtime(folder.id, None)
    cleared = await library_store.get_folder(folder.id)
    assert cleared is not None
    assert cleared.seen_mtime is None, "a folder that could not be looked at still says so"


async def test_an_id_that_is_not_an_id_is_not_given_a_walk_time(
    library_store: LibraryStore,
) -> None:
    await library_store.record_folder_mtime("../../etc", 1.0)


async def test_upserting_the_same_folder_twice_is_the_same_folder(
    library_store: LibraryStore, library: Path
) -> None:
    root = await library_store.create_root(name="Videos", abs_path=library)

    first = await library_store.upsert_folder(root.id, "clips")
    second = await library_store.upsert_folder(root.id, "clips")

    assert first.id == second.id


async def test_scanning_a_folder_again_does_not_unhide_it(
    library_store: LibraryStore, temp_db: Database, library: Path
) -> None:
    someone = await create_user(temp_db, Role.ADMIN)
    root = await library_store.create_root(name="Videos", abs_path=library)
    folder = await library_store.upsert_folder(root.id, "private")
    await library_store.set_root_hidden(someone.id, root.id, hidden=True)
    await hide(temp_db, "folder", folder.id, someone.id)

    await library_store.upsert_folder(root.id, "private")

    still = await temp_db.fetch_one(
        "SELECT hidden FROM folder_user_state WHERE folder_id = ? AND user_id = ?",
        (folder.id, someone.id),
    )
    assert still is not None
    assert still["hidden"] == 1
    assert await library_store.hidden_roots(someone.id) == {root.id}


async def test_a_folder_is_not_under_itself(library_store: LibraryStore, library: Path) -> None:
    root = await library_store.create_root(name="Videos", abs_path=library)
    clips = await library_store.upsert_folder(root.id, "clips")
    await library_store.upsert_folder(root.id, "clips/holiday")

    under = await library_store.folders_under(clips)

    assert [folder.rel_path for folder in under] == ["clips/holiday"]


def rename_directory(source: Path, destination: Path) -> None:
    os.rename(source, destination)


def refuse_to_rename(source: Path, destination: Path) -> None:
    raise LibraryError("Sift could not move that folder.")


async def test_the_enumerator_yields_every_present_file_a_batch_at_a_time(
    library_store: LibraryStore, temp_db: Database, library: Path
) -> None:
    root = await library_store.create_root(name="Videos", abs_path=library)
    folder = await library_store.upsert_folder(root.id, "clips")
    for index in range(5):
        await make_asset(temp_db, root.id, folder.id, f"clips/{index}.mp4")

    seen = [
        location.rel_path
        async for location in library_store.iter_locations_in_root(root.id, batch=2)
    ]

    assert sorted(seen) == [f"clips/{index}.mp4" for index in range(5)]


async def test_the_enumerator_skips_what_is_already_known_to_be_missing(
    library_store: LibraryStore, temp_db: Database, library: Path
) -> None:
    root = await library_store.create_root(name="Videos", abs_path=library)
    folder = await library_store.upsert_folder(root.id, "clips")
    await make_asset(temp_db, root.id, folder.id, "clips/here.mp4")
    await make_asset(temp_db, root.id, folder.id, "clips/gone.mp4")
    await temp_db.execute(
        "UPDATE asset_locations SET status = 'missing' WHERE rel_path = ?", ("clips/gone.mp4",)
    )

    seen = [location.rel_path async for location in library_store.iter_locations_in_root(root.id)]

    assert seen == ["clips/here.mp4"]


async def test_the_enumerator_stays_inside_its_root(
    library_store: LibraryStore, temp_db: Database, tmp_path: Path, library: Path
) -> None:
    elsewhere = tmp_path / "photos"
    elsewhere.mkdir()
    one = await library_store.create_root(name="Videos", abs_path=library)
    two = await library_store.create_root(name="Photos", abs_path=elsewhere)
    await make_asset(temp_db, one.id, None, "a.mp4")
    await make_asset(temp_db, two.id, None, "b.mp4")

    seen = [location.rel_path async for location in library_store.iter_locations_in_root(one.id)]

    assert seen == ["a.mp4"]


async def _scattered(
    store: LibraryStore, database: Database, library: Path, folders: dict[str, int]
) -> str:
    root = await store.create_root(name="Videos", abs_path=library)
    rows = {path: (await store.upsert_folder(root.id, path)).id for path in folders}
    names = [(path, f"{path}/{n:03}.mp4") for path, count in folders.items() for n in range(count)]
    for path, rel_path in sorted(names, key=lambda one: one[1][::-1]):
        await make_asset(database, root.id, rows[path], rel_path)
    return root.id


async def test_the_enumerator_reads_one_folder_whatever_sorts_beside_it(
    library_store: LibraryStore, temp_db: Database, library: Path
) -> None:
    beside = {"clips": 5, "clips/more": 2, "clips-2": 2, "clips0": 2, "Clips": 2, "clip": 2}
    root_id = await _scattered(library_store, temp_db, library, beside)

    seen = [
        one.rel_path
        async for one in library_store.iter_locations_in_root(root_id, under="clips", batch=2)
    ]

    assert seen == [f"clips/{n:03}.mp4" for n in range(5)] + [
        f"clips/more/{n:03}.mp4" for n in range(2)
    ]


async def test_a_sweep_reads_each_row_once_however_many_pages_it_takes(
    library_store: LibraryStore, temp_db: Database, library: Path
) -> None:
    root_id = await _scattered(library_store, temp_db, library, {"clips": 6, "photos": 240})

    async def steps(under: str, batch: int) -> int:
        counted = Counted(Path(temp_db.path))
        try:
            store = LibraryStore(cast(Database, counted), Settings())
            async for _ in store.iter_locations_in_root(root_id, under=under, batch=batch):
                pass
            return counted.steps
        finally:
            counted.connection.close()

    whole = await steps("", 500)
    assert await steps("", 10) < 2 * whole
    assert await steps("clips", 500) < whole / 10


async def test_the_kind_check_constraint_matches_the_enum(
    library_store: LibraryStore, temp_db: Database
) -> None:
    row = await temp_db.fetch_one("SELECT sql FROM sqlite_master WHERE name = 'library_roots'")
    assert row is not None
    ddl = str(row["sql"])

    for kind in RootKind:
        assert f"'{kind.value}'" in ddl, f"the database refuses kind {kind.value!r}"


@pytest.mark.skipif(
    # quirk: Python on Windows has no os.geteuid, and a decorator runs as the module is imported
    sys.platform == "win32" or os.geteuid() == 0,
    reason="root can read a directory whose mode says it cannot, and the permission bits this relies on are accepted and then ignored by Windows, so the folder stays readable and the refusal being tested never happens on Windows",
)
async def test_a_folder_sift_cannot_read_is_refused_with_something_to_do_about_it(
    library_store: LibraryStore, library: Path
) -> None:
    os.chmod(library, 0o000)
    try:
        with pytest.raises(NotAFolder) as refusal:
            await library_store.create_root(name="Videos", abs_path=library)
    finally:
        os.chmod(library, 0o755)  # noqa: S103

    assert "mounted" in str(refusal.value)


async def test_a_folder_can_be_read_without_a_viewer(
    library_store: LibraryStore, library: Path
) -> None:
    root = await library_store.create_root(name="Videos", abs_path=library)
    top = await library_store.root_folder(root.id)
    assert top is not None

    found = await library_store.get_folder(top.id)

    assert found is not None
    assert (found.id, found.root_id) == (top.id, root.id)
    assert await library_store.get_folder(new_id()) is None


async def test_a_malformed_folder_id_gets_no_folder(library_store: LibraryStore) -> None:
    assert await library_store.get_folder("not an id") is None


async def test_requiring_the_folder_of_a_root_without_one_is_an_error(
    library_store: LibraryStore,
) -> None:
    async with library_store._db.write() as connection:
        with pytest.raises(LibraryError):
            await library_store._require_root_folder(connection, new_id())


def test_a_managed_directory_that_cannot_be_resolved_is_stepped_over(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    unreachable = tmp_path / "unreachable"
    real_resolve = os.path.realpath

    def resolve(path: str, *, strict: bool = False) -> str:
        if Path(path) == unreachable:
            raise OSError(40, "cannot resolve")
        return real_resolve(path, strict=strict)

    monkeypatch.setattr(os.path, "realpath", resolve)
    monkeypatch.setattr(type(settings), "managed_dirs", property(lambda self: (unreachable,)))

    candidate = tmp_path / "media"
    candidate.mkdir()
    check_not_reserved(candidate, settings)


async def test_a_path_no_system_can_read_is_refused_in_a_sentence(
    library_store: LibraryStore, tmp_path: Path
) -> None:
    with pytest.raises(NotAFolder):
        await library_store.create_root(name="Videos", abs_path=tmp_path / "a\x00b")


async def test_a_silent_folder_is_refused_and_a_silent_own_folder_holds_nothing_against_it(
    library_store: LibraryStore,
    library: Path,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings.cache_dir.mkdir(parents=True, exist_ok=True)
    disks = SilentDisk(monkeypatch, media=library, cache=settings.cache_dir)
    disks.hangs(os.path, "realpath", about=settings.cache_dir)
    try:
        with pytest.raises(library_module.FolderNotAnswering) as refused:
            await library_store.create_root(name="Videos", abs_path=library)
        assert str(refused.value) == library_module.OWN_FOLDER_SILENT
        assert lanes.stuck() == {"cache": 1}
        await disks.answers()

        disks._released.clear()
        disks.hangs(os.path, "isdir", about=library)
        began = time.monotonic()
        with pytest.raises(library_module.FolderNotAnswering) as refused:
            await library_store.ensure_grant(library)
        assert time.monotonic() - began < 4, "waited for the folder instead of giving up"
        assert (str(refused.value), lanes.stuck()) == (NOT_ANSWERING, {"media": 1})
    finally:
        await disks.answers()
    assert await library_store.roots() == []


async def test_a_folder_sift_cannot_write_to_is_still_fine_as_a_root(
    library_store: LibraryStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(library_module, "is_writable", lambda _path, **_options: False)
    locked = tmp_path / "locked"
    locked.mkdir()

    root = await library_store.create_root(name="Locked", abs_path=locked)

    assert (await library_store.get_root(root.id)) == root


async def test_a_read_only_folder_is_still_perfectly_good_to_read(
    library_store: LibraryStore, library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sift.kernel.content.library.mount_is_readonly", lambda path: True)

    root = await library_store.create_root(name="Videos", abs_path=library)

    assert root.name == "Videos"


async def test_the_name_a_file_is_known_by_comes_back_for_every_id_that_still_exists(
    library_store: LibraryStore, temp_db: Database, library: Path
) -> None:
    root = await library_store.create_root(name="Videos", abs_path=library)
    first = await make_asset(temp_db, root.id, None, "holiday.mp4")
    second = await make_asset(temp_db, root.id, None, "nested/clip.mkv")

    found = await names_for_assets(temp_db, [first, second, new_id()])

    assert found == {first: "holiday.mp4", second: "clip.mkv"}


async def test_a_file_whose_only_copy_has_gone_still_has_a_name(
    library_store: LibraryStore, temp_db: Database, library: Path
) -> None:
    root = await library_store.create_root(name="Videos", abs_path=library)
    asset_id = await make_asset(temp_db, root.id, None, "gone.mp4")
    await temp_db.execute(
        "UPDATE assets SET original_filename = ? WHERE id = ?", ("gone.mp4", asset_id)
    )
    await temp_db.execute(
        "UPDATE asset_locations SET status = 'missing' WHERE asset_id = ?", (asset_id,)
    )

    assert await names_for_assets(temp_db, [asset_id]) == {asset_id: "gone.mp4"}


async def test_a_file_with_no_name_anywhere_is_simply_absent(
    library_store: LibraryStore, temp_db: Database, library: Path
) -> None:
    root = await library_store.create_root(name="Videos", abs_path=library)
    asset_id = await make_asset(temp_db, root.id, None, "orphan.mp4")
    await temp_db.execute("DELETE FROM asset_locations WHERE asset_id = ?", (asset_id,))

    assert await names_for_assets(temp_db, [asset_id]) == {}


async def test_what_each_library_folder_is_called(
    library_store: LibraryStore, temp_db: Database, tmp_path: Path
) -> None:
    first = tmp_path / "videos"
    second = tmp_path / "photos"
    first.mkdir()
    second.mkdir()
    videos = await library_store.create_root(name="Videos", abs_path=first)
    photos = await library_store.create_root(name="Photos", abs_path=second)

    found = await names_for_roots(temp_db, [videos.id, photos.id, new_id()])

    assert found == {videos.id: "Videos", photos.id: "Photos"}


async def test_asking_about_nothing_asks_the_database_nothing(temp_db: Database) -> None:
    assert await names_for_assets(temp_db, []) == {}
    assert await names_for_roots(temp_db, []) == {}


def test_a_folder_sift_may_not_read_is_refused_with_what_to_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "someone-elses"
    folder.mkdir()
    monkeypatch.setattr(os, "access", lambda _path, _mode: False)

    with pytest.raises(NotAFolder, match="Sift doesn't have permission to open '"):
        library_module.resolve_directory(folder)


def test_a_folder_the_system_will_not_open_is_refused_though_its_bits_allow_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "kept"
    folder.mkdir()

    def kept(path: str | Path) -> None:
        raise PermissionError(13, "Access is denied", str(path))

    monkeypatch.setattr(os, "access", lambda _path, _mode: True)
    monkeypatch.setattr(os, "scandir", kept)

    with pytest.raises(NotAFolder, match="Sift doesn't have permission to open '"):
        library_module.resolve_directory(folder)


def test_a_folder_that_goes_away_while_it_is_asked_about_is_said_to_be_gone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "unplugged"
    folder.mkdir()

    def gone(path: Path) -> None:
        raise FileNotFoundError(2, "No such file or directory", str(path))

    monkeypatch.setattr(os, "scandir", gone)

    with pytest.raises(NotAFolder, match="can't find the folder"):
        library_module.resolve_directory(folder)


def test_a_folder_sift_cannot_write_in_is_refused_a_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "read-only"
    folder.mkdir()
    monkeypatch.setattr(library_module, "is_writable", lambda _path, **_options: False)

    with pytest.raises(
        NotWritable, match="Sift doesn't have permission to change files in this folder, so"
    ):
        library_module.check_folder_writable(folder)


def test_a_folder_on_a_read_only_DISK_is_refused_before_the_permission_is_even_asked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "on-a-read-only-disk"
    folder.mkdir()
    monkeypatch.setattr(library_module, "mount_is_readonly", lambda _path: True)
    monkeypatch.setattr(library_module, "is_writable", lambda _path, **_options: True)

    with pytest.raises(
        NotWritable,
        match=(
            r"This folder is read-only. To change files in it, change its permissions "
            r"in Windows or on your NAS."
        ),
    ):
        library_module.check_folder_writable(folder)


def test_a_folder_that_is_gone_is_refused_as_gone_and_not_as_read_only(tmp_path: Path) -> None:
    with pytest.raises(
        library_module.FolderMissing,
        match=r"Sift can't find this folder. If you moved it, scan its new location.",
    ):
        library_module.check_folder_writable(tmp_path / "never-made")
    with pytest.raises(NotWritable):
        library_module.check_folder_writable(tmp_path / "never-made")


def test_a_folder_on_a_drive_that_does_not_answer_is_refused_as_not_answering(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(library_module, "mount_is_readonly", lambda _path: True)
    monkeypatch.setattr(library_module, "writability", lambda _path: "silent")
    with pytest.raises(
        library_module.FolderSilent,
        match=(
            r"Sift can't connect to this folder's drive. Check that it's connected, "
            r"then try again."
        ),
    ):
        library_module.check_folder_writable(tmp_path)


async def test_repointing_something_that_is_not_an_id_is_refused(
    library_store: LibraryStore, library: Path
) -> None:
    assert await library_store.repoint_root("not an id", library) is None


async def test_repointing_a_library_that_is_not_there_is_refused(
    library_store: LibraryStore, library: Path
) -> None:
    assert await library_store.repoint_root(new_id(), library) is None


async def test_the_files_of_something_that_is_not_a_folder_id_are_none_rather_than_an_error(
    library_store: LibraryStore,
) -> None:
    assert await library_store.locations_in_folder("not an id") == []


async def test_the_row_standing_for_the_library_itself_does_not_move(
    library_store: LibraryStore, library: Path
) -> None:
    root = await library_store.create_root(name="Videos", abs_path=library)
    itself = await library_store.root_folder(root.id)
    assert itself is not None

    assert await library_store.move_folder(itself, "somewhere", actor=Actor.sift("folder")) is None


async def test_a_folder_cannot_move_onto_one_that_is_already_there(
    library_store: LibraryStore, library: Path
) -> None:
    root = await library_store.create_root(name="Videos", abs_path=library)
    moving = await library_store.upsert_folder(root.id, "clips")
    await library_store.upsert_folder(root.id, "keep")

    assert await library_store.move_folder(moving, "keep", actor=Actor.sift("folder")) is None


async def test_a_folder_cannot_move_under_one_that_does_not_exist(
    library_store: LibraryStore, library: Path
) -> None:
    root = await library_store.create_root(name="Videos", abs_path=library)
    moving = await library_store.upsert_folder(root.id, "clips")

    assert (
        await library_store.move_folder(moving, "nowhere/clips", actor=Actor.sift("folder")) is None
    )


async def test_removing_something_that_is_not_a_folder_id_is_refused(
    library_store: LibraryStore,
) -> None:
    assert await library_store.remove_folder("not an id") is False


async def test_removing_a_folder_that_is_not_there_is_refused(
    library_store: LibraryStore,
) -> None:
    assert await library_store.remove_folder(new_id()) is False


async def test_a_folder_that_is_there_is_removed(
    library_store: LibraryStore, library: Path
) -> None:
    root = await library_store.create_root(name="Videos", abs_path=library)
    folder = await library_store.upsert_folder(root.id, "clips")

    assert await library_store.remove_folder(folder.id) is True
    assert await library_store.get_folder(folder.id) is None


async def test_a_library_sift_may_only_read_is_repointed_without_asking_to_write(
    library_store: LibraryStore, tmp_path: Path, library: Path
) -> None:
    root = await library_store.create_root(name="Videos", abs_path=library)
    moved = tmp_path / "moved"
    moved.mkdir()

    repointed = await library_store.repoint_root(root.id, moved)

    assert repointed is not None
    assert repointed.abs_path == str(moved)


async def test_another_library_somewhere_else_does_not_block_a_repoint(
    library_store: LibraryStore, tmp_path: Path, library: Path
) -> None:
    root = await library_store.create_root(name="Videos", abs_path=library)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    await library_store.create_root(name="Photos", abs_path=elsewhere)
    moved = tmp_path / "moved"
    moved.mkdir()

    repointed = await library_store.repoint_root(root.id, moved)

    assert repointed is not None
    assert repointed.abs_path == str(moved)


async def test_a_library_folder_dropped_says_how_many_files_it_stranded(
    library_store: LibraryStore, temp_db: Database, library: Path, actors: Actors
) -> None:
    root = await library_store.create_root(name="Videos", abs_path=library)
    clips = await library_store.upsert_folder(root.id, "clips")
    await make_asset(temp_db, root.id, clips.id, "clips/a.mp4")

    assert await library_store.delete_root(root.id, actor=Actor.user(actors.admin.id))

    (event,) = await events_recent(temp_db, actors.admin)
    assert (event.verb, event.actor_kind) == ("removed", "user")
    assert '"stranded": 1' in event.payload


async def test_a_folder_moved_says_where_it_was(
    library_store: LibraryStore, temp_db: Database, library: Path, actors: Actors
) -> None:
    root = await library_store.create_root(name="Videos", abs_path=library)
    await library_store.upsert_folder(root.id, "clips")
    folder = await library_store.upsert_folder(root.id, "clips/summer")

    moved = await library_store.move_folder(folder, "clips/winter", actor=Actor.sift("folder"))

    assert moved is not None and moved.rel_path == "clips/winter"
    (event,) = await events_of_entity(temp_db, actors.admin, "folder", folder.id)
    assert (event.verb, event.actor_kind, event.actor_id) == ("moved", "sift", "folder")
    assert '"before": "clips/summer"' in event.payload


async def test_a_folder_a_person_renames_is_recorded_as_renamed_and_one_moved_as_moved(
    library_store: LibraryStore, temp_db: Database, library: Path, actors: Actors
) -> None:
    root = await library_store.create_root(name="Videos", abs_path=library)
    await library_store.upsert_folder(root.id, "clips")
    folder = await library_store.upsert_folder(root.id, "clips/summer")
    by = Actor.user(actors.admin.id)

    renamed = await library_store.move_folder(folder, "clips/winter", actor=by)
    assert renamed is not None
    assert await library_store.move_folder(renamed, "spring", actor=by) is not None

    events = await events_of_entity(temp_db, actors.admin, "folder", folder.id)
    assert {one.verb for one in events} == {"moved", "renamed"}
