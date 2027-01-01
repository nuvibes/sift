# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import re
from collections.abc import Sequence
from contextlib import suppress
from typing import TYPE_CHECKING

import aiosqlite

from sift.kernel.db_schema import register_schema_invariant
from sift.kernel.log import get_logger
from sift.kernel.sql_splice import splice

if TYPE_CHECKING:
    from sift.kernel.db import Database

log = get_logger(__name__)


STATISTICS_INTERVAL_SECONDS = 24 * 60 * 60.0

STATISTICS_MIN_INTERVAL_SECONDS = 60.0

_ANALYZE_WHAT_MOVED = "PRAGMA optimize"

_ANALYSIS_LIMIT = "PRAGMA analysis_limit=400"

STALE_FACTOR = 2

# quirk: SQLite counts two rows in an empty full-text index and then reads the whole table for each merge
_SEARCH_PAGES = (
    "SELECT name || '_data' FROM sqlite_master WHERE type = 'table'"
    " AND sql LIKE 'CREATE VIRTUAL TABLE%USING fts5%'"
)
_SEARCH_PAGES_COUNTED = splice(
    "SELECT 1 FROM sqlite_stat1 WHERE tbl IN ({{PAGES}}) LIMIT 1", PAGES=_SEARCH_PAGES
)
_FORGET_SEARCH_PAGES = splice(
    "DELETE FROM sqlite_stat1 WHERE tbl IN ({{PAGES}})", PAGES=_SEARCH_PAGES
)

_STATISTICS_KEPT = splice(
    "SELECT s.tbl, s.idx, s.stat, i.sql FROM sqlite_stat1 s"
    " JOIN sqlite_master t ON t.type = 'table' AND t.name = s.tbl"
    " LEFT JOIN sqlite_master i ON i.type = 'index' AND i.name = s.idx"
    " WHERE s.tbl NOT IN ({{PAGES}})",
    PAGES=_SEARCH_PAGES,
)
_HAS_STATISTICS = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'sqlite_stat1'"
_TABLES = splice(
    "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite%'"
    " AND sql NOT LIKE 'CREATE VIRTUAL TABLE%' AND name NOT IN ({{PAGES}})",
    PAGES=_SEARCH_PAGES,
)
_ANY_ROW = 'SELECT 1 FROM "{table}" LIMIT 1'
_INDEXES = "SELECT tbl_name, name FROM sqlite_master WHERE type = 'index' AND sql IS NOT NULL"
_INDEXES_COUNTED = "SELECT tbl, idx FROM sqlite_stat1 WHERE idx IS NOT NULL"
_ROWS_NOW = 'SELECT COUNT(*) FROM "{table}"'
_HOLDS_A_ROW = 'SELECT 1 FROM "{table}" WHERE {where} LIMIT 1'
_ANALYZE_ONE = 'ANALYZE "{table}"'
_SCHEMA_COOKIE = "PRAGMA schema_version"

_PARTIAL = re.compile(r"\bWHERE\b(.*)$", re.IGNORECASE | re.DOTALL)
_PLAIN_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


async def _statistics_kept(
    connection: aiosqlite.Connection,
) -> tuple[dict[str, int], dict[str, list[str]], set[str]]:
    told: dict[str, int] = {}
    hollow: dict[str, list[str]] = {}
    analyzed: set[str] = set()
    kept = await connection.execute_fetchall(_HAS_STATISTICS)
    for table, index, stat, ddl in (
        await connection.execute_fetchall(_STATISTICS_KEPT) if kept else ()
    ):
        analyzed.add(table)
        counted = str(stat).split(maxsplit=1)[0]
        if not _PLAIN_NAME.fullmatch(table) or not counted.isdecimal():
            continue
        partial = _PARTIAL.search(ddl) if ddl else None
        if partial is None:
            told[table] = max(told.get(table, 0), int(counted))
        elif counted == "0" and _PLAIN_NAME.fullmatch(index):
            # nosemgrep: sift-no-string-built-sql
            probe = _HOLDS_A_ROW.format(table=table, where=partial.group(1))
            hollow.setdefault(table, []).append(probe)
    return told, hollow, analyzed


async def stale_tables(connection: aiosqlite.Connection) -> list[str]:
    told, hollow, analyzed = await _statistics_kept(connection)
    stale = await _never_analyzed(connection, analyzed)
    for table in sorted(told.keys() | hollow.keys()):
        # nosemgrep: sift-no-string-built-sql
        rows = next(iter(await connection.execute_fetchall(_ROWS_NOW.format(table=table))))[0]
        was = told.get(table)
        if was is not None and max(was, rows, 1) >= STALE_FACTOR * max(min(was, rows), 1):
            stale.append(table)
            continue
        for probe in hollow.get(table, ()):
            if await connection.execute_fetchall(probe):
                stale.append(table)
                break
    stale += await _with_an_uncounted_index(connection, analyzed, set(stale))
    return sorted(stale)


async def _never_analyzed(connection: aiosqlite.Connection, analyzed: set[str]) -> list[str]:
    found = []
    for (table,) in await connection.execute_fetchall(_TABLES):
        if not _PLAIN_NAME.fullmatch(table) or table in analyzed:
            continue
        # nosemgrep: sift-no-string-built-sql
        if await connection.execute_fetchall(_ANY_ROW.format(table=table)):
            found.append(table)
    return found


async def forget_search_page_counts(connection: aiosqlite.Connection) -> None:
    if not await connection.execute_fetchall(_HAS_STATISTICS):
        return
    if await connection.execute_fetchall(_SEARCH_PAGES_COUNTED):
        await connection.execute(_FORGET_SEARCH_PAGES)
        ((cookie,),) = await connection.execute_fetchall(_SCHEMA_COOKIE)
        # nosemgrep: sift-no-string-built-sql
        await connection.execute(f"{_SCHEMA_COOKIE} = {int(cookie) + 1}")


register_schema_invariant("search_page_counts", forget_search_page_counts)


async def uncounted_tables(connection: aiosqlite.Connection) -> set[str]:
    _, _, analyzed = await _statistics_kept(connection)
    never = set(await _never_analyzed(connection, analyzed))
    return never | set(await _with_an_uncounted_index(connection, analyzed, never))


async def analyze_tables(connection: aiosqlite.Connection, tables: Sequence[str]) -> None:
    await connection.execute(_ANALYSIS_LIMIT)
    for table in tables:
        # nosemgrep: sift-no-string-built-sql
        await connection.execute(_ANALYZE_ONE.format(table=table))


async def _with_an_uncounted_index(
    connection: aiosqlite.Connection, analyzed: set[str], already: set[str]
) -> list[str]:
    if not analyzed:
        return []
    counted = {(row[0], row[1]) for row in await connection.execute_fetchall(_INDEXES_COUNTED)}
    found: list[str] = []
    for table, index in await connection.execute_fetchall(_INDEXES):
        if table not in analyzed or table in already or table in found:
            continue
        if (table, index) in counted or not _PLAIN_NAME.fullmatch(table):
            continue
        probe = _ANY_ROW.format(table=table)  # nosemgrep: sift-no-string-built-sql
        if await connection.execute_fetchall(probe):  # nosemgrep: sift-no-string-built-sql
            found.append(table)
    return found


async def keep_the_statistics_current(
    database: Database,
    stop: asyncio.Event,
    *,
    interval: float = STATISTICS_INTERVAL_SECONDS,
) -> None:
    while not stop.is_set():
        with suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=interval)
        if stop.is_set():
            return
        try:
            await database.refresh_statistics(reason="daily")
        except Exception:
            log.exception("db.statistics_refresh_failed")
