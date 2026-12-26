# SPDX-License-Identifier: AGPL-3.0-or-later
"""Under another filter the Folder column counts each name as choosing it filters: every file in a
folder of that name or anywhere below one, among the filter's files, for an admin and for a guest;
under kinds alone off the counts kept per folder and kind; and a guest's read follows their files."""

from __future__ import annotations

from dataclasses import replace
from typing import Any, cast

import pytest

from sift.kernel.access import (
    AllOf,
    AssetFilter,
    Concealment,
    Effect,
    FolderDepth,
    Not,
    ObjectType,
    Repository,
    Viewer,
    Where,
    visibility,
    visibility_by_media,
    visibility_refill,
)
from sift.kernel.access.repository.asset_facets import folders_named
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors, hide
from sift.testing.steps import Counted

pytestmark = pytest.mark.integration

#: Three levels and a second top folder sharing the middle one's name.
_TREE = (("top", None, "top"), ("mid", "top", "top/mid"), ("leaf", "mid", "top/mid/leaf"))


async def _file(db: Database, root: str, folder: str, path: str, kind: str, tag: str | None) -> str:
    asset = new_id()
    await db.execute(
        "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
        " VALUES (?, ?, 1, ?, 0)",
        (asset, "digest-" + asset, kind),
    )
    await _copy(db, asset, root, folder, path)
    if tag is not None:
        await db.execute("INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", (asset, tag))
    return asset


async def _copy(db: Database, asset: str, root: str, folder: str, path: str) -> None:
    await db.execute(
        "INSERT INTO asset_locations"
        " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
        " VALUES (?, ?, ?, ?, ?, ?, 0, 0)",
        (new_id(), asset, root, folder, path, path.rsplit("/", 1)[-1]),
    )


async def _library(db: Database, access: Repository, actors: Actors) -> dict[str, Any]:
    """Files of two kinds at each of three levels, half of them tagged; a second top folder named
    as the middle one, unshared, holding one file of both trees and one file shared alone. The
    guest is shared the first top folder, less one file in it."""
    root, tag = new_id(), new_id()
    await db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'r', '/r', 0)",
        (root,),
    )
    await db.execute(
        "INSERT INTO tags (id, name, name_sort, created_at) VALUES (?, 'tag', 'tag', 0)", (tag,)
    )
    ids: dict[str, str] = {}
    for name, parent, path in (*_TREE, ("other", None, "mid")):
        ids[name] = new_id()
        await db.execute(
            "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)",
            (ids[name], root, ids.get(parent or ""), path, path.rsplit("/", 1)[-1]),
        )
    n = 0
    for level in ("top", "mid", "leaf"):
        for kind in ("video", "image"):
            for tagged in (tag, None, tag):
                n += 1
                await _file(db, root, ids[level], f"{level}/{n}", kind, tagged)
    both = await _file(db, root, ids["leaf"], "top/mid/leaf/both", "image", tag)
    await _copy(db, both, root, ids["other"], "mid/both")
    alone = await _file(db, root, ids["other"], "mid/alone", "image", tag)
    await access.grant(ObjectType.FOLDER, ids["top"], actors.guest.id, Effect.SHARE)
    await access.grant(ObjectType.ITEM, alone, actors.guest.id, Effect.SHARE)
    # One image inside the shared tree withheld from the guest: their counts are not the admin's.
    withheld = await _file(db, root, ids["leaf"], "top/mid/leaf/withheld", "image", tag)
    await access.grant(ObjectType.ITEM, withheld, actors.guest.id, Effect.RESTRICT)
    return {"root": root, "tag": tag, "folders": ids}


async def _chosen(access: Repository, viewer: Viewer, base: tuple[Any, ...]) -> dict[str, int]:
    """Each name's wall total when it is chosen beside `base`, over the folders it resolves to."""
    named = folders_named(await access.visible_folders(viewer), "", viewer)
    walls: dict[str, int] = {}
    for name, folders in named.items():
        asked = AssetFilter(
            where=AllOf((*base, Where("folder", (0,)))), folder_scope=(tuple(folders),)
        )
        total = (await access.visible_assets(viewer, limit=1, asset_filter=asked)).total
        if total:
            walls[name] = total
    return walls


async def _column(access: Repository, viewer: Viewer, base: tuple[Any, ...]) -> dict[str, int]:
    asked = AssetFilter(where=AllOf(base)) if base else AssetFilter()
    column = await access.facet_counts(viewer, "in", asset_filter=asked, limit=200)
    return {one.value: one.count for one in column}


def _filters(library: dict[str, Any]) -> dict[str, tuple[Any, ...]]:
    return {
        "a tag": (Where("tags", (library["tag"],)),),
        "images": (Where("media_type", ("image",)),),
        "a tag and images": (Where("tags", (library["tag"],)), Where("media_type", ("image",))),
        "no tag": (Not(Where("has_tags")),),
    }


@pytest.mark.parametrize("asked", ["a tag", "images", "a tag and images", "no tag"])
async def test_each_folder_counts_what_choosing_it_shows_under_another_filter(
    temp_db: Database, access: Repository, actors: Actors, asked: str
) -> None:
    library = await _library(temp_db, access, actors)
    base = _filters(library)[asked]
    for viewer in (actors.admin, actors.guest):
        walls = await _chosen(access, viewer, base)
        assert walls, viewer
        assert await _column(access, viewer, base) == walls
    # The top folder holds every level below it: more than the files directly in it.
    assert (await _column(access, actors.admin, base))["top"] >= 6
    async with temp_db.write() as connection:
        assert await visibility.differences(connection) == []


async def _spelled_two_ways(db: Database, access: Repository, actors: Actors) -> dict[str, Any]:
    """The library with a folder below the leaf spelling the middle one's name another way, its
    files copied into the top folder too."""
    library = await _library(db, access, actors)
    root, folders, tag, deep = library["root"], library["folders"], library["tag"], new_id()
    await db.execute(
        "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
        " VALUES (?, ?, ?, 'top/mid/leaf/MID', 'MID')",
        (deep, root, folders["leaf"]),
    )
    for kind in ("video", "image"):
        for tagged in (tag, None):
            path = f"top/mid/leaf/MID/{kind}{tagged}"
            file = await _file(db, root, deep, path, kind, tagged)
            await _copy(db, file, root, folders["top"], f"top/{kind}{tagged}")
    return library


@pytest.mark.parametrize("asked", ["a tag", "no tag"])
async def test_a_hidden_folder_is_named_by_no_column_a_shut_vault_shows(
    temp_db: Database, access: Repository, actors: Actors, asked: str
) -> None:
    library = await _spelled_two_ways(temp_db, access, actors)
    base = _filters(library)[asked]
    await hide(temp_db, "folder", library["folders"]["leaf"], actors.admin.id)
    shut = await _column(access, actors.admin, base)
    locked = replace(actors.admin, concealment=Concealment.PLACEHOLDER)
    held = await _column(access, locked, base)
    opened = await _column(access, replace(actors.admin, show_hidden=True), base)
    for viewer, column in ((actors.admin, shut), (locked, held)):
        assert "leaf" not in column
        assert column == await _chosen(access, viewer, base)
    assert opened["leaf"] > 0
    # The files a shut vault holds back still count where their tiles are drawn.
    assert shut["top"] < held["top"] == opened["top"]


@pytest.mark.parametrize("asked", ["a tag", "no tag"])
async def test_the_column_is_one_walk_of_the_files_whatever_names_share_a_folder(
    temp_db: Database, access: Repository, actors: Actors, asked: str
) -> None:
    """Alone or beside other columns, under one folder's own files or its whole subtree: a name
    spelled two ways, or borne by two folders, is never walked for again."""
    library = await _spelled_two_ways(temp_db, access, actors)
    tree = AllOf(_filters(library)[asked])
    top = library["folders"]["top"]
    scoped = AllOf((tree, Where("folder", (0,))))
    questions = (
        AssetFilter(where=tree, folder_depth=FolderDepth.DIRECT),
        AssetFilter(where=scoped, folder_scope=((top,),)),
        AssetFilter(where=scoped, folder_scope=((top,),), folder_depth=FolderDepth.DIRECT),
    )
    for viewer in (actors.admin, actors.guest):
        named = folders_named(await access.visible_folders(viewer), "", viewer)
        for question in questions:
            walked = await access.folder_names_counted(
                viewer, named, asset_filter=question, limit=50, walk=True
            )
            counted = Counted(temp_db.path)
            try:
                reads = FileReads(cast(Any, counted), cast(Any, None))
                column = await reads.facet_columns(
                    viewer, ["in", "filetype"], asset_filter=question, limit=50
                )
            finally:
                counted.connection.close()
            assert walked, question
            assert sorted((one.value, one.count) for one in column["in"]) == sorted(
                (one.value, one.count) for one in walked
            )
            assert sum("kept(" in text for text in counted.texts) == 1


async def _steps(db: Database, viewer: Viewer, base: tuple[Any, ...]) -> tuple[int, object]:
    counted = Counted(db.path)
    try:
        reads = FileReads(cast(Any, counted), cast(Any, None))
        column = await reads.facet_counts(viewer, "in", asset_filter=AssetFilter(where=AllOf(base)))
        return counted.steps, sorted((one.value, one.count) for one in column)
    finally:
        counted.connection.close()


@pytest.mark.parametrize("asked", ["a tag", "images"])
async def test_a_guests_folder_column_costs_the_same_whatever_hidden_files_it_holds(
    temp_db: Database, access: Repository, actors: Actors, asked: str
) -> None:
    """Hidden files first outside the filter, then inside it: the same rows either way, so only
    what they carry differs."""
    library = await _library(temp_db, access, actors)
    base = _filters(library)[asked]
    other = new_id()
    await temp_db.execute(
        "INSERT INTO tags (id, name, name_sort, created_at) VALUES (?, 'other', 'other', 0)",
        (other,),
    )
    folder = library["folders"]["other"]
    hidden = [
        await _file(temp_db, library["root"], folder, f"mid/hidden {n}", "video", other)
        for n in range(40)
    ]
    before = await _steps(temp_db, actors.guest, base)
    admin_before = await _steps(temp_db, actors.admin, base)
    for asset in hidden:
        await temp_db.execute("UPDATE assets SET media_type = 'image' WHERE id = ?", (asset,))
        await temp_db.execute(
            "UPDATE asset_tags SET tag_id = ? WHERE asset_id = ?", (library["tag"], asset)
        )
    assert await _steps(temp_db, actors.guest, base) == before
    # The admin is shown them, and pays for them.
    assert (await _steps(temp_db, actors.admin, base))[1] != admin_before[1]


async def test_a_folder_renamed_leaves_its_counts_stale_then_dropped_and_filled_again(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    """Recounting a renamed folder's subtree in its write held the writer about 1 ms a file."""
    library = await _library(temp_db, access, actors)
    renamed = await temp_db.fetch_all(
        "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'vis_folders_name%'"
    )
    assert [one["name"] for one in renamed] == ["vis_folders_name"]
    assert "viewer_assets" not in str(renamed[0]["sql"])

    await temp_db.execute(
        "UPDATE folders SET name = 'attic' WHERE id = ?", (library["folders"]["top"],)
    )

    (held,) = await temp_db.fetch_all("SELECT upto, done FROM visibility_by_column")
    assert (str(held["upto"]), int(held["done"])) == (visibility_by_media.STALE, 0)
    for viewer in (actors.admin, actors.guest):
        walls = await _chosen(access, viewer, ())
        assert "attic" in walls and "top" not in walls
        # Walked while the counts are stale.
        assert await _column(access, viewer, ()) == walls
    await visibility_by_media.fill_in_background(temp_db)
    (held,) = await temp_db.fetch_all("SELECT upto, done FROM visibility_by_column")
    assert int(held["done"]) == 1
    for viewer in (actors.admin, actors.guest):
        assert await _column(access, viewer, ()) == await _chosen(access, viewer, ())
    async with temp_db.write() as connection:
        assert await visibility.differences(connection) == []


async def test_a_rename_starts_the_fill_behind_its_own_write(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    library = await _library(temp_db, access, actors)
    await visibility_refill.remember(temp_db)

    await temp_db.execute(
        "UPDATE folders SET name = 'attic' WHERE id = ?", (library["folders"]["mid"],)
    )
    await visibility_by_media._FILLING[temp_db]

    (held,) = await temp_db.fetch_all("SELECT upto, done FROM visibility_by_column")
    assert int(held["done"]) == 1
    async with temp_db.write() as connection:
        assert await visibility.differences(connection) == []


async def test_each_folder_counts_its_own_files_where_only_its_own_are_asked_for(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    """Folders' own files alone, under no other filter: the stored column, never the subtree's."""
    await _library(temp_db, access, actors)
    own = AssetFilter(folder_depth=FolderDepth.DIRECT)
    for viewer in (actors.admin, actors.guest):
        column = await access.facet_counts(viewer, "in", asset_filter=own, limit=200)
        named = folders_named(await access.visible_folders(viewer), "", viewer)
        walls = {
            name: (
                await access.visible_assets(
                    viewer,
                    limit=1,
                    asset_filter=replace(
                        own, where=Where("folder", (0,)), folder_scope=(tuple(folders),)
                    ),
                )
            ).total
            for name, folders in named.items()
        }
        assert {one.value: one.count for one in column} == walls
        assert walls["top"] == 6 < (await _column(access, viewer, ()))["top"]
