# SPDX-License-Identifier: AGPL-3.0-or-later
"""The v20 step: backups are kept by day, week and month, and an update deletes nothing the old
rule kept.

The age rule's days become the days kept, and its "never" (zero) the count the library kept. The
count itself stays as the floor of newest, seven where it was never chosen, which was its default.
A new library stores none of it and takes the defaults.
"""

from __future__ import annotations

import pytest

from sift.kernel.db import Database
from sift.slices.settings_hub.schema import initialize_settings

pytestmark = [pytest.mark.integration]

#: The version this step upgrades from, written out: it describes a database in the world.
BEFORE = 19


async def _stepped(
    database: Database, stored: dict[str, str], on_disk: int = BEFORE
) -> dict[str, str]:
    async with database.write() as connection:
        await connection.execute("CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY)")
        await initialize_settings(connection, on_disk=0)
        for key, value in stored.items():
            await connection.execute(
                "INSERT INTO app_settings (key, value) VALUES (?, ?)", (key, value)
            )
        await initialize_settings(connection, on_disk=on_disk)
    rows = await database.fetch_all("SELECT key, value FROM app_settings")
    return {str(row["key"]): str(row["value"]) for row in rows}


@pytest.mark.parametrize(
    ("stored", "after"),
    [
        (
            {"backup.keep_days": "14", "backup.keep": "3"},
            {"backup.keep_daily": "14", "backup.keep": "3"},
        ),
        (
            {"backup.keep_days": "0", "backup.keep": "12"},
            {"backup.keep_daily": "12", "backup.keep": "12"},
        ),
        ({"backup.keep_days": "0"}, {"backup.keep_daily": "7", "backup.keep": "7"}),
        ({"backup.keep_days": "9999"}, {"backup.keep_daily": "3650", "backup.keep": "7"}),
        ({}, {"backup.keep": "7"}),
    ],
)
async def test_the_age_rule_becomes_the_days_kept_and_the_count_the_floor(
    temp_db: Database, stored: dict[str, str], after: dict[str, str]
) -> None:
    assert await _stepped(temp_db, stored) == after


async def test_a_new_library_stores_nothing(temp_db: Database) -> None:
    assert await _stepped(temp_db, {}, on_disk=0) == {}


async def test_a_library_already_past_the_step_is_left_alone(temp_db: Database) -> None:
    assert await _stepped(temp_db, {"backup.keep_days": "3"}, on_disk=BEFORE + 1) == {
        "backup.keep_days": "3"
    }
