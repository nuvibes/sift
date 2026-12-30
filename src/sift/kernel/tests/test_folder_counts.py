# SPDX-License-Identifier: AGPL-3.0-or-later
"""A folder's kept count is its wall's total: each file once, with a copy anywhere under the
folder whatever that copy's status, per viewer. The tile, a move, the folder search and choosing
the folder read the same number, after every kind of write."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import Any, cast

import pytest

from sift.kernel.access import (
    AllOf,
    AssetFilter,
    Effect,
    ObjectType,
    Repository,
    Viewer,
    Where,
    visibility,
)
from sift.kernel.access.repository.asset_facets import folders_named
from sift.kernel.access.repository.read_folders import FolderReads
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors, World, hide, plain_files
from sift.testing.steps import Counted

pytestmark = pytest.mark.integration


async def _wall(access: Repository, viewer: Viewer, folders: Sequence[str]) -> int:
    """The total choosing these folders (`in:`) shows, nothing else asked."""
    asked = AssetFilter(where=AllOf((Where("folder", (0,)),)), folder_scope=(tuple(folders),))
    return (await access.visible_assets(viewer, limit=1, asset_filter=asked)).total


async def _agrees(temp_db: Database, access: Repository, viewer: Viewer, world: World) -> None:
    """Every folder's kept count is its wall's total, the search reads the same, and the whole
    check finds nothing out of step."""
    folders = [world.top, world.mid, world.leaf, world.other]
    walls = {one: await _wall(access, viewer, [one]) for one in folders}
    kept = await access.folder_summaries(viewer, folders)
    assert {one: kept.get(one, 0) for one in folders} == walls
    names = {one: [one] for one in folders}
    searched = await access.folder_names_counted(viewer, names, limit=10)
    assert {one.value: one.count for one in searched} == {
        one: files for one, files in walls.items() if files
    }
    async with temp_db.write() as connection:
        assert await visibility.differences(connection) == []


async def _copy(temp_db: Database, asset: str, root: str, folder: str, path: str) -> str:
    copy = new_id()
    await temp_db.execute(
        "INSERT INTO asset_locations"
        " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
        " VALUES (?, ?, ?, ?, ?, ?, 0, 0)",
        (copy, asset, root, folder, path, path.rsplit("/", 1)[-1]),
    )
    return copy


async def test_a_twice_stored_file_counts_once_on_the_tile_and_the_wall(
    temp_db: Database, world: World, actors: Actors, access: Repository
) -> None:
    await _copy(temp_db, world.solo, world.root, world.mid, "top/mid/solo again.mp4")
    top = await access.get_folder(actors.admin, world.top)
    assert top is not None
    assert await access.folder_file_count(actors.admin, top) == 2
    contents = await access.folder_contents(actors.admin, top)
    assert contents is not None and contents.files == 2
    assert await _wall(access, actors.admin, [world.top]) == 2
    await _agrees(temp_db, access, actors.admin, world)


async def test_a_copy_going_or_going_missing_moves_the_count_as_the_wall(
    temp_db: Database, world: World, actors: Actors, access: Repository
) -> None:
    again = await _copy(temp_db, world.solo, world.root, world.mid, "top/mid/solo again.mp4")
    await temp_db.execute("UPDATE asset_locations SET status = 'missing' WHERE id = ?", (again,))
    await _agrees(temp_db, access, actors.admin, world)
    await temp_db.execute(
        "UPDATE asset_locations SET status = 'missing' WHERE asset_id = ?", (world.solo,)
    )
    assert (await access.folder_summaries(actors.admin, [world.mid]))[world.mid] == 2
    await _agrees(temp_db, access, actors.admin, world)
    await temp_db.execute("DELETE FROM asset_locations WHERE id = ?", (again,))
    assert (await access.folder_summaries(actors.admin, [world.mid]))[world.mid] == 2
    await _agrees(temp_db, access, actors.admin, world)
    await temp_db.execute(
        "DELETE FROM asset_locations WHERE asset_id = ? AND folder_id = ?",
        (world.solo, world.leaf),
    )
    assert (await access.folder_summaries(actors.admin, [world.mid]))[world.mid] == 1
    await _agrees(temp_db, access, actors.admin, world)


async def test_a_subtree_moved_or_a_folder_gone_keeps_the_count_true(
    temp_db: Database, world: World, actors: Actors, access: Repository
) -> None:
    await _copy(temp_db, world.solo, world.root, world.mid, "top/mid/solo again.mp4")
    await temp_db.execute("UPDATE folders SET parent_id = NULL WHERE id = ?", (world.leaf,))
    assert (await access.folder_summaries(actors.admin, [world.mid]))[world.mid] == 1
    await _agrees(temp_db, access, actors.admin, world)
    await temp_db.execute("UPDATE folders SET parent_id = ? WHERE id = ?", (world.mid, world.leaf))
    await _agrees(temp_db, access, actors.admin, world)
    await temp_db.execute("DELETE FROM folders WHERE id = ?", (world.leaf,))
    await _agrees(temp_db, access, actors.admin, world)


async def test_a_guests_share_and_a_hidden_folder_keep_the_count_true(
    temp_db: Database, world: World, actors: Actors, access: Repository
) -> None:
    await _copy(temp_db, world.twin, world.root, world.mid, "top/mid/twin again.mp4")
    await access.grant(ObjectType.FOLDER, world.leaf, actors.guest.id, Effect.SHARE)
    await _agrees(temp_db, access, actors.guest, world)
    await hide(temp_db, "folder", world.leaf, actors.admin.id)
    await _agrees(temp_db, access, actors.admin, world)
    await _agrees(temp_db, access, replace(actors.admin, show_hidden=True), world)


async def test_a_guests_count_of_a_folder_is_their_own_walls_total(
    temp_db: Database, world: World, actors: Actors, access: Repository
) -> None:
    """A subfolder restricted from them, a file a second share gives them too, and that file
    hidden: the count is what choosing the folder shows them, Hidden locked and open."""
    guest = actors.guest
    await plain_files(temp_db, world.top, 3)
    await _copy(temp_db, world.loose, world.root, world.mid, "top/mid/loose.mp4")

    async def told(viewer: Viewer, folder_id: str) -> int:
        folder = await access.get_folder(viewer, folder_id)
        assert folder is not None
        count = await access.folder_file_count(viewer, folder)
        assert count == await _wall(access, viewer, [folder_id])
        return count

    await access.grant(ObjectType.FOLDER, world.top, guest.id, Effect.SHARE)
    assert await told(guest, world.top) == 6
    await access.grant(ObjectType.FOLDER, world.leaf, guest.id, Effect.RESTRICT)
    assert await told(guest, world.top) == 4
    assert await access.get_folder(guest, world.leaf) is None

    await access.grant(ObjectType.ITEM, world.loose, guest.id, Effect.SHARE)
    assert await told(guest, world.top) == 4

    await hide(temp_db, "asset", world.loose, guest.id)
    assert await told(guest, world.top) == 3
    assert await told(guest, world.mid) == 0
    assert await told(replace(guest, show_hidden=True), world.top) == 4
    assert await told(actors.admin, world.top) == 6
    await _agrees(temp_db, access, guest, world)


async def test_a_name_of_several_folders_counts_what_choosing_them_counts(
    temp_db: Database, world: World, actors: Actors, access: Repository
) -> None:
    """Two folders of one name, a file under both, and a folder inside another of its name: the
    search counts each file once, as choosing the name does."""
    second, inner = new_id(), new_id()
    await temp_db.execute(
        "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)",
        (second, world.root_two, world.other, "other/leaf", "leaf"),
    )
    await temp_db.execute(
        "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)",
        (inner, world.root, world.top, "top/top", "top"),
    )
    await _copy(temp_db, world.twin, world.root_two, second, "other/leaf/twin.mp4")
    await _copy(temp_db, world.solo, world.root, inner, "top/top/solo.mp4")
    names = {"leaf": [second, world.leaf], "top": [world.top, inner], "mid": [world.mid]}
    searched = await access.folder_names_counted(actors.admin, names, limit=10)
    assert [(one.value, one.count) for one in searched] == [
        ("leaf", await _wall(access, actors.admin, [world.leaf, second])),
        ("top", await _wall(access, actors.admin, [world.top, inner])),
        ("mid", await _wall(access, actors.admin, [world.mid])),
    ]
    assert [one.count for one in searched] == [2, 2, 2]
    assert await access.folder_names_counted(actors.admin, names, limit=1) == searched[:1]
    assert await access.folder_names_counted(actors.admin, {}) == []


@pytest.mark.parametrize("whole", [True, False], ids=["kept by name", "kept by folder"])
async def test_a_name_spelled_two_ways_one_inside_the_other_counts_the_outer_folder(
    temp_db: Database, world: World, actors: Actors, access: Repository, whole: bool
) -> None:
    """The files lie under the outer folder alone, and choosing the name shows them all."""
    inner = new_id()
    await temp_db.execute(
        "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)",
        (inner, world.root, world.top, "top/Top", "Top"),
    )
    if not whole:
        await temp_db.execute("UPDATE visibility_by_column SET done = 0")
    names = folders_named(await access.visible_folders(actors.admin), "top", actors.admin)
    assert [sorted(folders) for folders in names.values()] == [sorted([world.top, inner])]
    searched = await access.folder_names_counted(actors.admin, names, limit=10)
    assert [one.count for one in searched] == [
        await _wall(access, actors.admin, [world.top, inner])
    ]
    assert searched[0].count == 2


async def test_the_version_29_step_counts_every_folder_again(
    temp_db: Database, world: World, actors: Actors, access: Repository
) -> None:
    """The step makes the counts from the rows, whatever they held, and can run again."""
    await _copy(temp_db, world.solo, world.root, world.mid, "top/mid/solo again.mp4")
    await temp_db.execute(
        "UPDATE viewer_entity_counts SET permitted = permitted + 5 WHERE kind = 'folder'"
    )
    async with temp_db.write() as connection:
        assert await visibility.differences(connection) != []
        await visibility.count_files_under_folders(connection)
        await visibility.count_files_under_folders(connection)
    await _agrees(temp_db, access, actors.admin, world)


async def test_the_search_under_a_filter_counts_what_the_filter_keeps(
    temp_db: Database, world: World, actors: Actors, access: Repository
) -> None:
    """The Hidden screen and a folder already chosen narrow the files: the walk counts them."""
    await hide(temp_db, "asset", world.solo, actors.admin.id)
    unlocked = replace(actors.admin, show_hidden=True)
    names = {"top": [world.top]}
    hidden = await access.folder_names_counted(unlocked, names, hidden_only=True)
    assert [(one.value, one.count) for one in hidden] == [("top", 1)]
    within = AssetFilter(where=AllOf((Where("folder", (0,)),)), folder_scope=((world.other,),))
    other = await access.folder_names_counted(unlocked, {"top": [world.top]}, asset_filter=within)
    assert [(one.value, one.count) for one in other] == [("top", 1)]


async def test_a_delete_warns_of_the_copies_on_disk_while_the_tile_counts_files(
    temp_db: Database, world: World, actors: Actors, access: Repository
) -> None:
    """A file twice under the folder and a missing one: the tile says the files, each once and
    the missing one too, as the wall does; a delete removes the two copies present, counted only
    where the delete asks."""
    await _copy(temp_db, world.solo, world.root, world.mid, "top/mid/solo again.mp4")
    await temp_db.execute(
        "UPDATE asset_locations SET status = 'missing' WHERE asset_id = ? AND folder_id = ?",
        (world.twin, world.leaf),
    )
    top = await access.get_folder(actors.admin, world.top)
    assert top is not None
    contents = await access.folder_contents(actors.admin, top)
    assert contents is not None
    assert (contents.files, contents.copies_on_disk) == (2, None)
    contents = await access.folder_contents(actors.admin, top, copies=True)
    assert contents is not None
    assert (contents.files, contents.copies_on_disk) == (2, 2)
    await temp_db.execute(
        "UPDATE asset_locations SET status = 'missing' WHERE asset_id = ? AND folder_id = ?",
        (world.solo, world.mid),
    )
    contents = await access.folder_contents(actors.admin, top, copies=True)
    assert contents is not None
    assert (contents.files, contents.copies_on_disk) == (2, 1)
    assert await _wall(access, actors.admin, [world.top]) == 2


async def test_what_a_folder_holds_costs_the_same_however_many_files_are_in_it(
    temp_db: Database, world: World, actors: Actors, access: Repository
) -> None:
    top = await access.get_folder(actors.admin, world.top)
    assert top is not None

    await access.grant(ObjectType.FOLDER, world.top, actors.guest.id, Effect.SHARE)

    async def steps() -> tuple[int, int, int, int]:
        counted = Counted(temp_db.path)
        try:
            reads = FolderReads(cast(Any, counted), cast(Any, None))
            contents = await reads.folder_contents(actors.admin, top)
            assert contents is not None
            an_admins = counted.steps
            told = await reads.folder_file_count(actors.guest, top)
            return contents.files, an_admins, told, counted.steps - an_admins
        finally:
            counted.connection.close()

    before, small, told_before, small_guests = await steps()
    await plain_files(temp_db, world.leaf, 400)
    after, large, told_after, large_guests = await steps()
    assert (after, told_after) == (before + 400, told_before + 400)
    assert (large, large_guests) == (small, small_guests)


def test_a_copy_marked_missing_or_present_fires_no_count_trigger() -> None:
    """No kept count reads a copy's status, so a scan that only marks copies costs no recount."""
    for _name, table, ddl in visibility.triggers():
        if table == "asset_locations":
            assert "status" not in ddl.split(" ON asset_locations")[0], ddl[:120]


async def test_an_order_by_size_reads_the_kept_counts_and_walks_no_file(
    temp_db: Database,
    world: World,
    actors: Actors,
    access: Repository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The facts an order reads agree with the properties; only an order by time walks the files,
    for when the newest under each was imported."""
    folders = [
        one
        for one in await access.visible_folders(actors.admin)
        if one.id in (world.top, world.mid)
    ]
    asked: list[str] = []
    for name in ("fetch_all", "fetch_one"):
        read = getattr(temp_db, name)

        async def heard(sql: str, *params: object, read: Any = read) -> Any:
            asked.append(sql)
            return await read(sql, *params)

        monkeypatch.setattr(temp_db, name, heard)
    by_size = await access.folder_facts(actors.admin, folders, newest=False)
    assert by_size is not None and all(one.newest_at is None for one in by_size)
    assert not any("asset_locations" in sql for sql in asked), "a size order walked the files"
    by_time = await access.folder_facts(actors.admin, folders, newest=True)
    assert by_time is not None
    for folder, sized, timed in zip(folders, by_size, by_time, strict=True):
        contents = await access.folder_contents(actors.admin, folder)
        assert contents is not None
        assert (sized.folder_id, sized.files, sized.bytes) == (
            folder.id,
            contents.files,
            contents.bytes,
        )
        assert (timed.files, timed.bytes) == (sized.files, sized.bytes)
        newest = await temp_db.fetch_one(
            "SELECT MAX(a.added_at) AS at FROM folder_ancestry an"
            " JOIN asset_locations l ON l.folder_id = an.folder_id"
            " JOIN assets a ON a.id = l.asset_id WHERE an.ancestor_id = ?",
            (folder.id,),
        )
        assert newest is not None and timed.newest_at == newest["at"] is not None
    assert await access.folder_facts(actors.guest, folders, newest=True) is None
