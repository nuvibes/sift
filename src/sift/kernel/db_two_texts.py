# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
import sqlite3
from copy import copy
from functools import lru_cache
from typing import Any

OPENS, _OR, _CLOSES = "@<", "@|", "@>"
_PART = re.compile(r"@<(\w+)(?:=([:?]\w+))?@\|(.*?)@\|(.*?)@>", re.S)
_IS_BOUND = re.compile(r":\w+|\?\d+")
_READ_BEFORE = re.compile(r"@\[(\w+)@\|(.*?)@\]", re.S)
_WRITES = re.compile(r"\s*(?:INSERT|UPDATE|DELETE|REPLACE)\b", re.I)
NOT_EMPTY = "+owed"


def two_texts(table: str, empty: str, holding: str, reader: str | None = None) -> str:
    whose = "" if reader is None or not _IS_BOUND.fullmatch(reader) else f"={reader}"
    return f"{OPENS}{table}{whose}{_OR}{empty}{_OR}{holding}{_CLOSES}"


def read_before(name: str, sql: str) -> str:
    return f"@[{name}@|{sql}@]"


@lru_cache(maxsize=1024)
def _first(sql: str) -> tuple[tuple[str, str], ...]:
    found = dict.fromkeys((one[1], one[2]) for one in _READ_BEFORE.finditer(sql))
    if len({name for name, _ in found}) != len(found):
        raise RuntimeError("two reads before one statement share a name")
    return tuple(found)


@lru_cache(maxsize=1024)
def _both(sql: str) -> tuple[str, str, str]:
    tables = {found[1] for found in _PART.finditer(sql)}
    if len(tables) != 1:
        raise RuntimeError(f"one statement is chosen by one table, not {sorted(tables)}")
    return tables.pop(), _PART.sub(r"\3", sql), _READ_BEFORE.sub(r":\1", _PART.sub(r"\4", sql))


@lru_cache(maxsize=1024)
def _whose(sql: str) -> str | None:
    readers = {found[2] for found in _PART.finditer(sql)}
    return readers.pop() if len(readers) == 1 else None


def _question(table: str, whose: str | None) -> str:
    row = f"SELECT 1 FROM {table}" + ("" if whose is None else " WHERE user_id = ?")  # noqa: S608
    return f"SELECT EXISTS ({row}) UNION ALL SELECT 0"


def _ask(on: Choosing, sql: str, parameters: Any) -> sqlite3.Cursor | None:
    table, whose = _both(sql)[0], _whose(sql)
    reader: tuple[Any, ...] = ()
    if whose is not None:
        reader = (parameters[int(whose[1:]) - 1 if whose[0] == "?" else whose[1:]],)
    try:
        return _run(on, _question(table, whose), reader)
    except sqlite3.OperationalError as error:
        if f"no such table: {table}" not in str(error):
            raise
        return None


def is_not_empty(on: Choosing, sql: str, parameters: Any) -> bool:
    asked = _ask(on, sql, parameters) if OPENS in sql else None
    if asked is None:
        return False
    try:
        return bool(asked.fetchone()[0])
    finally:
        asked.close()


def texts_of(sql: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    if OPENS not in sql:
        return (sql,), ()
    table, empty, holding = _both(sql)
    first = tuple(asked for _name, asked in _first(sql))
    return (_question(table, _whose(sql)), empty), (*first, holding)


def with_it_empty(sql: str) -> str:
    return _both(sql)[1] if OPENS in sql else sql


def _run(on: Choosing, sql: str, parameters: Any) -> sqlite3.Cursor:
    return sqlite3.Connection.execute(on, sql, parameters)


class Choosing(sqlite3.Connection):
    was_not_empty = False

    def execute(self, sql: str, parameters: Any = (), /) -> sqlite3.Cursor:
        if OPENS not in sql:
            return super().execute(sql, parameters)
        _table, empty, holding = _both(sql)
        self.was_not_empty = False
        # quirk: SQLite never waits to write on a connection that holds a read open, whatever its busy timeout
        if _WRITES.match(empty) and self.isolation_level is not None and not self.in_transaction:
            super().execute("BEGIN IMMEDIATE")
        asked = _ask(self, sql, parameters)
        if asked is None:
            return _run(self, empty, parameters)
        try:
            self.was_not_empty = bool(asked.fetchone()[0])
            if not self.was_not_empty:
                return _run(self, empty, parameters)
            read = _first(sql)
            bound = copy(parameters) if read else parameters
            for name, first in read:
                bound[name] = _run(self, first, parameters).fetchone()[0]
            return _run(self, holding, bound)
        finally:
            asked.close()


def what_ran(connection: object, sql: str) -> tuple[str, str]:
    if OPENS not in sql:
        return sql, ""
    chosen = getattr(getattr(connection, "_conn", connection), "was_not_empty", False)
    return (_both(sql)[2], NOT_EMPTY) if chosen else (_both(sql)[1], "")
