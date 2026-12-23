# SPDX-License-Identifier: AGPL-3.0-or-later
"""The work before a commit asks the schema which of its tables a connection holds: once for all
of them, again while one is missing, and again after one went."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import aiosqlite  # nosemgrep: sift-no-database-driver-outside-kernel
import pytest

from sift.kernel.access import tables_held
from sift.kernel.db import Database
from sift.testing.fixture_library import FixtureLibrary, fixture_library
from sift.testing.library import hidden_row

Library = tuple[FixtureLibrary, Database]


@pytest.fixture
async def library(tmp_path: Path) -> AsyncIterator[Library]:
    """A library no write of this connection has settled yet."""
    lib = await fixture_library(60, 7, tmp_path / "library.sqlite3")
    database = Database(lib.path, readers=1)
    await database.connect()
    try:
        yield lib, database
    finally:
        await database.close()


@pytest.fixture
def heard(library: Library, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every statement any connection is asked, in order."""
    asked: list[str] = []
    for name in ("execute", "execute_fetchall"):
        inner = getattr(aiosqlite.Connection, name)

        def spy(self: Any, sql: Any, *args: Any, inner: Any = inner) -> Any:
            asked.append(str(sql))
            return inner(self, sql, *args)

        monkeypatch.setattr(aiosqlite.Connection, name, spy)
    return asked


def _of_the_schema(asked: list[str]) -> int:
    return sum("sqlite_master" in one or "sqlite_schema" in one for one in asked)


async def test_a_connections_writes_read_the_schema_once_in_all(
    library: Library, heard: list[str]
) -> None:
    lib, database = library
    await database.execute(*hidden_row("asset", lib.asset, lib.admin))
    assert _of_the_schema(heard) == 1
    await database.execute(*hidden_row("asset", lib.asset, lib.admin, hidden=False))
    await database.execute(*hidden_row("person", lib.small_person, lib.guests[0]))
    assert _of_the_schema(heard) == 1


async def test_a_table_missing_is_asked_for_until_a_step_adds_it(
    tmp_path: Path, heard: list[str]
) -> None:
    older = Database(tmp_path / "older.sqlite3", readers=1)
    await older.connect()
    try:
        async with older.write() as connection:
            await connection.execute("CREATE TABLE visibility_owed (user_id TEXT)")
            assert await tables_held.holds(connection, "visibility_owed")
            assert not await tables_held.holds(connection, "visibility_move")
            await connection.execute("CREATE TABLE visibility_move (id TEXT)")
            assert await tables_held.holds(connection, "visibility_move")
            heard.clear()
            assert await tables_held.holds(connection, "visibility_move")
            assert await tables_held.holds(connection, "visibility_owed")
            assert _of_the_schema(heard) == 0
            for table in ("visibility_move", "visibility_owed"):
                # nosemgrep: sift-no-string-built-sql (the test's own table names)
                await connection.execute(f"DROP TABLE {table}")
            tables_held.forget(connection)
            assert not await tables_held.holds(connection, "visibility_move")
    finally:
        await older.close()


async def test_a_table_dropped_since_stops_no_write(library: Library) -> None:
    """An older record's step drops the owed totals and makes them anew."""
    lib, database = library
    await database.execute(*hidden_row("asset", lib.asset, lib.admin))
    await database.execute("DROP TABLE workbench_totals_owed")
    await database.execute(*hidden_row("asset", lib.asset, lib.admin, hidden=False))
    held = await database.fetch_one(
        "SELECT hidden FROM asset_user_state WHERE asset_id = ? AND user_id = ?",
        (lib.asset, lib.admin),
    )
    assert held is not None and not held["hidden"]
