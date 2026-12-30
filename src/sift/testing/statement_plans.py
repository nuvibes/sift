# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which library-sized tables a statement walks end to end, read off the plan SQLite chooses for
it with the values it bound."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sift.kernel.db import LIBRARY_SIZED_TABLES

#: A source in a FROM list: a table, or a table-valued function with its arguments.
_SOURCE = re.compile(r"(?:\b(?:FROM|JOIN)\b|,)\s*([A-Za-z_][A-Za-z0-9_]*)\s*(\()?", re.IGNORECASE)
_ALIAS = re.compile(r"\s+(?:AS\s+)?([A-Za-z_][A-Za-z0-9_]*)\b", re.IGNORECASE)
_NOT_AN_ALIAS = frozenset(
    {"on", "where", "group", "order", "limit", "union", "left", "join", "inner", "cross", "using"}
)


#: The two forms of EXPLAIN a statement is asked by: its plan's steps, and its program.
_PLAN = "EXPLAIN QUERY PLAN "
_PROGRAM = "EXPLAIN "


def _closing(sql: str, opened: int) -> int:
    """Just past the parenthesis that closes the one before `opened`."""
    depth = 1
    for at in range(opened, len(sql)):
        depth += {"(": 1, ")": -1}.get(sql[at], 0)
        if depth == 0:
            return at + 1
    return len(sql)


def _tables_by_alias(sql: str) -> dict[str, set[str]]:
    """Each alias with every source the statement names by it: one alias may name a table in one
    scope and a table-valued function in another."""
    tables: dict[str, set[str]] = {}
    for source in _SOURCE.finditer(sql):
        name = source.group(1).lower()
        if name in _NOT_AN_ALIAS:
            continue
        rest = _closing(sql, source.end()) if source.group(2) else source.end(1)
        alias = _ALIAS.match(sql, rest)
        named = alias.group(1).lower() if alias else name
        tables.setdefault(name if named in _NOT_AN_ALIAS else named, set()).add(name)
    return tables


def scanned(plan: list[str], sql: str, walked_from: set[str]) -> list[str]:
    """Which library-sized tables a plan walks end to end. A SEARCH is a seek, unless it builds an
    automatic index, which is a walk. A virtual table's walk is no table's. A plan names a step by
    its alias alone, which a list the statement built may share, so a table counts only where its
    program starts from an end of it (`rewound`)."""
    tables = _tables_by_alias(sql)
    found: set[str] = set()
    for step in plan:
        walks = step.startswith("SCAN ") or " USING AUTOMATIC " in step
        walked = step.split()[1:] if walks else []
        if not walked or " VIRTUAL TABLE " in step:
            continue
        named = tables.get(walked[0].lower(), {walked[0].lower()})
        found |= named & walked_from & LIBRARY_SIZED_TABLES
    return sorted(found)


@contextmanager
def _planning(db_path: Path) -> Iterator[sqlite3.Connection]:
    """A read-only connection to explain statements on. Opening one parses the whole schema, so a
    walk explains all of its statements on the same one. With foreign keys on, as the application
    has them: a delete then reads every table that points at its rows."""
    connection = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    try:
        connection.execute("PRAGMA trusted_schema=OFF")
        connection.execute("PRAGMA foreign_keys=ON")
        yield connection
    finally:
        connection.close()


def _explained(connection: sqlite3.Connection, asked: str, sql: str, params: Any) -> list[Any]:
    """What `asked` (one form of EXPLAIN) says of a statement with the values it bound. Nothing of
    a pragma: explaining one that sets a flag sets it, for every statement after."""
    if sql.lstrip()[:6].upper() == "PRAGMA":
        return []
    try:
        return connection.execute(
            asked + sql,  # nosemgrep: sift-no-string-built-sql
            params,
        ).fetchall()
    except sqlite3.Error:
        return []


def _pages(connection: sqlite3.Connection) -> list[Any]:
    """Each page a table or its index starts at, with the table's name."""
    try:
        return connection.execute("SELECT rootpage, tbl_name FROM sqlite_schema").fetchall()
    except sqlite3.Error:
        return []


def walked_by(db_path: Path, asked: list[tuple[str, Any]]) -> list[list[str]]:
    """The library-sized tables each statement reads end to end with the values it bound, in the
    order asked."""
    with _planning(db_path) as connection:
        pages = _pages(connection)
        found = []
        for sql, params in asked:
            plan = _explained(connection, _PLAN, sql, params)
            program = _explained(connection, _PROGRAM, sql, params)
            steps = [str(row[3]) for row in plan]
            found.append(scanned(steps, sql, from_an_end(program, pages)))
    return found


def plan_of(db_path: Path, sql: str, params: Any) -> list[str]:
    """The plan SQLite chooses for this statement with the values it bound."""
    with _planning(db_path) as connection:
        return [str(row[3]) for row in _explained(connection, _PLAN, sql, params)]


def rewound(db_path: Path, sql: str, params: Any) -> set[str]:
    """The tables this statement's program starts from an end of, themselves or by an index."""
    with _planning(db_path) as connection:
        return from_an_end(_explained(connection, _PROGRAM, sql, params), _pages(connection))


def from_an_end(program: list[Any], pages: list[Any]) -> set[str]:
    """The same, of a program and the page each table or index of its library starts at."""
    starts = {int(page): str(table).lower() for page, table in pages}
    cursors: dict[int, set[str]] = {}
    for _at, op, cursor, page, *_rest in program:
        if op in ("OpenRead", "OpenWrite", "ReopenIdx") and page in starts:
            cursors.setdefault(cursor, set()).add(starts[page])
    ends = [cursors.get(row[2], set()) for row in program if row[1] in ("Rewind", "Last")]
    return set().union(*ends)
