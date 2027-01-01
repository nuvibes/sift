# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import re
import sqlite3
import statistics
import sys
import time
from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import aiosqlite

from sift.kernel.db_base import PRAGMAS, DatabaseError, Params, Row
from sift.kernel.db_damage import DamageWatch
from sift.kernel.db_library import _read_only_uri
from sift.kernel.log import get_logger

log = get_logger(__name__)

SLOW_QUERY_MS = 100.0

STATEMENT_SETTLED_RUNS = 20

STATEMENT_WINDOW = 64

SLOW_QUERY_FACTOR = 8.0

SLOW_QUERY_FLOOR_MS = 50.0

STATEMENTS_KEPT = 1024

NAMES_KEPT = 4096

_WRITES = ("insert", "update", "delete", "replace", "create", "drop", "alter", "vacuum")


LIBRARY_SIZED_TABLES = frozenset(
    {
        "assets",
        "asset_locations",
        "folders",
        "derivatives",
        "face_tracks",
        "face_detections",
        "face_scans",
        "face_confirmations",
        "face_rejections",
        "face_rejected",
        "semantic_frames",
        "asset_tags",
        "asset_people",
        "collection_items",
        "asset_usernames",
        "photo_set_items",
        "song_files",
        "viewer_assets",
        "folder_ancestry",
        "workbench_decision_subjects",
        "similar_prints",
        "dedup_pair_changes",
    }
)

_SQL_COMMENT = re.compile(r"--[^\n]*|/\*.*?\*/", re.DOTALL)

_TABLE_AFTER = re.compile(
    r"\b(?:FROM|JOIN)\s+(?:[A-Za-z_][A-Za-z0-9_]*\.)?([A-Za-z_][A-Za-z0-9_]*)", re.IGNORECASE
)

_PLACEHOLDER = re.compile(r"\?|:[A-Za-z_][A-Za-z0-9_]*")

_BARE_AGGREGATE = re.compile(r"\ASELECT\s+(?:COUNT|MAX|MIN|SUM|AVG|TOTAL)\s*\(", re.IGNORECASE)


def is_whole_library_read(sql: str) -> bool:
    text = _SQL_COMMENT.sub(" ", sql).strip()
    if not text.upper().startswith(("SELECT", "WITH")):
        return False
    if _PLACEHOLDER.search(text):
        return False
    if re.search(r"\bLIMIT\b", text, re.IGNORECASE):
        return False
    if _BARE_AGGREGATE.match(text) and not re.search(r"\bGROUP\s+BY\b", text, re.IGNORECASE):
        return False
    return any(table.lower() in LIBRARY_SIZED_TABLES for table in _TABLE_AFTER.findall(text))


@dataclass(frozen=True)
class PointRead:
    name: str
    sql: str


_POINT_READS: dict[str, PointRead] = {}


def point_read(name: str, sql: str) -> PointRead:
    if name in _POINT_READS:
        raise ValueError(f"point read {name!r} is registered twice")
    text = _SQL_COMMENT.sub(" ", sql)
    if not _PLACEHOLDER.search(text) and any(
        table.lower() in LIBRARY_SIZED_TABLES for table in _TABLE_AFTER.findall(text)
    ):
        raise ValueError(
            f"point read {name!r} binds no value over a library-sized table: a statement that "
            "asks about one subject binds it, and one that binds nothing reads the whole table"
        )
    registered = PointRead(name, sql)
    _POINT_READS[name] = registered
    return registered


def registered_point_reads() -> dict[str, PointRead]:
    return dict(_POINT_READS)


@dataclass(frozen=True)
class StatementRun:
    stage: str
    name: str
    steps: int
    sql: str
    params: Params


class StatementBudget:
    def __init__(
        self,
        *,
        window: int = STATEMENT_WINDOW,
        settled: int = STATEMENT_SETTLED_RUNS,
        factor: float = SLOW_QUERY_FACTOR,
        floor_ms: float = SLOW_QUERY_FLOOR_MS,
        unsettled_ms: float = SLOW_QUERY_MS,
        keep: int = STATEMENTS_KEPT,
    ) -> None:
        self._window = window
        self._settled = settled
        self._factor = factor
        self._floor_ms = floor_ms
        self._unsettled_ms = unsettled_ms
        self._keep = keep
        self._runs: dict[str, deque[float]] = {}
        self.heard: list[StatementRun] | None = None

    def threshold_ms(self, name: str) -> float:
        runs = self._runs.get(name)
        if runs is None or len(runs) < self._settled:
            return self._unsettled_ms
        return max(self._floor_ms, statistics.median(runs) * self._factor)

    def observed(self, name: str, ran_ms: float, run: StatementRun | None = None) -> None:
        if run is not None and self.heard is not None:
            self.heard.append(run)
        runs = self._runs.get(name)
        if runs is None:
            if len(self._runs) >= self._keep:
                return
            runs = self._runs[name] = deque(maxlen=self._window)
        runs.append(ran_ms)

    def watching(self) -> int:
        return sum(1 for runs in self._runs.values() if len(runs) >= self._settled)

    def forget(self) -> None:
        self._runs.clear()


POINT_READ_LIMIT_SECONDS = 50e-6

_PROBE_STATEMENT = "SELECT count(*) FROM sqlite_schema"

_PROBE_WARMUP_READS = 20
_PROBE_READS = 100


def time_a_point_read(database_path: Path) -> float:
    try:
        connection = sqlite3.connect(_read_only_uri(database_path), uri=True)
        connection.execute("PRAGMA trusted_schema=OFF")
    except sqlite3.Error:
        return float("inf")
    try:
        # quirk: SQLite refuses to set the journal mode on a read-only connection
        for pragma in PRAGMAS:
            if "journal_mode" not in pragma:
                connection.execute(pragma)
        for _ in range(_PROBE_WARMUP_READS):
            connection.execute(_PROBE_STATEMENT).fetchall()
        timings: list[float] = []
        for _ in range(_PROBE_READS):
            started = time.perf_counter()
            connection.execute(_PROBE_STATEMENT).fetchall()
            timings.append(time.perf_counter() - started)
    except sqlite3.Error:
        return float("inf")
    finally:
        connection.close()
    timings.sort()
    return timings[len(timings) // 2]


# quirk: On Windows a wait of one millisecond or more lasts a whole timer tick
READER_SWITCH_SECONDS = 0.0005


def keep_readers_in_turn() -> None:
    if sys.getswitchinterval() > READER_SWITCH_SECONDS:
        sys.setswitchinterval(READER_SWITCH_SECONDS)


_SCHEMA_COOKIE = "PRAGMA schema_version"


def _parse_the_schema(connection: sqlite3.Connection) -> int:
    # quirk: SQLite parses the schema at a connection's first real read, not for PRAGMA schema_version
    cookie = int(connection.execute(_SCHEMA_COOKIE).fetchone()[0])
    connection.execute(_PROBE_STATEMENT).fetchall()
    return cookie


def _one_row(connection: sqlite3.Connection, sql: str, params: Params) -> sqlite3.Row | None:
    cursor = connection.execute(sql, params)
    try:
        row: Row | None = cursor.fetchone()
        return row
    finally:
        cursor.close()


def _all_rows(connection: sqlite3.Connection, sql: str, params: Params) -> list[sqlite3.Row]:
    cursor = connection.execute(sql, params)
    try:
        return list(cursor.fetchall())
    finally:
        cursor.close()


# quirk: SQLite's interrupt stops only a statement already under way
_STOP_AGAIN_SECONDS = 0.01


async def read_stopped(connection: aiosqlite.Connection) -> bool:
    idle = asyncio.ensure_future(connection._execute(lambda: None))  # type: ignore[no-untyped-call]
    while not idle.done():
        connection._conn.interrupt()
        await asyncio.wait({idle}, timeout=_STOP_AGAIN_SECONDS)
    idle.result()
    if connection.in_transaction:
        await connection.rollback()
    try:
        await connection.execute_fetchall(_PROBE_STATEMENT)
    except sqlite3.OperationalError:
        return False
    return True


class ReadPool:
    damage: DamageWatch
    _writer: aiosqlite.Connection | None
    _readers: int
    _opened: int
    _opening: asyncio.Lock
    _read_pool: asyncio.Queue[aiosqlite.Connection]

    if TYPE_CHECKING:

        async def _open(self, *, writer: bool = False) -> aiosqlite.Connection: ...

        async def _retire(self, connection: aiosqlite.Connection) -> None: ...

        def stop_on_close(self, task: asyncio.Task[None]) -> None: ...

    async def _borrow(self) -> aiosqlite.Connection:
        if not self._read_pool.empty() or self._opened >= self._readers:
            return await self._read_pool.get()
        async with self._opening:
            if self._read_pool.empty() and self._opened < self._readers:
                self._opened += 1
                try:
                    return await self._open()
                except BaseException:
                    self._opened -= 1
                    raise
        return await self._read_pool.get()

    @asynccontextmanager
    async def read(self) -> AsyncIterator[aiosqlite.Connection]:
        if self._writer is None:
            raise DatabaseError("the database is not open: call connect() first")
        connection = await self._borrow()
        try:
            yield connection
        except asyncio.CancelledError:
            stopping = asyncio.create_task(self._take_back(connection), name="db.read_stopped")
            self.stop_on_close(stopping)
            await asyncio.shield(stopping)
            raise
        except BaseException as failure:
            self._read_pool.put_nowait(connection)
            self.damage.noticed(failure, source="read")
            raise
        self._read_pool.put_nowait(connection)

    async def _take_back(self, connection: aiosqlite.Connection) -> None:
        given_back = connection
        try:
            if not await read_stopped(connection):
                given_back = await self._open()
                await self._retire(connection)
        except (sqlite3.Error, ValueError, DatabaseError) as failure:
            log.info("db.read_not_stopped", detail=type(failure).__name__)
        finally:
            self._read_pool.put_nowait(given_back)


def _refuse_writes(sql: str) -> None:
    head = sql.lstrip().lstrip("(").split(None, 1)
    if head and head[0].lower() in _WRITES:
        raise DatabaseError(
            f"{head[0].upper()} cannot go through a read connection. Use write() or execute(). "
            "A write on a borrowed reader collides with the writer and reports a locked database."
        )
