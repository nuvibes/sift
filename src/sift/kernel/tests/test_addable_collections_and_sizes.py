# SPDX-License-Identifier: AGPL-3.0-or-later
"""Two reads a picker and a selection draw on, each held to the viewer: which collections they may
add to, and how many bytes of a list of files they may see."""

from __future__ import annotations

import pytest

from sift.kernel.access import Effect, ObjectType, Repository, Role
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.sorting import sort_key
from sift.testing.fixtures import Actors, World, create_user

pytestmark = pytest.mark.anyio


async def _shelf(database: Database, owner_id: str | None) -> str:
    collection_id = new_id()
    await database.execute(
        "INSERT INTO collections (id, name, name_sort, owner_id, created_at)"
        " VALUES (?, ?, ?, ?, 0)",
        (collection_id, "shelf", sort_key("shelf"), owner_id),
    )
    return collection_id


async def test_an_admin_adds_to_the_library_and_a_guest_only_to_their_own(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    mine = await _shelf(temp_db, actors.guest.id)
    other_guest = await create_user(temp_db, Role.GUEST)
    theirs = await _shelf(temp_db, other_guest.id)
    asked = [world.collection, mine, theirs, mine, "", new_id()]

    assert await access.addable_collections(actors.admin, asked) == {world.collection}
    assert await access.addable_collections(actors.guest, asked) == {mine}
    assert await access.addable_collections(other_guest, asked) == {theirs}
    # An empty id would bind as nothing at all; it is dropped before the read.
    assert await access.addable_collections(actors.guest, ["", ""]) == set()


async def test_the_sizes_of_a_selection_count_only_the_files_this_viewer_sees(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await temp_db.execute("UPDATE assets SET size_bytes = 100 WHERE id = ?", (world.solo,))
    await temp_db.execute("UPDATE assets SET size_bytes = 20 WHERE id = ?", (world.twin,))
    await temp_db.execute("UPDATE assets SET size_bytes = NULL WHERE id = ?", (world.loose,))
    asked = [world.solo, world.twin, world.loose, world.solo, new_id()]

    assert await access.sizes_of(actors.admin, asked) == (120, 2)
    assert await access.sizes_of(actors.guest, asked) == (0, 0)
    await access.grant(ObjectType.ITEM, world.solo, actors.guest.id, Effect.SHARE)
    assert await access.sizes_of(actors.guest, asked) == (100, 1)
    assert await access.sizes_of(actors.admin, []) == (0, 0)
