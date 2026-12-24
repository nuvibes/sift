# SPDX-License-Identifier: AGPL-3.0-or-later
"""App History counts its lines from the closings' index alone, never from each line's row."""

from __future__ import annotations

import pytest

from sift.kernel.access.history_feed import _ADMIN_PAGE
from sift.kernel.db import Database
from sift.slices.workbench.schema import initialize_workbench

pytestmark = pytest.mark.unit

_VALUES = {
    "viewer": "someone",
    "reveal": 0,
    "admin": 1,
    "unfiled": 0,
    "kind": None,
    "verb": None,
    "decisions": 0,
    "ledger": "ledger",
    "limit": 50,
    "offset": 0,
}
_COUNTED = "SCAN t USING COVERING INDEX ix_workbench_closings"


async def _plan(db: Database) -> list[str]:
    # On the writer: EXPLAIN on a pooled reader keeps the schema that reader last loaded.
    async with db.write() as connection:
        cursor = await connection.execute(
            "EXPLAIN QUERY PLAN " + _ADMIN_PAGE,  # nosemgrep: sift-no-string-built-sql
            _VALUES,
        )
        return [str(row[3]) for row in await cursor.fetchall()]


async def test_the_lines_are_counted_without_reading_their_rows(temp_db: Database) -> None:
    await temp_db.initialize_schema()

    assert _COUNTED in await _plan(temp_db)


async def test_a_history_from_version_twenty_three_gains_the_index(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await connection.execute("DROP INDEX ix_workbench_closings")
        await connection.execute(
            "CREATE INDEX ix_workbench_closings"
            " ON workbench_decisions(decided_at DESC, id DESC) WHERE closes = 1"
        )
        # A long record's measures, taken under the older index: the planner has none of the new.
        await connection.execute("ANALYZE")
        await connection.execute("DELETE FROM sqlite_stat1 WHERE tbl = 'workbench_decisions'")
        await connection.executemany(
            "INSERT INTO sqlite_stat1 (tbl, idx, stat) VALUES ('workbench_decisions', ?, ?)",
            [
                ("ix_workbench_fold", "1056910 1 1 1"),
                ("ix_workbench_closing_keys", "20027 1 1 1"),
                ("ix_workbench_closings", "20027 2 1"),
            ],
        )
        await connection.execute("ANALYZE sqlite_schema")
    assert _COUNTED not in await _plan(temp_db)

    async with temp_db.write() as connection:
        await initialize_workbench(connection, 23)

    assert _COUNTED in await _plan(temp_db)
