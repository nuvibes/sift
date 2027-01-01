# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sift.kernel.db import LIBRARY_SIZED_TABLES
from sift.kernel.db_functions import register

_SOURCE = re.compile(r"(?:\b(?:FROM|JOIN)\b|,)\s*([A-Za-z_][A-Za-z0-9_]*)\s*(\()?", re.IGNORECASE)
_ALIAS = re.compile(r"\s+(?:AS\s+)?([A-Za-z_][A-Za-z0-9_]*)\b", re.IGNORECASE)
_NOT_AN_ALIAS = frozenset(
    {"on", "where", "group", "order", "limit", "union", "left", "join", "inner", "cross", "using"}
)


_PLAN = "EXPLAIN QUERY PLAN "
_PROGRAM = "EXPLAIN "
_WANTED = re.compile(r"statement uses (\d+), and there are 0 supplied")


def _closing(sql: str, opened: int) -> int:
    depth = 1
    for at in range(opened, len(sql)):
        depth += {"(": 1, ")": -1}.get(sql[at], 0)
        if depth == 0:
            return at + 1
    return len(sql)


def _tables_by_alias(sql: str) -> dict[str, set[str]]:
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


def scanned(
    plan: list[str], sql: str, walked_from: set[str], *, counted: bool = False
) -> list[str]:
    tables = _tables_by_alias(sql)
    found: set[str] = set()
    for step in plan:
        indexes = " USING AUTOMATIC " in step
        walked = step.split()[1:] if indexes or step.startswith("SCAN ") else []
        if not walked or " VIRTUAL TABLE " in step:
            continue
        named = tables.get(walked[0].lower(), {walked[0].lower()})
        found |= (
            named & walked_from & (walked_from if indexes and counted else LIBRARY_SIZED_TABLES)
        )
    return sorted(found)


@contextmanager
def _planning(db_path: Path) -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    try:
        connection.execute("PRAGMA trusted_schema=OFF")
        connection.execute("PRAGMA foreign_keys=ON")
        register(connection)
        yield connection
    finally:
        connection.close()


def _explained(connection: sqlite3.Connection, asked: str, sql: str, params: Any) -> list[Any]:
    if sql.lstrip()[:6].upper() == "PRAGMA":
        return []
    try:
        return connection.execute(
            asked + sql,  # nosemgrep: sift-no-string-built-sql
            params,
        ).fetchall()
    except sqlite3.ProgrammingError as refused:
        wanted = _WANTED.search(str(refused))
        if params or wanted is None:
            return []
        return _explained(connection, asked, sql, (None,) * int(wanted.group(1)))
    except sqlite3.Error:
        return []


def _pages(connection: sqlite3.Connection) -> list[Any]:
    try:
        return connection.execute("SELECT rootpage, tbl_name FROM sqlite_schema").fetchall()
    except sqlite3.Error:
        return []


def walked_by(db_path: Path, asked: list[tuple[str, Any]]) -> list[list[str]]:
    with _planning(db_path) as connection:
        for sql, _params in asked:
            if sql.startswith("CREATE TEMP TABLE"):
                connection.execute(sql)
        pages = _pages(connection)
        found = []
        for sql, params in asked:
            plan = _explained(connection, _PLAN, sql, params)
            program = _explained(connection, _PROGRAM, sql, params)
            if not program and sql.lstrip()[:6].upper() != "PRAGMA":
                raise AssertionError(f"no plan is read of this statement: {sql}")
            steps = [str(row[3]) for row in plan]
            found.append(scanned(steps, sql, from_an_end(program, pages), counted=True))
    return found


def plan_of(db_path: Path, sql: str, params: Any) -> list[str]:
    with _planning(db_path) as connection:
        return [str(row[3]) for row in _explained(connection, _PLAN, sql, params)]


def rewound(db_path: Path, sql: str, params: Any) -> set[str]:
    with _planning(db_path) as connection:
        return from_an_end(_explained(connection, _PROGRAM, sql, params), _pages(connection))


def from_an_end(program: list[Any], pages: list[Any]) -> set[str]:
    starts = {int(page): str(table).lower() for page, table in pages}
    cursors: dict[int, set[str]] = {}
    for _at, op, cursor, page, *_rest in program:
        if op in ("OpenRead", "OpenWrite", "ReopenIdx") and page in starts:
            cursors.setdefault(cursor, set()).add(starts[page])
    ends = [cursors.get(row[2], set()) for row in program if row[1] in ("Rewind", "Last")]
    return set().union(*ends)
