# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.kernel.db import Database
from sift.slices.importing.schema import VERSION, initialize

pytestmark = pytest.mark.anyio


async def _tables(db: Database) -> set[str]:
    rows = await db.fetch_all("SELECT name FROM sqlite_master WHERE type = 'table'")
    return {str(row["name"]) for row in rows}


async def test_a_fresh_database_is_given_the_table(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await connection.execute("DROP TABLE IF EXISTS root_import_prefs")
        assert "root_import_prefs" not in await _tables(temp_db)

        await initialize(connection, on_disk=0)

    assert "root_import_prefs" in await _tables(temp_db)


async def test_a_library_already_holding_the_table_keeps_what_is_in_it(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await connection.execute("CREATE TABLE library_roots (id TEXT PRIMARY KEY)")
        await connection.execute("INSERT INTO library_roots (id) VALUES ('r1')")
        await initialize(connection, on_disk=0)
        await connection.execute(
            "INSERT INTO root_import_prefs (root_id, key, value, updated_at)"
            " VALUES ('r1', 'k', 'v', 0)"
        )

        await initialize(connection, on_disk=VERSION)

    rows = await temp_db.fetch_all("SELECT value FROM root_import_prefs")
    assert [str(row["value"]) for row in rows] == ["v"]


async def test_a_library_from_before_a_cancel_was_kept_is_given_its_table(
    temp_db: Database,
) -> None:
    async with temp_db.write() as connection:
        await connection.execute("CREATE TABLE library_roots (id TEXT PRIMARY KEY)")
        await connection.execute("INSERT INTO library_roots (id) VALUES ('r1')")
        await initialize(connection, on_disk=0)
        await connection.execute("DROP TABLE older_work_called_off")
        await connection.execute("INSERT INTO root_import_prefs VALUES ('r1', 'k', 'v', 0)")

        await initialize(connection, on_disk=1)

    assert await temp_db.fetch_all("SELECT product FROM older_work_called_off") == []
    rows = await temp_db.fetch_all("SELECT value FROM root_import_prefs")
    assert [str(row["value"]) for row in rows] == ["v"]
