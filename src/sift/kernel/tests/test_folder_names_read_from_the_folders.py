# SPDX-License-Identifier: AGPL-3.0-or-later
"""The folder search reads a name of several folders from those folders' copies, not from a list
of their files walked back to their copies again: the same counts the walk of the files gave, and
what choosing the name returns, for every viewer, over nested folders shared and not."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import Any

import pytest

from sift.kernel.access import (
    AllOf,
    AssetFilter,
    Concealment,
    Effect,
    ObjectType,
    Repository,
    Viewer,
    Where,
)
from sift.kernel.access.repository import read_folder_names
from sift.kernel.access.repository.asset_facets import (
    FOLDER_TREE_JOINS,
    FOLDER_TREE_START,
    folders_named,
)
from sift.kernel.access.repository.assets import facet_query
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors, World, hide

pytestmark = pytest.mark.integration

#: The walk this replaced: every file, its copies, the folder groups, and the files under the
#: searched folders as a list it started from.
_WALKED_JOINS = (
    "\n  CROSS JOIN asset_locations fxl ON fxl.asset_id = a.id"
    "\n  CROSS JOIN in_scope fxs ON fxs.folder_id = fxl.folder_id"
    " AND fxs.grp >= :folder_groups_from"
)
_WALKED_FILES = (
    "\n   AND a.id IN (SELECT fxu.asset_id FROM in_scope fxt"
    " CROSS JOIN asset_locations fxu ON fxu.folder_id = fxt.folder_id"
    " WHERE fxt.grp >= :folder_groups_from)"
)


def _walked(where: str, *, joins: str, value: str, start: str = "", **rest: Any) -> str:
    # An admin's walk starts from the folders, anybody else's from their own files.
    assert (start, joins) in ((FOLDER_TREE_START, ""), ("", FOLDER_TREE_JOINS))
    return facet_query(where, joins=_WALKED_JOINS, value=value, extra=_WALKED_FILES, **rest)


async def _wall(access: Repository, viewer: Viewer, folders: Sequence[str]) -> int:
    asked = AssetFilter(where=AllOf((Where("folder", (0,)),)), folder_scope=(tuple(folders),))
    return (await access.visible_assets(viewer, limit=1, asset_filter=asked)).total


async def _copy(temp_db: Database, asset: str, root: str, folder: str, path: str) -> None:
    await temp_db.execute(
        "INSERT INTO asset_locations"
        " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
        " VALUES (?, ?, ?, ?, ?, ?, 0, 0)",
        (new_id(), asset, root, folder, path, path.rsplit("/", 1)[-1]),
    )


async def test_a_name_of_several_folders_counts_as_the_walk_of_its_files(
    temp_db: Database,
    world: World,
    actors: Actors,
    access: Repository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    second, inner = new_id(), new_id()
    for folder, root, parent, path, name in (
        (second, world.root_two, world.other, "other/leaf", "leaf"),
        (inner, world.root, world.top, "top/top", "top"),
    ):
        await temp_db.execute(
            "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)",
            (folder, root, parent, path, name),
        )
    await _copy(temp_db, world.twin, world.root_two, second, "other/leaf/twin.mp4")
    await _copy(temp_db, world.solo, world.root, inner, "top/top/solo.mp4")
    await _copy(temp_db, world.twin, world.root, world.mid, "top/mid/twin.mp4")
    # The guest is shared one file, through its copy in the second folder of a name.
    await access.grant(ObjectType.FOLDER, second, actors.guest.id, Effect.SHARE)
    await hide(temp_db, "folder", world.leaf, actors.admin.id)
    names = {"leaf": [second, world.leaf], "top": [world.top, inner], "mid": [world.mid]}
    viewers = {
        "admin": actors.admin,
        "open": replace(actors.admin, show_hidden=True),
        "guest": actors.guest,
    }
    for label, viewer in viewers.items():
        for hidden in (False, True):
            read = await access.folder_names_counted(viewer, names, limit=10, hidden_only=hidden)
            with monkeypatch.context() as patched:
                patched.setattr(read_folder_names, "facet_query", _walked)
                walked = await access.folder_names_counted(
                    viewer, names, limit=10, hidden_only=hidden
                )
            assert read == walked, (label, hidden)
        shown = await access.folder_names_counted(viewer, names, limit=10)
        counted = {one.value: one.count for one in shown}
        for name in ("leaf", "top"):
            assert counted.get(name, 0) == await _wall(access, viewer, names[name]), (label, name)
    guest = await access.folder_names_counted(actors.guest, names, limit=10)
    assert {one.value: one.count for one in guest} == {"leaf": 1, "top": 1, "mid": 1}


async def test_a_name_one_of_whose_folders_is_hidden_counts_what_choosing_it_shows(
    temp_db: Database, world: World, actors: Actors, access: Repository
) -> None:
    second = new_id()
    await temp_db.execute(
        "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)",
        (second, world.root_two, world.other, "other/leaf", "leaf"),
    )
    await _copy(temp_db, world.twin, world.root_two, second, "other/leaf/twin.mp4")
    await hide(temp_db, "folder", world.leaf, actors.admin.id)
    # Hidden shut, its tiles drawn locked: the one viewer whose kept count holds a hidden file.
    locked = replace(actors.admin, concealment=Concealment.PLACEHOLDER)
    names = folders_named(await access.visible_folders(locked), "leaf", locked)
    assert names == {"leaf": [second]}

    shown = await access.folder_names_counted(locked, names, limit=10)

    assert {one.value: one.count for one in shown} == {
        "leaf": await _wall(access, locked, [second])
    }
    assert await _wall(access, locked, [second]) == 1
