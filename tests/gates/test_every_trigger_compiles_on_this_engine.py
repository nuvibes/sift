# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from collections.abc import Iterator
from pathlib import Path

import pytest

import sift.main
from sift.kernel.db import Database
from sift.kernel.sql_splice import splice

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


_TRIGGERS = "SELECT name, tbl_name, sql FROM sqlite_schema WHERE type = 'trigger' ORDER BY name"
_EVENT = re.compile(
    r"\b(BEFORE|AFTER|INSTEAD\s+OF)\s+(INSERT|DELETE|UPDATE)(?:\s+OF\s+(.*?))?\s+ON\b",
    re.I | re.S,
)
_TAKES_THE_FIRST = re.compile(
    r"\b(?:(?:INSERT|UPDATE)\s+OR\s+(?:IGNORE|REPLACE)|REPLACE)\s+(?:INTO\s+)?\"?(\w+)", re.I
)
_IGNORED_UPDATE = re.compile(r"\bUPDATE\s+OR\s+IGNORE\s+\"?(\w+)", re.I)


def _triggers(connection: sqlite3.Connection) -> Iterator[tuple[str, str, re.Match[str], str, str]]:
    for name, table, sql in connection.execute(_TRIGGERS).fetchall():
        head, body = re.split(r"\bBEGIN\b", str(sql), maxsplit=1)
        event = _EVENT.search(head)
        assert event is not None, f"{name} names no event this can read"
        yield str(name), str(table), event, head[event.end() :], body


def _keys(connection: sqlite3.Connection, table: str) -> set[str]:
    columns = "SELECT name FROM pragma_table_info(?) WHERE pk > 0"
    unique = (
        "SELECT c.name FROM pragma_index_list(?) AS i, pragma_index_info(i.name) AS c"
        ' WHERE i."unique" = 1'
    )
    return {str(row[0]) for sql in (columns, unique) for row in connection.execute(sql, (table,))}


def undone_by_an_ignored_row(connection: sqlite3.Connection, ignored: set[str]) -> list[str]:
    found = []
    for name, table, event, when, body in _triggers(connection):
        timing, verb, columns = event[1].upper(), event[2].upper(), event[3]
        if (
            timing != "BEFORE"
            or verb == "DELETE"
            or not re.search(r"\bDELETE\s+FROM\b", body, re.I)
        ):
            continue
        if re.search(rf'\bNOT\s+EXISTS\s*\(\s*SELECT\s+1\s+FROM\s+"?{table}"?\s', when, re.I):
            continue
        written = {one.strip(' "\n') for one in (columns or "").split(",")}
        by_its_own_columns = columns is None or bool(written & _keys(connection, table))
        if verb == "INSERT" or by_its_own_columns or table in ignored:
            found.append(name)
    return found


def breaks_under_a_key_action(connection: sqlite3.Connection) -> list[str]:
    acts = (
        "SELECT 1 FROM pragma_foreign_key_list(?) WHERE on_delete IN ('SET NULL', 'SET DEFAULT')"
        " OR on_update NOT IN ('NO ACTION', 'RESTRICT')"
    )
    found = []
    for name, table, event, _when, body in _triggers(connection):
        if event[2].upper() != "UPDATE" or not connection.execute(acts, (table,)).fetchone():
            continue
        for write in _TAKES_THE_FIRST.finditer(body):
            emptied = rf'\bDELETE\s+FROM\s+"?{write[1]}\b'
            if not re.search(emptied, body[: write.start()], re.I):
                found.append(f"{name}: {write[0]}")
    return found


async def test_no_trigger_counts_a_row_that_is_then_ignored(tmp_path: Path) -> None:
    ignored = {
        table
        for path in Path(sift.main.__file__).parent.rglob("*.py")
        if "tests" not in path.parts
        for table in _IGNORED_UPDATE.findall(path.read_text(encoding="utf-8"))
    }
    connection = sqlite3.connect(await _new_library(tmp_path))
    try:
        found = undone_by_an_ignored_row(connection, ignored)
    finally:
        connection.close()
    assert ignored, "no statement updates a table OR IGNORE, so this looks at too little"
    assert not found, (
        "SQLite fires a BEFORE trigger for a row it then ignores as a duplicate, and no AFTER "
        "trigger puts back what was taken off. Give each of these a WHEN that asks NOT EXISTS of "
        f"its own table for every key of the row: {found}"
    )


async def test_no_trigger_under_a_key_action_counts_on_or_ignore(tmp_path: Path) -> None:
    connection = sqlite3.connect(await _new_library(tmp_path))
    try:
        found = breaks_under_a_key_action(connection)
    finally:
        connection.close()
    assert not found, (
        "a trigger fired by ON DELETE SET NULL runs its OR IGNORE and OR REPLACE as ABORT, so the "
        "delete of the parent fails on the first duplicate. Write ON CONFLICT DO NOTHING or "
        f"ON CONFLICT DO UPDATE, which a key action leaves alone: {found}"
    )


_COUNTED = """
CREATE TABLE things (id TEXT PRIMARY KEY, name TEXT UNIQUE, size INTEGER);
CREATE TABLE owed (id TEXT PRIMARY KEY);
CREATE TRIGGER planted BEFORE {{EVENT}} ON things {{WHEN}} BEGIN DELETE FROM owed; END;
"""
_NOT_THERE = "WHEN NOT EXISTS (SELECT 1 FROM things WHERE id = NEW.id)"


@pytest.mark.parametrize(
    ("event", "when", "ignored", "found"),
    [
        ("INSERT", "", set(), ["planted"]),
        ("INSERT", "WHEN NEW.size > 0", set(), ["planted"]),
        ("INSERT", _NOT_THERE, set(), []),
        ("UPDATE", "", set(), ["planted"]),
        ("UPDATE OF name", "", set(), ["planted"]),
        ("UPDATE OF size", "", set(), []),
        ("UPDATE OF size", "", {"things"}, ["planted"]),
        ("DELETE", "", {"things"}, []),
    ],
)
def test_a_trigger_an_ignored_row_sets_off_is_found(
    event: str, when: str, ignored: set[str], found: list[str]
) -> None:
    connection = sqlite3.connect(":memory:")
    try:
        connection.executescript(splice(_COUNTED, EVENT=event, WHEN=when))
        assert undone_by_an_ignored_row(connection, ignored) == found
    finally:
        connection.close()


_PARENT_GOES = """
PRAGMA foreign_keys = ON;
CREATE TABLE parents (id INTEGER PRIMARY KEY);
CREATE TABLE things (id INTEGER PRIMARY KEY, kind TEXT, parent INTEGER REFERENCES parents(id)
  ON DELETE {{ACTION}});
CREATE TABLE owed (kind TEXT PRIMARY KEY);
CREATE TRIGGER planted AFTER UPDATE ON things BEGIN {{BODY}}; END;
INSERT INTO parents VALUES (1);
INSERT INTO things VALUES (1, 'a', 1), (2, 'a', 1);
"""


@pytest.mark.parametrize(
    ("action", "body", "breaks"),
    [
        ("SET NULL", "INSERT OR IGNORE INTO owed VALUES (NEW.kind)", True),
        ("SET NULL", "INSERT OR REPLACE INTO owed VALUES (NEW.kind)", True),
        ("SET NULL", "INSERT INTO owed VALUES (NEW.kind) ON CONFLICT DO NOTHING", False),
        ("SET NULL", "DELETE FROM owed; INSERT OR IGNORE INTO owed VALUES (NEW.kind)", False),
        ("CASCADE", "INSERT OR IGNORE INTO owed VALUES (NEW.kind)", False),
    ],
)
def test_a_trigger_found_is_one_the_engine_breaks_on(action: str, body: str, breaks: bool) -> None:
    connection = sqlite3.connect(":memory:")
    try:
        connection.executescript(splice(_PARENT_GOES, ACTION=action, BODY=body))
        assert bool(breaks_under_a_key_action(connection)) is breaks
        if breaks:
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute("DELETE FROM parents")
        else:
            connection.execute("DELETE FROM parents")
    finally:
        connection.close()
