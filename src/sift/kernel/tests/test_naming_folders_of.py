# SPDX-License-Identifier: AGPL-3.0-or-later
"""The folder that named each person on each of her files, for many people in one read: the
nearest of the folders named for her on that file's root, and never a folder named for another."""

from __future__ import annotations

import sift.slices.suggestions.schema  # noqa: F401
from sift.kernel.access import Repository
from sift.kernel.access.history_sources import nearest_naming_folders, nearest_naming_folders_of
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.sorting import sort_key
from sift.testing.fixtures import World

_NAMED = "INSERT INTO folder_people (folder_id, person_id, created_at) VALUES (?, ?, 0)"
_PERSON = "INSERT INTO people (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)"
_SECOND_PLACE = (
    "INSERT INTO asset_locations"
    " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
    " VALUES (?, ?, ?, ?, 'top/solo-copy.mp4', 'solo-copy.mp4', 0, 0)"
)


async def test_each_person_gets_the_nearest_folder_named_for_her_on_each_file(
    access: Repository, world: World, temp_db: Database
) -> None:
    other = new_id()
    await temp_db.execute(_PERSON, (other, "other person", sort_key("other person")))
    # `solo` sits in `top` too, so `top` names her on it twice, at one depth, beside `leaf`.
    await temp_db.execute(_SECOND_PLACE, (new_id(), world.solo, world.root, world.top))
    for folder_id, person_id in (
        (world.top, world.person),
        (world.leaf, world.person),
        (world.other, other),
    ):
        await temp_db.execute(_NAMED, (folder_id, person_id))

    found = await nearest_naming_folders_of(
        temp_db,
        {world.person: [world.solo, world.twin, world.solo], other: [world.twin, world.solo]},
    )

    leaf = (world.leaf, world.root, "top/mid/leaf", "leaf")
    assert found == {
        world.person: {world.solo: leaf, world.twin: leaf},
        other: {world.twin: (world.other, world.root_two, "other", "other")},
    }
    for person_id, files in found.items():
        assert await nearest_naming_folders(temp_db, person_id, list(files)) == files


async def test_nobody_asked_for_reads_nothing(access: Repository, temp_db: Database) -> None:
    assert await nearest_naming_folders_of(temp_db, {}) == {}
    assert await nearest_naming_folders_of(temp_db, {new_id(): []}) == {}
