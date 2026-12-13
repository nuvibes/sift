# SPDX-License-Identifier: AGPL-3.0-or-later
"""The v19 step: Theater's layouts hold only their grid.

The removed preview key's stored answer goes, and a default layout stored under one of the four
names that drew more than its grid is carried to the grid of the same shape. Every other stored
value stays as it was.
"""

from __future__ import annotations

import pytest

from sift.kernel.db import Database
from sift.slices.settings_hub.schema import initialize_settings

pytestmark = [pytest.mark.integration]

#: The version this step upgrades from, written out: it describes a database in the world.
BEFORE = 18

#: Written out, never imported: the step must not move with the code.
STORED = (
    ("u1", "theater.center_stage", '"newest"'),
    ("u1", "theater.layout", '"center_stage_three"'),
    ("u2", "theater.layout", '"center_stage_grid"'),
    ("u3", "theater.layout", '"stacked"'),
    ("u3", "theater.autoplay", "true"),
)


async def _made(database: Database) -> None:
    async with database.write() as connection:
        await connection.execute("CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY)")
        for user in ("u1", "u2", "u3"):
            await connection.execute("INSERT INTO users (id) VALUES (?)", (user,))
        await initialize_settings(connection, on_disk=0)
        for user, key, value in STORED:
            await connection.execute(
                "INSERT INTO user_settings (user_id, key, value) VALUES (?, ?, ?)",
                (user, key, value),
            )


async def _stored(database: Database) -> set[tuple[str, str, str]]:
    rows = await database.fetch_all("SELECT user_id, key, value FROM user_settings")
    return {(str(row["user_id"]), str(row["key"]), str(row["value"])) for row in rows}


async def test_the_preview_key_goes_and_each_layout_is_carried_to_its_grid(
    temp_db: Database,
) -> None:
    await _made(temp_db)
    async with temp_db.write() as connection:
        await initialize_settings(connection, on_disk=BEFORE)
    assert await _stored(temp_db) == {
        ("u1", "theater.layout", '"side_by_side_by_side"'),
        ("u2", "theater.layout", '"grid"'),
        ("u3", "theater.layout", '"stacked"'),
        ("u3", "theater.autoplay", "true"),
    }


async def test_a_library_already_past_the_step_is_left_alone(temp_db: Database) -> None:
    await _made(temp_db)
    async with temp_db.write() as connection:
        await initialize_settings(connection, on_disk=BEFORE + 1)
    assert await _stored(temp_db) == set(STORED)
