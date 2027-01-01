# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from pathlib import Path

import pytest

import sift.main  # noqa: F401
from sift.kernel.db import Database

pytestmark = pytest.mark.gate

CEILING = 1_000
ROOM = CEILING // 2

REFUSES_UNTIL = (3, 55, 0)

_TRIGGERED = "SELECT DISTINCT tbl_name FROM sqlite_schema WHERE type = 'trigger' ORDER BY 1"
_VIEWS = "SELECT name FROM sqlite_schema WHERE type = 'view'"


def _writes(connection: sqlite3.Connection) -> list[str]:
    views = {str(row[0]) for row in connection.execute(_VIEWS)}
    made: list[str] = []
    for (table,) in connection.execute(_TRIGGERED).fetchall():
        made.append(f'INSERT INTO "{table}" DEFAULT VALUES')
        if table in views:
            continue
        made.append(f'DELETE FROM "{table}"')  # noqa: S608
        # nosemgrep: sift-no-string-built-sql
        columns = connection.execute(f'PRAGMA table_xinfo("{table}")').fetchall()
        made += [
            f'UPDATE "{table}" SET "{c[1]}" = NULL'  # noqa: S608
            for c in columns
            if c[6] == 0
        ]
    return made


def refused(connection: sqlite3.Connection, statements: list[str], limit: int) -> list[str]:
    connection.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, limit)
    found = []
    for statement in statements:
        try:
            # nosemgrep: sift-no-string-built-sql
            connection.execute("EXPLAIN " + statement)
        except sqlite3.Error as error:
            found.append(f"{statement}: {error}")
    return found


_OPENS = frozenset(
    {
        "OpenRead",
        "OpenWrite",
        "OpenEphemeral",
        "OpenAutoindex",
        "OpenPseudo",
        "OpenDup",
        "ReopenIdx",
        "SorterOpen",
        "VOpen",
    }
)


def most_cursors(connection: sqlite3.Connection, statement: str) -> int:
    # nosemgrep: sift-no-string-built-sql
    rows = connection.execute("EXPLAIN " + statement).fetchall()
    return 1 + max((int(row[2]) for row in rows if row[1] in _OPENS), default=-1)


async def _new_library(tmp_path: Path) -> Path:
    target = tmp_path / "new.sqlite3"
    database = Database(target)
    await database.connect()
    try:
        await database.initialize_schema()
    finally:
        await database.close()
    return target


async def test_every_write_a_trigger_sits_on_compiles_with_half_the_ceiling(
    tmp_path: Path,
) -> None:
    library = await _new_library(tmp_path)
    connection = sqlite3.connect(library, cached_statements=0)
    try:
        assert connection.getlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH) == CEILING
        statements = _writes(connection)
        assert len(statements) > 100, "the library has lost its triggers"
        found = refused(connection, statements, ROOM)
    finally:
        connection.close()
    assert not found, (
        f"SQLite {sqlite3.sqlite_version} will not compile these writes with "
        f"{ROOM} cursors to a program; at {CEILING} a library refuses them:\n  "
        + "\n  ".join(found)
    )


async def test_no_trigger_program_holds_as_many_cursors_as_the_ceiling(tmp_path: Path) -> None:
    library = await _new_library(tmp_path)
    connection = sqlite3.connect(library, cached_statements=0)
    over = []
    try:
        for statement in _writes(connection):
            try:
                held = most_cursors(connection, statement)
            except sqlite3.Error as error:
                over.append(f"{statement}: {error}")
                continue
            if held >= CEILING:
                over.append(f"{statement}: {held} cursors")
    finally:
        connection.close()
    assert not over, (
        f"a trigger program holding {CEILING} cursors is refused by SQLite 3.54; split its "
        "work into steps of their own:\n  " + "\n  ".join(over)
    )


def test_a_program_past_the_limit_is_refused_by_name() -> None:
    fire = "INSERT INTO fired DEFAULT VALUES"
    connection = sqlite3.connect(":memory:", cached_statements=0)
    try:
        connection.execute("CREATE TABLE t (x)")
        connection.execute("CREATE TABLE fired (x)")
        copy = "INSERT INTO t SELECT x FROM t WHERE x = NEW.x"
        reads = ";\n".join(copy for _ in range(ROOM // 3 + 1))
        heavy = (
            "CREATE TRIGGER heavy AFTER INSERT ON fired BEGIN\n"  # noqa: S608
            + reads
            + ";\nINSERT INTO t WITH one(x) AS (SELECT NEW.x) SELECT x FROM one;\nEND"
        )
        connection.execute(heavy)  # nosemgrep: sift-no-string-built-sql
        assert ROOM < most_cursors(connection, fire) < CEILING
        if sqlite3.sqlite_version_info < (3, 54, 0):
            pytest.skip(f"SQLite {sqlite3.sqlite_version} does not refuse a program by its cursors")
        found = refused(connection, [fire], ROOM)
    finally:
        connection.close()
    if sqlite3.sqlite_version_info < REFUSES_UNTIL:
        assert found == [f"{fire}: VIEWs and/or subqueries nested too deep"]
    else:
        assert found == []
