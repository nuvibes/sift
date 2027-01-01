# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.kernel.db import Database
from sift.slices.settings_hub.schema import initialize_settings

pytestmark = [pytest.mark.integration]

BEFORE = 14

COLOUR = "appearance.theme_accent_hex"
KEPT = "appearance.theme_accent_swatches"
ACCENT = "appearance.theme_accent"

CHOSEN = '"#7a4cd6"'
OTHER = '"#2a9d8f"'
STARTING_BLUE = '"#2563eb"'


async def _made(database: Database, rows: tuple[tuple[str, str, str], ...]) -> None:
    async with database.write() as connection:
        await connection.execute("CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY)")
        await initialize_settings(connection, on_disk=0)
        for user in sorted({row[0] for row in rows}):
            await connection.execute("INSERT INTO users (id) VALUES (?)", (user,))
        for user, key, value in rows:
            await connection.execute(
                "INSERT INTO user_settings (user_id, key, value) VALUES (?, ?, ?)",
                (user, key, value),
            )


async def _stepped(database: Database, on_disk: int = BEFORE) -> dict[tuple[str, str], str]:
    async with database.write() as connection:
        await initialize_settings(connection, on_disk=on_disk)
    rows = await database.fetch_all("SELECT user_id, key, value FROM user_settings")
    return {(str(row["user_id"]), str(row["key"])): str(row["value"]) for row in rows}


async def test_a_chosen_colour_becomes_the_first_kept_and_stays_in_force(temp_db: Database) -> None:
    await _made(temp_db, (("u1", COLOUR, CHOSEN), ("u1", ACCENT, '"custom"')))
    assert await _stepped(temp_db) == {
        ("u1", COLOUR): CHOSEN,
        ("u1", ACCENT): '"custom"',
        ("u1", KEPT): f"[{CHOSEN}]",
    }


async def test_each_person_keeps_their_own(temp_db: Database) -> None:
    await _made(
        temp_db,
        (
            ("u1", COLOUR, CHOSEN),
            ("u2", COLOUR, OTHER),
            ("u2", ACCENT, '"gold"'),
            ("u3", ACCENT, '"red"'),
        ),
    )
    stepped = await _stepped(temp_db)
    assert stepped[("u1", KEPT)] == f"[{CHOSEN}]"
    assert stepped[("u2", KEPT)] == f"[{OTHER}]"
    assert ("u3", KEPT) not in stepped


async def test_the_starting_blue_is_not_kept(temp_db: Database) -> None:
    await _made(temp_db, (("u1", COLOUR, STARTING_BLUE),))
    assert ("u1", KEPT) not in await _stepped(temp_db)


async def test_a_value_of_the_wrong_shape_is_not_kept(temp_db: Database) -> None:
    await _made(temp_db, (("u1", COLOUR, '"burnt umber"'), ("u2", COLOUR, '"#7A4CD6"')))
    stepped = await _stepped(temp_db)
    assert ("u1", KEPT) not in stepped
    assert ("u2", KEPT) not in stepped


async def test_a_list_already_kept_is_left_alone(temp_db: Database) -> None:
    await _made(temp_db, (("u1", COLOUR, CHOSEN), ("u1", KEPT, f"[{OTHER}]")))
    assert (await _stepped(temp_db))[("u1", KEPT)] == f"[{OTHER}]"


async def test_a_library_already_past_the_step_is_left_alone(temp_db: Database) -> None:
    await _made(temp_db, (("u1", COLOUR, CHOSEN),))
    assert ("u1", KEPT) not in await _stepped(temp_db, BEFORE + 1)
