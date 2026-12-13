# SPDX-License-Identifier: AGPL-3.0-or-later
"""Deleting a User finds that User's rows of the history by an index, not by reading every row."""

from __future__ import annotations

import pytest

from sift.kernel.db import Database
from sift.slices.workbench.schema import initialize_workbench

pytestmark = pytest.mark.unit

_PLAN = "EXPLAIN QUERY PLAN DELETE FROM users WHERE id = ?"


async def _plan(db: Database) -> list[str]:
    # On the writer: EXPLAIN on a pooled reader keeps the schema that reader last loaded.
    async with db.write() as connection:
        cursor = await connection.execute(_PLAN, ("someone",))
        return [str(row[3]) for row in await cursor.fetchall()]


async def test_deleting_a_user_does_not_read_every_decision(temp_db: Database) -> None:
    await temp_db.initialize_schema()

    plan = await _plan(temp_db)

    assert "SCAN workbench_decisions" not in plan
    assert any("workbench_decisions USING COVERING INDEX ix_workbench_user" in p for p in plan)


async def test_a_history_from_version_twenty_gains_the_index(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await connection.execute("DROP INDEX ix_workbench_user")
    assert "SCAN workbench_decisions" in await _plan(temp_db)

    async with temp_db.write() as connection:
        await initialize_workbench(connection, 20)

    assert "SCAN workbench_decisions" not in await _plan(temp_db)
