# SPDX-License-Identifier: AGPL-3.0-or-later
"""A trigger no build of this one names, in a set a build wrote, is dropped by its name at start
without rebuilding any stored answer; a name that needs quoting is quoted, not run."""

from __future__ import annotations

import pytest

from sift.kernel.access import visibility, visibility_made
from sift.kernel.db import Connection, Database

_STALE = 'vis_old"step'
_MAKE_STALE = 'CREATE TRIGGER "vis_old""step" AFTER INSERT ON tags BEGIN SELECT 1; END'
_PRESENT = "SELECT name FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'vis_%'"


async def test_a_stale_trigger_a_build_wrote_is_dropped_without_a_rebuild(
    temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await connection.execute(_MAKE_STALE)
        await visibility_made.record(connection)

    async def no_rebuild(_connection: Connection) -> None:
        raise AssertionError("a set a build wrote rebuilt every answer")

    monkeypatch.setattr(visibility, "refresh_everything", no_rebuild)
    async with temp_db.write() as connection:
        await visibility.keep_true(connection)

    present = {str(row["name"]) for row in await temp_db.fetch_all(_PRESENT)}
    assert _STALE not in present
    assert {name for name, _table, _ddl in visibility.triggers()} <= present


async def test_dropping_names_no_trigger_present_changes_nothing(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    before = [str(row["name"]) for row in await temp_db.fetch_all(_PRESENT)]
    async with temp_db.write() as connection:
        await visibility_made.drop(connection, ['vis_gone"; DROP TABLE tags; SELECT "'])
    assert [str(row["name"]) for row in await temp_db.fetch_all(_PRESENT)] == before
    assert await temp_db.fetch_all("SELECT 1 FROM sqlite_master WHERE name = 'tags'")
