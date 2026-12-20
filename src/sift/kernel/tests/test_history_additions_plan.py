# SPDX-License-Identifier: AGPL-3.0-or-later
"""A thing's unrecorded additions are checked file by file, never by walking the thing's receipts.

A Photo Set of several thousand files has as many receipts naming it; a check that walks them once
for each of its files grows with the square of the set. The library seeded here is the usual one:
most things have a receipt or two and a file has many, which is what tempts the planner.
"""

from __future__ import annotations

import pytest

from sift.kernel.access import history_members
from sift.kernel.db import Database
from sift.slices.workbench.schema import initialize_workbench

pytestmark = pytest.mark.anyio

_ASKED = (
    ("collection", history_members._SHELF_ADDITIONS),
    ("photo_set", history_members._SET_ADDITIONS),
    ("song", history_members._SONG_ADDITIONS),
)


@pytest.mark.parametrize(("kind", "statement"), _ASKED, ids=[kind for kind, _ in _ASKED])
async def test_each_file_s_receipts_are_sought_by_the_file(
    temp_db: Database, kind: str, statement: str
) -> None:
    await temp_db.initialize_schema()
    assert initialize_workbench is not None
    async with temp_db.write() as connection:
        await connection.execute(
            "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 3000) "
            "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at, verb, "
            "object_kind, object_id) "
            "SELECT 'd' || i, 'q', '', '', '{}', i, 'linked', ?, 'thing' || i FROM n",
            (kind,),
        )
        await connection.execute(
            "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id, name) "
            "SELECT id, 'asset', 'a' || (decided_at % 30), '' FROM workbench_decisions"
        )
        await connection.execute("ANALYZE")
        plan = [
            str(row[3])
            for row in await connection.execute_fetchall(
                # EXPLAIN takes a statement, not a value, so there is no placeholder for it.
                "EXPLAIN QUERY PLAN " + statement,  # nosemgrep: sift-no-string-built-sql
                {"subject": "one", "viewer": "u1", "reveal": 0},
            )
        ]
    assert any("ix_workbench_subject" in step for step in plan), plan
    assert not any("ix_workbench_object" in step for step in plan), plan
