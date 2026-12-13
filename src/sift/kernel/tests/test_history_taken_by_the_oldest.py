# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file is accounted for by the oldest standing receipt that names the thing on it, no other.

Two receipts can name one person on one file. A pane that draws only the newer one must still count
the file apart, because the older receipt is the one every tab folds it into.
"""

from __future__ import annotations

import json

import pytest

from sift.kernel.access import history_folds
from sift.kernel.db import Database
from sift.kernel.sql_splice import splice
from sift.slices.workbench.schema import initialize_workbench

pytestmark = pytest.mark.anyio

_READ = "{{TAKEN}} SELECT asset_id, object_id, receipt FROM taken ORDER BY receipt"
_TAKEN = (
    ("person", splice(_READ, TAKEN=history_folds.TAKEN_BY_A_NAMING)),
    ("tag", splice(_READ, TAKEN=history_folds.TAKEN_BY_A_TAGGING)),
    ("username", splice(_READ, TAKEN=history_folds.TAKEN_BY_A_FILING)),
)


async def _taken(temp_db: Database, statement: str, drawn: list[str]) -> list[tuple[str, str, str]]:
    return [
        (str(row[0]), str(row[1]), str(row[2]))
        for row in await temp_db.fetch_all(
            statement,
            {"drawn": json.dumps(drawn), "ledger": "ledger"},
        )
    ]


@pytest.mark.parametrize(("kind", "statement"), _TAKEN, ids=[kind for kind, _ in _TAKEN])
async def test_only_the_oldest_standing_receipt_takes_the_file(
    temp_db: Database, kind: str, statement: str
) -> None:
    await temp_db.initialize_schema()
    assert initialize_workbench is not None
    async with temp_db.write() as connection:
        for receipt, at, reversed_at in (
            ("undone", 1, 5),
            ("older", 2, None),
            ("newer", 3, None),
        ):
            await connection.execute(
                "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at,"
                " verb, object_kind, object_id, reversed_at)"
                " VALUES (?, 'q', '', '', '{}', ?, 'linked', ?, 'thing', ?)",
                (receipt, at, kind, reversed_at),
            )
            await connection.execute(
                "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id, name)"
                " VALUES (?, 'asset', 'file', '')",
                (receipt,),
            )

    assert await _taken(temp_db, statement, ["newer"]) == []
    assert await _taken(temp_db, statement, ["undone"]) == []
    assert await _taken(temp_db, statement, ["older", "newer"]) == [("file", "thing", "older")]


@pytest.mark.parametrize("kind", [kind for kind, _ in _TAKEN])
async def test_a_file_thread_folds_into_the_oldest_receipt_not_taken_back(
    temp_db: Database, kind: str
) -> None:
    """The file's own thread reads the same fold: a receipt taken back accounts for nothing, and
    the oldest standing one does."""
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        for receipt, at, reversed_at in (("undone", 1, 5), ("older", 2, None), ("newer", 3, None)):
            await connection.execute(
                "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at,"
                " verb, object_kind, object_id, reversed_at)"
                " VALUES (?, 'q', '', '', '{}', ?, 'linked', ?, 'thing', ?)",
                (receipt, at, kind, reversed_at),
            )
            await connection.execute(
                "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id, name)"
                " VALUES (?, 'asset', 'file', '')",
                (receipt,),
            )

    assert await history_folds.receipts_on_a_file(temp_db, "file") == {(kind, "thing"): "older"}
