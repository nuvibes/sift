# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a thing's page asks of the record is read once, off the thing's own acts.

A Photo Set of several thousand files may have as many receipts naming it: read again for each of
its files, they grow with the square of the set. And read from the files, a Site's few acts cost
every act that names any file of the library.
"""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel

import pytest

import sift.slices.workbench.schema  # noqa: F401 (its tables)
from sift.kernel.access import history_hands, history_members
from sift.kernel.db import Database
from sift.kernel.sql_splice import splice

pytestmark = pytest.mark.anyio

_ADDITIONS = {
    "collection": history_members._SHELF_ADDITIONS,
    "photo_set": history_members._SET_ADDITIONS,
    "song": history_members._SONG_ADDITIONS,
}
_FILED = {
    "collection": "INSERT INTO collection_items (collection_id, asset_id, added_at)"
    " SELECT 'one', 'a' || i, i FROM n",
    "photo_set": "INSERT INTO photo_set_items (photo_set_id, asset_id, added_at)"
    " SELECT 'one', 'a' || i, i FROM n",
    "song": "INSERT INTO song_files (song_id, asset_id, added_at) SELECT 'one', 'a' || i, i FROM n",
}
_FILES = (
    "INSERT INTO assets (id, identity, media_type, size_bytes, original_filename, added_at)"
    " SELECT 'a' || i, 'a' || i, 'image', 1, '', 0 FROM n"
)
_SEEN = "INSERT INTO viewer_assets (user_id, asset_id, concealed) SELECT 'u1', 'a' || i, 0 FROM n"
_UP_TO = "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < :n) "


def _for_each(statement: str) -> str:
    """The statement, with a row of `n` for each number up to `:n`."""
    return splice("{{UP_TO}}{{STATEMENT}}", UP_TO=_UP_TO, STATEMENT=statement)


def _steps(connection: sqlite3.Connection, statement: str, bound: dict[str, object]) -> int:
    ticks = [0]

    def tick() -> int:
        ticks[0] += 1
        return 0

    connection.set_progress_handler(tick, 10)
    connection.execute(statement, bound).fetchall()
    connection.set_progress_handler(None, 0)
    return ticks[0] * 10


async def _library(database: Database, kind: str, own: int, others: int) -> sqlite3.Connection:
    """A thing of `own` files with a receipt each, and `others` acts on other things' files."""
    await database.initialize_schema()
    connection = sqlite3.connect(database.path)
    connection.execute("PRAGMA foreign_keys = OFF")
    acts = (
        "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at, verb,"
        " object_kind, object_id, actor_kind, actor_id)"
        " SELECT :mark || i, 'q', '', '', '{}', i, 'linked', :kind, :thing, 'user', 'u1' FROM n"
    )
    named = (
        "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id, name)"
        " SELECT :mark || i, 'asset', :mark || i, '' FROM n"
    )
    for mark, thing, n in (("a", "one", own), ("b", "another", others)):
        bound = {"mark": mark, "thing": thing, "n": n, "kind": kind}
        connection.execute(_for_each(acts), bound)
        connection.execute(_for_each(named), bound)
    connection.execute(_for_each(_FILES), {"n": own})
    connection.execute(_for_each(_SEEN), {"n": own})
    if kind in _FILED:
        connection.execute(_for_each(_FILED[kind]), {"n": own})
    connection.execute("ANALYZE")
    return connection


@pytest.mark.parametrize("kind", sorted(_ADDITIONS))
async def test_a_things_receipts_are_read_once_however_many_files_it_holds(
    temp_db: Database, tmp_path_factory: pytest.TempPathFactory, kind: str
) -> None:
    asked = {"subject": "one", "viewer": "u1", "reveal": 0}
    small = await _library(temp_db, kind, 500, 100)
    larger = Database(tmp_path_factory.mktemp("larger") / "sift.sqlite3")
    await larger.connect()
    try:
        large = await _library(larger, kind, 2_000, 100)
        assert _steps(large, _ADDITIONS[kind], asked) < 6 * _steps(small, _ADDITIONS[kind], asked)
        # Every file has its receipt, so none is told of twice.
        assert large.execute(_ADDITIONS[kind], asked).fetchall() == []
        large.close()
    finally:
        small.close()
        await larger.close()


@pytest.mark.parametrize(
    ("kind", "statement"),
    [("tag", history_hands._HANDS), ("site", history_hands._HANDS_ON_A_SITE)],
)
async def test_who_put_a_thing_on_files_costs_the_things_own_acts(
    temp_db: Database, kind: str, statement: str
) -> None:
    """Every act that names a file was read for a Site's one: 147 ms of its page at 80,000 files."""
    connection = await _library(temp_db, kind, 2, 5_000)
    try:
        asked: dict[str, object] = {"subject": "one", "kind": kind}
        if kind == "site":
            connection.execute(
                "INSERT INTO usernames (id, name, site_id, created_at) VALUES ('n1', 'n', 'one', 0)"
            )
            connection.execute(
                "UPDATE workbench_decisions SET object_kind = 'username', object_id = 'n1'"
                " WHERE id = 'a2'"
            )
        assert [row[2] for row in connection.execute(statement, asked)] == [2]
        assert _steps(connection, statement, asked) < 1_000
    finally:
        connection.close()
