# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import sqlite3
import time
from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any, cast

import aiosqlite

from sift.kernel.db_base import (
    DATABASE_FILENAME,
    IN_MARKER,
    PRAGMAS,
    Connection,
    DatabaseError,
    Initializer,
    IntegrityError,
    Params,
    Row,
    sole_row,
)
from sift.kernel.db_boot import ANALYSED_TOGETHER, SchemaAtStart, after_boot
from sift.kernel.db_capabilities import (
    SqliteCapabilities as SqliteCapabilities,
)
from sift.kernel.db_capabilities import (
    _extension_loading_available as _extension_loading_available,
)
from sift.kernel.db_capabilities import (
    _fts5_present as _fts5_present,
)
from sift.kernel.db_capabilities import (
    check_sqlite_capabilities as check_sqlite_capabilities,
)
from sift.kernel.db_capabilities import (
    probe_sqlite as probe_sqlite,
)
from sift.kernel.db_damage import (
    CHECK_LOOK_EVERY_SECONDS,
    DamageWatch,
    QuickCheck,
    check_cap,
    check_due,
    check_once,
    is_damage,
)
from sift.kernel.db_functions import register_on
from sift.kernel.db_held import HeldRead, read_held
from sift.kernel.db_hooks import (
    _AFTER_COMMIT as _AFTER_COMMIT,
)
from sift.kernel.db_hooks import (
    _BEFORE_COMMIT as _BEFORE_COMMIT,
)
from sift.kernel.db_hooks import (
    _IN_SWEEP as _IN_SWEEP,
)
from sift.kernel.db_hooks import (
    _IN_WRITE as _IN_WRITE,
)
from sift.kernel.db_hooks import (
    IN_MARKS_MOST as IN_MARKS_MOST,
)
from sift.kernel.db_hooks import (
    after_commit as after_commit,
)
from sift.kernel.db_hooks import (
    before_commit as before_commit,
)
from sift.kernel.db_hooks import (
    finish_before_commit as finish_before_commit,
)
from sift.kernel.db_hooks import (
    in_clause as in_clause,
)
from sift.kernel.db_inline_reads import InlinePointReads
from sift.kernel.db_judged import (
    _BUDGET,
    _ITER_CHUNK,
    _NAME_SAFE,
    _NAMES,
    _PLACEHOLDER_RUN,
    _STEP_CELLS,
    STEP_EVERY,
    _counting_cell,
    _judged,
    _JudgedWriter,
    _ran_on,
    _ran_out,
    _readable,
    _step_counter,
    statement_budget,
    statement_name,
)
from sift.kernel.db_library import (
    VERDICT_CURRENT,
    VERDICT_EMPTY,
    VERDICT_NEWER,
    VERDICT_OLDER,
    VERDICT_UNREADABLE,
    LibraryReport,
    LibraryVerdict,
    _read_only_uri,
    adopt_database,
    copy_database_aside,
    copy_library_aside,
    execute_blocking,
    fetch_blocking,
    inspect_database,
    inspect_library,
    library_database,
)
from sift.kernel.db_readers import (
    _BARE_AGGREGATE,
    _PLACEHOLDER,
    _POINT_READS,
    _PROBE_READS,
    _PROBE_STATEMENT,
    _PROBE_WARMUP_READS,
    _SCHEMA_COOKIE,
    _SQL_COMMENT,
    _TABLE_AFTER,
    _WRITES,
    LIBRARY_SIZED_TABLES,
    NAMES_KEPT,
    POINT_READ_LIMIT_SECONDS,
    SLOW_QUERY_FACTOR,
    SLOW_QUERY_FLOOR_MS,
    SLOW_QUERY_MS,
    STATEMENT_SETTLED_RUNS,
    STATEMENT_WINDOW,
    STATEMENTS_KEPT,
    PointRead,
    ReadPool,
    StatementBudget,
    StatementRun,
    _all_rows,
    _one_row,
    _parse_the_schema,
    _refuse_writes,
    is_whole_library_read,
    keep_readers_in_turn,
    point_read,
    registered_point_reads,
    time_a_point_read,
)
from sift.kernel.db_schema import (
    _EXTENSIONS,
    _INVARIANTS,
    _REGISTRY,
    STEPS_LAST_SHIPPED_IN,
    ExtensionLoader,
    Invariant,
    SchemaComponent,
    _ordered_components,
    add_schema_dependency,
    register_connection_extension,
    register_last_id,
    register_schema_initializer,
    register_schema_invariant,
    registered_components,
    registered_invariants,
    too_old_to_bring_forward,
)
from sift.kernel.db_statistics import (
    _ANALYSIS_LIMIT as _ANALYSIS_LIMIT,
)
from sift.kernel.db_statistics import (
    _ANALYZE_ONE as _ANALYZE_ONE,
)
from sift.kernel.db_statistics import (
    _ANALYZE_WHAT_MOVED as _ANALYZE_WHAT_MOVED,
)
from sift.kernel.db_statistics import (
    _ANY_ROW as _ANY_ROW,
)
from sift.kernel.db_statistics import (
    _HAS_STATISTICS as _HAS_STATISTICS,
)
from sift.kernel.db_statistics import (
    _HOLDS_A_ROW as _HOLDS_A_ROW,
)
from sift.kernel.db_statistics import (
    _PARTIAL as _PARTIAL,
)
from sift.kernel.db_statistics import (
    _PLAIN_NAME as _PLAIN_NAME,
)
from sift.kernel.db_statistics import (
    _ROWS_NOW as _ROWS_NOW,
)
from sift.kernel.db_statistics import (
    _STATISTICS_KEPT as _STATISTICS_KEPT,
)
from sift.kernel.db_statistics import (
    _TABLES as _TABLES,
)
from sift.kernel.db_statistics import (
    STALE_FACTOR as STALE_FACTOR,
)
from sift.kernel.db_statistics import (
    STATISTICS_INTERVAL_SECONDS as STATISTICS_INTERVAL_SECONDS,
)
from sift.kernel.db_statistics import (
    STATISTICS_MIN_INTERVAL_SECONDS as STATISTICS_MIN_INTERVAL_SECONDS,
)
from sift.kernel.db_statistics import (
    _statistics_kept as _statistics_kept,
)
from sift.kernel.db_statistics import (
    keep_the_statistics_current as keep_the_statistics_current,
)
from sift.kernel.db_statistics import (
    stale_tables as stale_tables,
)
from sift.kernel.db_two_texts import Choosing
from sift.kernel.db_upkeep import _INSIDE_A_WRITE
from sift.kernel.db_writer import (
    CHECKPOINT_INTERVAL_SECONDS,
    RECLAIM_WORTH_SAYING_BYTES,
    TIMED_WRITES,
    WRITE_HELD_BUDGET_MS,
    WRITE_HELD_SAY_SECONDS,
    WRITER_HELD_SECONDS,
    WriteTurn,
    _HeldSaid,
    _HoldsMinute,
    _log_bytes,
    _WaitsSaid,
    _writer_still_held,
    keep_the_log_folded,
)
from sift.kernel.foreground import screens_first
from sift.kernel.log import get_logger, job_cost, report_write_block

log = get_logger(__name__)

__all__ = [
    "ANALYSED_TOGETHER",
    "CHECKPOINT_INTERVAL_SECONDS",
    "DATABASE_FILENAME",
    "DEFAULT_READERS",
    "FIRST_OPEN_WAIT_SECONDS",
    "IN_MARKER",
    "IN_MARKS_MOST",
    "LIBRARY_SIZED_TABLES",
    "NAMES_KEPT",
    "POINT_READ_LIMIT_SECONDS",
    "PRAGMAS",
    "READER_HEADROOM",
    "RECLAIM_WORTH_SAYING_BYTES",
    "SLOW_QUERY_FACTOR",
    "SLOW_QUERY_FLOOR_MS",
    "SLOW_QUERY_MS",
    "STATEMENTS_KEPT",
    "STATEMENT_SETTLED_RUNS",
    "STATEMENT_WINDOW",
    "STATISTICS_INTERVAL_SECONDS",
    "STATISTICS_MIN_INTERVAL_SECONDS",
    "STEPS_LAST_SHIPPED_IN",
    "STEP_EVERY",
    "VERDICT_CURRENT",
    "VERDICT_EMPTY",
    "VERDICT_NEWER",
    "VERDICT_OLDER",
    "VERDICT_UNREADABLE",
    "_AFTER_COMMIT",
    "_ANALYZE_WHAT_MOVED",
    "_BARE_AGGREGATE",
    "_BUDGET",
    "_EXTENSIONS",
    "_INVARIANTS",
    "_IN_SWEEP",
    "_IN_WRITE",
    "_NAMES",
    "_NAME_SAFE",
    "_PLACEHOLDER",
    "_PLACEHOLDER_RUN",
    "_POINT_READS",
    "_PROBE_READS",
    "_PROBE_STATEMENT",
    "_PROBE_WARMUP_READS",
    "_REGISTRY",
    "_SCHEMA_COOKIE",
    "_SQL_COMMENT",
    "_TABLE_AFTER",
    "_WRITES",
    "Connection",
    "Database",
    "DatabaseError",
    "ExtensionLoader",
    "HeldRead",
    "Initializer",
    "IntegrityError",
    "Invariant",
    "LibraryReport",
    "LibraryVerdict",
    "Params",
    "PointRead",
    "Row",
    "SchemaComponent",
    "SqliteCapabilities",
    "StatementBudget",
    "StatementRun",
    "_all_rows",
    "_extension_loading_available",
    "_fts5_present",
    "_judged",
    "_log_bytes",
    "_one_row",
    "_ordered_components",
    "_parse_the_schema",
    "_read_only_uri",
    "_readable",
    "_refuse_writes",
    "add_schema_dependency",
    "adopt_database",
    "after_boot",
    "after_commit",
    "before_commit",
    "check_sqlite_capabilities",
    "copy_database_aside",
    "copy_library_aside",
    "execute_blocking",
    "fetch_blocking",
    "in_clause",
    "inspect_database",
    "inspect_library",
    "is_whole_library_read",
    "keep_the_log_folded",
    "keep_the_statistics_current",
    "library_database",
    "point_read",
    "probe_sqlite",
    "readers_for",
    "register_connection_extension",
    "register_last_id",
    "register_schema_initializer",
    "register_schema_invariant",
    "registered_components",
    "registered_invariants",
    "registered_point_reads",
    "sole_row",
    "statement_budget",
    "statement_name",
    "time_a_point_read",
    "too_old_to_bring_forward",
]
DEFAULT_READERS = 4

_CHECK_LET_GO_SECONDS = 10.0

READER_HEADROOM = 4

FIRST_OPEN_WAIT_SECONDS = 5.0
_FIRST_OPEN_PAUSE_SECONDS = 0.05
_FIRST_OPEN_PAUSE_MOST_SECONDS = 1.0
_DISK_ERROR = 10


def _gone_in_a_moment(error: sqlite3.Error) -> bool:
    code = getattr(error, "sqlite_errorcode", None)
    return isinstance(code, int) and code & 0xFF == _DISK_ERROR and not is_damage(error)


def readers_for(workers: int) -> int:
    return max(DEFAULT_READERS, workers + READER_HEADROOM)


class Database(ReadPool, InlinePointReads, SchemaAtStart):
    def __init__(self, path: Path, *, readers: int = DEFAULT_READERS) -> None:
        if readers < 1:
            raise ValueError("a database needs at least one read connection")
        self.path = path
        self._readers = readers
        self._writer: aiosqlite.Connection | None = None
        self._holds_said = _HeldSaid()
        self._holds_minute = _HoldsMinute()
        self._waits_said = _WaitsSaid()
        self._write_lock = WriteTurn()
        self._read_pool: asyncio.Queue[aiosqlite.Connection] = asyncio.Queue()
        self._opened = 0
        self._opening = asyncio.Lock()
        self._sweeper: aiosqlite.Connection | None = None
        self.damage = DamageWatch()
        self._check = QuickCheck(path)
        self._checking: asyncio.Task[None] | None = None
        self._first_check = asyncio.Event()
        self._last_wrote = time.monotonic()
        self._quiet: Callable[[], Coroutine[Any, Any, bool]] | None = None
        self._sweep_lock = asyncio.Lock()
        self._sweeping: str | None = None
        self._open_connections: list[aiosqlite.Connection] = []
        self._extensions: frozenset[str] = frozenset()
        self._point: Choosing | None = None
        self._point_thread: int | None = None
        self._point_read_seconds = float("inf")
        self._point_cookie: int | None = None
        self._point_parsing: asyncio.Task[None] | None = None
        self._statistics_at = float("-inf")
        self._after_boot: list[asyncio.Task[None]] = []
        self._held_until_close: set[asyncio.Task[None]] = set()
        self._closing = False

    @classmethod
    def for_data_dir(cls, data_dir: Path, *, readers: int = DEFAULT_READERS) -> Database:
        return cls(data_dir / DATABASE_FILENAME, readers=readers)

    async def connect(self, *, still_damaged: bool = False) -> None:
        if self._writer is not None:
            return

        self._closing = False
        keep_readers_in_turn()
        await asyncio.to_thread(self.path.parent.mkdir, parents=True, exist_ok=True)
        self._writer = await self._first_open()
        self._sweeper = await self._open()
        for _ in range(min(self._readers, DEFAULT_READERS)):
            self._read_pool.put_nowait(await self._open())
            self._opened += 1
        await self._decide_where_point_reads_run()
        if not (still_damaged and self.damage.writing_stopped):
            self.damage = DamageWatch()
        self._check = QuickCheck(self.path)
        self._first_check = asyncio.Event()
        self._checking = asyncio.create_task(self._keep_checking(), name="db.check")

        log.info(
            "db.open",
            path=str(self.path),
            readers=self._readers,
            point_reads="inline" if self._point is not None else "threaded",
            point_read_us=round(self._point_read_seconds * 1_000_000, 1),
        )

    @property
    def readers(self) -> int:
        return self._readers

    async def resize_readers(self, wanted: int) -> bool:
        if self._writer is None:
            raise DatabaseError("the database is not open: call connect() first")
        if wanted < 1:
            raise ValueError("a database needs at least one read connection")
        if wanted == self._readers:
            return False

        self._readers = wanted
        while self._opened > wanted:
            connection = await self._read_pool.get()
            self._opened -= 1
            await self._retire(connection)
        return True

    async def _retire(self, connection: aiosqlite.Connection) -> None:
        self._open_connections.remove(connection)
        _STEP_CELLS.pop(id(connection), None)
        await connection.close()

    @property
    def extensions(self) -> frozenset[str]:
        return self._extensions

    async def _first_open(self) -> aiosqlite.Connection:
        # quirk: Windows lets go of a killed process's files in its own time
        began = time.monotonic()
        pause = _FIRST_OPEN_PAUSE_SECONDS
        tries = 0
        while True:
            tries += 1
            try:
                connection = await self._open(writer=True)
            except sqlite3.Error as error:
                if not _gone_in_a_moment(error):
                    raise
                if time.monotonic() - began + pause > FIRST_OPEN_WAIT_SECONDS:
                    log.warning("db.open_gave_up", tries=tries, detail=str(error))
                    raise
                await asyncio.sleep(pause)
                pause = min(pause * 2, _FIRST_OPEN_PAUSE_MOST_SECONDS)
                continue
            if tries > 1:
                waited_ms = round((time.monotonic() - began) * 1000)
                log.warning("db.open_waited", tries=tries, waited_ms=waited_ms)
            return connection

    async def _open(self, *, writer: bool = False) -> aiosqlite.Connection:
        if writer:
            path = str(self.path)
            connection: aiosqlite.Connection = await _JudgedWriter(
                lambda: sqlite3.connect(path, factory=Choosing), _ITER_CHUNK
            )
        else:
            connection = await aiosqlite.connect(
                _read_only_uri(self.path), uri=True, factory=Choosing
            )
        try:
            await self._set_up(connection, writer=writer)
            if self._closing:
                raise DatabaseError("the database closed while a connection was being opened")
        except BaseException:
            # quirk: An aiosqlite connection dropped without a close keeps its thread, which holds the process open
            with suppress(Exception):
                await asyncio.shield(connection.close())
            raise
        self._open_connections.append(connection)
        return connection

    async def _set_up(self, connection: aiosqlite.Connection, *, writer: bool) -> None:
        cell = _counting_cell(connection)
        if cell is not None:
            await connection.set_progress_handler(_step_counter(cell), STEP_EVERY)
        connection.row_factory = aiosqlite.Row
        await register_on(connection)
        for pragma in PRAGMAS:
            await connection.execute(pragma)
        if writer:
            await connection.execute("PRAGMA temp_store=MEMORY")
            await connection.execute("PRAGMA wal_autocheckpoint=0")
        await connection.commit()
        await self._load_extensions(connection)

    async def _load_extensions(self, connection: aiosqlite.Connection) -> None:
        if not _EXTENSIONS:
            return

        try:
            await connection.enable_load_extension(True)
        except (AttributeError, sqlite3.Error) as failure:
            self._extensions = frozenset()
            log.warning("db.extensions_unavailable", detail=str(failure))
            return

        loaded: set[str] = set()
        try:
            for name, load in _EXTENSIONS.items():
                try:
                    await load(connection)
                except Exception as failure:
                    log.warning("db.extension_failed", extension=name, detail=str(failure))
                else:
                    loaded.add(name)
        finally:
            await connection.enable_load_extension(False)

        self._extensions = frozenset(loaded)

    def writer_is_held(self) -> bool:
        return self._write_lock.locked()

    def declare_quiet_hours(self, is_open: Callable[[], Coroutine[Any, Any, bool]]) -> None:
        self._quiet = is_open

    async def _quiet_now(self) -> bool | None:
        if self._quiet is None:
            return None
        try:
            return await self._quiet()
        except Exception:
            log.exception("db.check_quiet_unknown")
            return None

    async def _keep_checking(self) -> None:
        try:
            await self._check_now("open", cap=None)
        finally:
            self._first_check.set()
        last, put_off = time.monotonic(), 0
        while True:
            await asyncio.sleep(CHECK_LOOK_EVERY_SECONDS)
            now = time.monotonic()
            reason = check_due(
                since_last=now - last,
                idle_for=now - self._last_wrote,
                quiet=await self._quiet_now(),
            )
            if reason is None:
                continue
            if await self._check_now(reason, cap=check_cap(reason, put_off)):
                last, put_off = time.monotonic(), 0
            elif reason == "overdue":
                put_off += 1

    async def _check_now(self, reason: str, *, cap: int | None) -> bool:
        watching = None if cap is None else asyncio.create_task(self._give_way_past(cap))
        try:
            return await check_once(self._check, self.damage, reason=reason) is not None
        except Exception:
            log.exception("db.check_failed")
            return True
        finally:
            if watching is not None:
                watching.cancel()
                await asyncio.gather(watching, return_exceptions=True)

    async def _give_way_past(self, cap: int) -> None:
        while True:
            await asyncio.sleep(1.0)
            size = await asyncio.to_thread(_log_bytes, self.path)
            if size >= cap:
                log.info("db.check_gave_way", log_bytes=size)
                self._check.give_way()

    async def checked(self) -> None:
        await self._first_check.wait()

    @property
    def being_checked(self) -> bool:
        return self._checking is not None and not self._first_check.is_set()

    async def after_boot_settled(self) -> None:
        await asyncio.gather(*self._after_boot, return_exceptions=True)

    def stop_on_close(self, task: asyncio.Task[None]) -> None:
        self._held_until_close.add(task)
        task.add_done_callback(self._held_until_close.discard)

    async def left_behind(self) -> None:
        while self._held_until_close:
            await asyncio.wait(set(self._held_until_close))

    async def close(self) -> None:
        self._closing = True
        stopping = [*self._after_boot, *self._held_until_close]
        for task in stopping:
            task.cancel()
        await asyncio.gather(*stopping, return_exceptions=True)
        self._after_boot.clear()
        self._held_until_close.clear()
        self._holds_minute.say()
        self._check.stop()
        if self._checking is not None:
            self._checking.cancel()
            await asyncio.gather(self._checking, return_exceptions=True)
            self._checking = None
        await asyncio.to_thread(self._check.finished, _CHECK_LET_GO_SECONDS)
        writer = self._writer
        for connection in self._open_connections:
            if connection is not writer:
                _STEP_CELLS.pop(id(connection), None)
                await connection.close()
        if self._point_parsing is not None:
            await self._point_parsing
        if self._point is not None:
            _STEP_CELLS.pop(id(self._point), None)
            self._point.close()
            self._point = None
            self._point_thread = None
            self._point_cookie = None
        if writer is not None and writer in self._open_connections:
            if not self.damage.writing_stopped:
                with suppress(sqlite3.Error):
                    await self._checkpoint("TRUNCATE")
            _STEP_CELLS.pop(id(writer), None)
            await writer.close()
        self._open_connections.clear()
        self._writer = None
        self._sweeper = None
        self._read_pool = asyncio.Queue()
        self._opened = 0
        log.info("db.close", path=str(self.path))

    def _require_writer(self) -> aiosqlite.Connection:
        if self._writer is None:
            raise DatabaseError("the database is not open: call connect() first")
        return self._writer

    @asynccontextmanager
    async def write(self) -> AsyncIterator[aiosqlite.Connection]:
        connection = self._require_writer()
        if _IN_WRITE.get():
            raise DatabaseError(_INSIDE_A_WRITE)
        self.damage.refuse()
        pending: list[Callable[[], None]] = []
        await screens_first(False)
        asked = time.perf_counter()
        async with self._write_lock:
            self.damage.refuse()
            got = time.perf_counter()
            held = _IN_WRITE.set(True)
            carried = _AFTER_COMMIT.set(pending)
            counting = cast(_JudgedWriter, connection)
            counting.began_block()
            began = time.monotonic()
            still_held: list[asyncio.TimerHandle] = []
            still_held.append(
                asyncio.get_running_loop().call_later(
                    WRITER_HELD_SECONDS,
                    _writer_still_held,
                    counting,
                    began,
                    WRITER_HELD_SECONDS,
                    still_held,
                )
            )
            try:
                yield connection
                await finish_before_commit(connection, _BEFORE_COMMIT)
                await connection.commit()
            except BaseException as failure:
                self.damage.noticed(failure, source="write", statement=counting.last_statement)
                await connection.rollback()
                pending.clear()
                raise
            finally:
                still_held[0].cancel()
                _IN_WRITE.reset(held)
                _AFTER_COMMIT.reset(carried)
                held_ms = (time.monotonic() - began) * 1000
                timed = TIMED_WRITES.get()
                if timed is not None:
                    timed.add(held_ms)
                if held_ms >= WRITE_HELD_BUDGET_MS:
                    waited_ms = (got - asked) * 1000
                    self._holds_said.held(held_ms, counting, waited_ms, WRITE_HELD_SAY_SECONDS)
                    self._holds_minute.held(held_ms, counting)
                cost = job_cost()
                if cost is not None:
                    cost.wrote(asked, got, time.perf_counter())
                report_write_block(asked, got, time.perf_counter())
                self._waits_said.waited((got - asked) * 1000)
                self._last_wrote = time.monotonic()
        for work in pending:
            try:
                work()
            except Exception:
                log.exception("db.after_commit_failed")

    @asynccontextmanager
    async def sweep(self, what: str = "sweep") -> AsyncIterator[aiosqlite.Connection]:
        if self._sweeper is None:
            raise DatabaseError("the database is not open: call connect() first")
        if _IN_SWEEP.get():
            raise DatabaseError(
                "sweep() cannot be opened inside another sweep(): it would wait for a lane this "
                "task already holds and never return. One lane, one pass: read what the pass needs "
                "in this block, or close it and open another."
            )
        async with self._sweep_lock:
            held = _IN_SWEEP.set(True)
            self._sweeping = what
            try:
                yield self._sweeper
                await self._sweeper.commit()
            except BaseException as failure:
                self.damage.noticed(failure, source="sweep")
                await self._sweeper.rollback()
                raise
            finally:
                self._sweeping = None
                _IN_SWEEP.reset(held)

    @property
    def sweeping(self) -> str | None:
        return self._sweeping

    async def sweep_all(
        self, sql: str, params: Params = (), *, what: str = "sweep"
    ) -> list[aiosqlite.Row]:
        _refuse_writes(sql)
        with _judged("db.sweep", sql, sql, params) as timing:
            async with self.sweep(what) as connection:
                timing.acquired()
                _ran_on(timing, connection)
                rows = list(await connection.execute_fetchall(sql, params))
                timing.measured(rows=len(rows))
                return rows

    async def execute(self, sql: str, params: Params = ()) -> None:
        with _judged("db.write", sql, sql, params) as timing:
            async with self.write() as connection:
                timing.acquired()
                _ran_on(timing, connection)
                await aiosqlite.Connection.execute(connection, sql, params)
                _ran_out(timing)

    def _noticing[T](
        self,
        read: Callable[[sqlite3.Connection, str, Params], T],
        inline: sqlite3.Connection,
        sql: str,
        params: Params,
    ) -> T:
        try:
            return read(inline, sql, params)
        except sqlite3.Error as failure:
            self.damage.noticed(failure, source="read", statement=sql)
            raise

    async def fetch_all(self, statement: str | PointRead, params: Params = ()) -> list[Row]:
        await screens_first(_IN_WRITE.get())
        sql = statement.sql if isinstance(statement, PointRead) else statement
        _refuse_writes(sql)
        inline = self._inline(statement, params)
        with _judged("db.read", statement, sql, params) as timing:
            if inline is not None:
                _ran_on(timing, inline)
                rows = self._noticing(_all_rows, inline, sql, params)
                timing.measured(rows=len(rows))
                return rows
            async with self.read() as connection:
                timing.acquired()
                _ran_on(timing, connection)
                rows = list(await connection.execute_fetchall(sql, params))
                timing.measured(rows=len(rows))
                return rows

    async def fetch_held(self, held: HeldRead, params: Params) -> list[Row]:
        await screens_first(_IN_WRITE.get())
        sql = held.sql
        _refuse_writes(sql)
        _refuse_writes(held.read)
        with _judged("db.read", sql, sql, params) as timing:
            async with self.read() as connection:
                timing.acquired()
                _ran_on(timing, connection)
                run = connection._execute(read_held, connection._conn, held, params)  # type: ignore[no-untyped-call]
                rows = list(await run)
                timing.measured(rows=len(rows))
                return rows

    async def fetch_one(self, statement: str | PointRead, params: Params = ()) -> Row | None:
        await screens_first(_IN_WRITE.get())
        sql = statement.sql if isinstance(statement, PointRead) else statement
        _refuse_writes(sql)
        inline = self._inline(statement, params)
        with _judged("db.read", statement, sql, params) as timing:
            if inline is not None:
                _ran_on(timing, inline)
                return self._noticing(_one_row, inline, sql, params)
            async with self.read() as connection:
                timing.acquired()
                _ran_on(timing, connection)
                cursor = await connection.execute(sql, params)
                try:
                    return await cursor.fetchone()
                finally:
                    await cursor.close()
