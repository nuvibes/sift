# SPDX-License-Identifier: AGPL-3.0-or-later
"""A default cover whose file loses its last copy is picked again from what is still there, and the
boot's repair gives back every such pick a build before this one left behind."""

from __future__ import annotations

import pytest

from sift.kernel.access import default_covers
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import World

pytestmark = pytest.mark.anyio


async def _person(database: Database) -> str:
    person_id = new_id()
    await database.execute(
        "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)", (person_id, person_id)
    )
    return person_id


async def _cover(database: Database, person_id: str) -> str | None:
    row = await database.fetch_one("SELECT cover_asset_id FROM people WHERE id = ?", (person_id,))
    assert row is not None
    return None if row["cover_asset_id"] is None else str(row["cover_asset_id"])


async def _filed(database: Database, world: World) -> str:
    """`loose` then `solo`, both pictures, under one person: `loose` is the pick."""
    for asset_id in (world.loose, world.solo):
        await database.execute("UPDATE assets SET media_type = 'image' WHERE id = ?", (asset_id,))
    person = await _person(database)
    for at, asset_id in enumerate((world.loose, world.solo)):
        await database.execute(
            "INSERT INTO asset_people (asset_id, person_id, decided_at) VALUES (?, ?, ?)",
            (asset_id, person, at),
        )
    assert await _cover(database, person) == world.loose
    return person


async def test_a_pick_whose_last_copy_goes_is_picked_again(temp_db: Database, world: World) -> None:
    person = await _filed(temp_db, world)
    await temp_db.execute("DELETE FROM asset_locations WHERE asset_id = ?", (world.loose,))
    assert await _cover(temp_db, person) == world.solo

    await temp_db.execute(
        "UPDATE asset_locations SET status = 'missing' WHERE asset_id = ?", (world.solo,)
    )
    assert await _cover(temp_db, person) is None, "nothing left to read wears the letter"

    await temp_db.execute(
        "UPDATE asset_locations SET status = 'present' WHERE asset_id = ?", (world.solo,)
    )
    assert await _cover(temp_db, person) == world.solo


async def test_a_chosen_cover_stays_when_its_copy_goes(temp_db: Database, world: World) -> None:
    person = await _filed(temp_db, world)
    await temp_db.execute(
        "UPDATE people SET cover_asset_id = ?, cover_by_default = NULL WHERE id = ?",
        (world.loose, person),
    )
    await temp_db.execute("DELETE FROM asset_locations WHERE asset_id = ?", (world.loose,))
    assert await _cover(temp_db, person) == world.loose


async def test_the_repair_gives_back_a_pick_left_on_a_file_with_no_copy(
    temp_db: Database, world: World
) -> None:
    person = await _filed(temp_db, world)
    async with temp_db.write() as connection:
        await connection.execute("DROP TRIGGER default_cover_copy_gone")
        await connection.execute("DELETE FROM asset_locations WHERE asset_id = ?", (world.loose,))
    assert await _cover(temp_db, person) == world.loose, "left behind, as a build before did"

    async with temp_db.write() as connection:
        await default_covers.keep_true(connection)
    assert await _cover(temp_db, person) == world.solo
    async with temp_db.write() as connection:
        assert await default_covers.let_go_of_absent_picks(connection) == {
            "person": 0,
            "collection": 0,
            "photo_set": 0,
        }
