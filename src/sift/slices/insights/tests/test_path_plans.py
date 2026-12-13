# SPDX-License-Identifier: AGPL-3.0-or-later
"""The decisions Get to know Sift asks about are found by a seek, never by walking an actor's past.

One admin can stand behind hundreds of thousands of decisions; a goal not reached yet would walk
every one of them on each read of the page.
"""

from __future__ import annotations

import pytest

from sift.kernel.db import Database
from sift.slices.insights import path
from sift.slices.workbench.schema import initialize_workbench

pytestmark = pytest.mark.anyio

_ASKED = (
    (path._FIRST_DECISION_ON, ("u1", "folders"), "ix_workbench_actor_queue"),
    (path._FIRST_ENRICHED, ("u1",), "ix_workbench_actor_verb"),
    (path._DECIDED_ON, ("u1", '["faces", "identified"]'), "ix_workbench_actor_queue"),
)


async def test_each_decision_goal_seeks_its_queue_or_verb(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await connection.execute(
            "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 2000) "
            "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at, verb, "
            "actor_id) SELECT 'd' || i, 'ledger', '', '', '{}', i, 'linked', 'u1' FROM n"
        )
        await connection.execute("ANALYZE")
        for statement, bound, index in _ASKED:
            plan = [
                str(row[3])
                for row in await connection.execute_fetchall(
                    # EXPLAIN takes a statement, not a value, so there is no placeholder for it.
                    "EXPLAIN QUERY PLAN " + statement,  # nosemgrep: sift-no-string-built-sql
                    bound,
                )
            ]
            assert any(index in step for step in plan), plan


async def test_a_ledger_before_20_gains_the_two_indexes_and_twice_is_once(
    temp_db: Database,
) -> None:
    await temp_db.initialize_schema()
    names = (
        "SELECT name FROM sqlite_master WHERE type = 'index' AND name LIKE 'ix_workbench_actor_%'"
    )
    async with temp_db.write() as connection:
        await connection.execute("DROP INDEX ix_workbench_actor_queue")
        await connection.execute("DROP INDEX ix_workbench_actor_verb")

        await initialize_workbench(connection, 19)
        await initialize_workbench(connection, 19)

        found = sorted(str(row[0]) for row in await connection.execute_fetchall(names))
    assert found == ["ix_workbench_actor_queue", "ix_workbench_actor_verb"]
