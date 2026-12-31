# SPDX-License-Identifier: AGPL-3.0-or-later
"""The v22 step: the tunnel chosen for joining a swap becomes the default for every swap."""

from __future__ import annotations

import pytest

from sift.kernel.db import Database
from sift.kernel.settings_registry import get_retired
from sift.slices.settings_hub.schema import initialize_settings

pytestmark = [pytest.mark.integration]

#: Written out, never imported: the step describes a database in the world.
BEFORE = 21
OLD = "swap.guest_tunnel"
NEW = "swap.default_tunnel"
KEPT = "compress.target_small_mb"


async def _made(database: Database, rows: tuple[tuple[str, str], ...]) -> None:
    async with database.write() as connection:
        await connection.execute("CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY)")
        await initialize_settings(connection, on_disk=0)
        for key, value in rows:
            await connection.execute(
                "INSERT INTO app_settings (key, value) VALUES (?, ?)", (key, value)
            )


async def _stored(database: Database) -> dict[str, str]:
    rows = await database.fetch_all("SELECT key, value FROM app_settings")
    return {str(row["key"]): str(row["value"]) for row in rows if row["key"] in (OLD, NEW, KEPT)}


@pytest.mark.parametrize(
    ("rows", "after"),
    [
        (((OLD, '"t1"'), (KEPT, "12")), {NEW: '"t1"', KEPT: "12"}),
        (((OLD, '"t1"'), (NEW, '"t2"')), {NEW: '"t2"'}),
        (((KEPT, "12"),), {KEPT: "12"}),
    ],
    ids=["carried", "the new key wins", "nothing chosen"],
)
async def test_the_tunnel_chosen_for_joining_is_the_default_for_every_swap(
    temp_db: Database, rows: tuple[tuple[str, str], ...], after: dict[str, str]
) -> None:
    await _made(temp_db, rows)
    async with temp_db.write() as connection:
        await initialize_settings(connection, on_disk=BEFORE)
    assert await _stored(temp_db) == after


def test_the_old_key_is_answered_by_the_new_one() -> None:
    import sift.slices.swap  # noqa: F401 (registers the setting)

    retired = get_retired(OLD)
    assert retired is not None and retired.into == (NEW,)
    assert retired.read(("t1",)) == "t1"
    assert retired.write("t2", ("t1",)) == ("t2",)
