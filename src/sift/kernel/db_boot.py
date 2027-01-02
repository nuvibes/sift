# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from collections.abc import Callable, Coroutine, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from typing import TYPE_CHECKING, Any, cast

import aiosqlite

from sift.kernel.db_base import DatabaseError, Params, Row
from sift.kernel.db_damage import LibraryDamaged
from sift.kernel.db_schema import (
    _INVARIANTS,
    _LAST_IDS,
    SchemaComponent,
    _ordered_components,
    invariants_in_order,
    too_old_to_bring_forward,
)
from sift.kernel.db_statistics import (
    _ANALYSIS_LIMIT,
    _ANALYZE_ONE,
    _ANALYZE_WHAT_MOVED,
    STATISTICS_MIN_INTERVAL_SECONDS,
    analyze_tables,
    stale_tables,
    uncounted_tables,
)
from sift.kernel.db_two_texts import Choosing
from sift.kernel.db_upkeep import LogUpkeep
from sift.kernel.ids import go_on_after
from sift.kernel.log import get_logger, timing_hook

if TYPE_CHECKING:
    from sift.kernel.db import Database
    from sift.kernel.db_damage import CheckProgress
    from sift.kernel.db_readers import PointRead

log = get_logger(__name__)

_AFTER_BOOT: list[Callable[[Database], Coroutine[Any, Any, None]]] = []

_OWED: dict[Callable[..., Any], Callable[[Database], Coroutine[Any, Any, bool]]] = {}


_CHECKING_AFTER_UPDATE: set[Database] = set()


def checking_after_update() -> bool:
    return bool(_CHECKING_AFTER_UPDATE)


def check_after_update_progress() -> CheckProgress | None:
    return next((one.check_progress() for one in list(_CHECKING_AFTER_UPDATE)), None)


AFTER_BOOT_TASK = "db.after_boot"


def after_boot(
    work: Callable[[Database], Coroutine[Any, Any, None]],
    owed: Callable[[Database], Coroutine[Any, Any, bool]] | None = None,
) -> None:
    _AFTER_BOOT.append(work)
    if owed is not None:
        _OWED[work] = owed


async def _owed(database: Database, work: Callable[..., Any]) -> bool:
    check = _OWED.get(work)
    return check is None or await check(database)


# quirk: SQLite plans badly where one of two joined tables has fresh statistics and the other stale ones
ANALYSED_TOGETHER: tuple[tuple[str, ...], ...] = (("assets", "viewer_assets"),)

_BEGIN = "BEGIN IMMEDIATE"
_SCHEMA_COOKIE = "PRAGMA schema_version"
_RECORD_VERSION = (
    "INSERT INTO schema_version (component, version) VALUES (?, ?) "
    "ON CONFLICT(component) DO UPDATE SET version = excluded.version"
)

_TOLD_OF_PARTNERS = (
    "SELECT tbl, group_concat(idx || ':' || stat, '|') FROM"
    " (SELECT tbl, COALESCE(idx, '') AS idx, stat FROM sqlite_stat1 ORDER BY tbl, idx)"
    " WHERE tbl IN (SELECT value FROM json_each(?)) GROUP BY tbl"
)


async def _told_to_every_connection(connection: aiosqlite.Connection) -> None:
    # quirk: SQLite loads its statistics only as a connection parses the schema, which ANALYZE alone does not cause
    rows = await connection.execute_fetchall(_SCHEMA_COOKIE)
    cookie = int(next(iter(rows))[0])
    # nosemgrep: sift-no-string-built-sql
    await connection.execute(f"PRAGMA schema_version = {cookie + 1}")


async def _analyzed_for_all(connection: aiosqlite.Connection, tables: Sequence[str]) -> None:
    if not tables:
        return
    try:
        await analyze_tables(connection, tables)
        await _told_to_every_connection(connection)
    except sqlite3.OperationalError:
        log.exception("db.statistics_refresh_failed")


def _with_partners(stale: Sequence[str]) -> list[str]:
    tables = set(stale)
    for group in ANALYSED_TOGETHER:
        if tables & set(group):
            tables |= set(group)
    return sorted(tables)


async def _told_of_partners(connection: aiosqlite.Connection) -> dict[str, str]:
    named = json.dumps(sorted({table for group in ANALYSED_TOGETHER for table in group}))
    try:
        rows = await connection.execute_fetchall(_TOLD_OF_PARTNERS, (named,))
    except aiosqlite.OperationalError:
        return {}
    return {str(row[0]): str(row[1]) for row in rows}


def _partners_left(before: Mapping[str, str], after: Mapping[str, str]) -> list[str]:
    moved = {
        table for table in after.keys() | before.keys() if before.get(table) != after.get(table)
    }
    return [table for table in _with_partners(sorted(moved)) if table not in moved]


class SchemaAtStart(LogUpkeep):
    _writer: aiosqlite.Connection | None
    _statistics_at: float
    _point: Choosing | None
    _point_parsing: asyncio.Task[None] | None
    _after_boot: list[asyncio.Task[None]]
    _statistics_owed = False
    _answering = False

    if TYPE_CHECKING:

        def write(self) -> AbstractAsyncContextManager[aiosqlite.Connection]: ...

        def read(self) -> AbstractAsyncContextManager[aiosqlite.Connection]: ...

        async def checked(self) -> None: ...

        async def fetch_all(self, statement: str | PointRead, params: Params = ()) -> list[Row]: ...

        async def fetch_one(
            self, statement: str | PointRead, params: Params = ()
        ) -> Row | None: ...

        async def _parse_point_schema(self, point: sqlite3.Connection) -> None: ...

    async def refresh_statistics(
        self, *, reason: str, every_table: bool = False, force: bool = False
    ) -> bool:
        self._require_writer()
        now = time.monotonic()
        if not force and now - self._statistics_at < STATISTICS_MIN_INTERVAL_SECONDS:
            return False
        self._statistics_at = now
        started = time.perf_counter()
        stale: list[str] = []
        if not every_table:
            async with self.write() as connection:
                told = await _told_of_partners(connection)
                await connection.execute(_ANALYSIS_LIMIT)
                cursor = await connection.execute(_ANALYZE_WHAT_MOVED)
                await cursor.close()
                for table in _partners_left(told, await _told_of_partners(connection)):
                    # nosemgrep: sift-no-string-built-sql
                    await connection.execute(_ANALYZE_ONE.format(table=table))
        else:
            try:
                async with self.read() as connection:
                    stale = _with_partners(await stale_tables(connection))
                for table in stale:
                    async with self.write() as connection:
                        await connection.execute(_ANALYSIS_LIMIT)
                        # nosemgrep: sift-no-string-built-sql
                        await connection.execute(_ANALYZE_ONE.format(table=table))
                if stale:
                    async with self.write() as connection:
                        await _told_to_every_connection(connection)
            except Exception:
                log.exception("db.statistics_refresh_failed")
        log.info(
            "db.statistics_refreshed",
            reason=reason,
            every_table=every_table,
            stale=len(stale),
            duration_ms=round((time.perf_counter() - started) * 1000, 1),
        )
        return True

    async def refresh_owed_statistics(self) -> None:
        self._answering = True
        if not self._statistics_owed or self.damage.writing_stopped:
            return
        self._statistics_owed = False
        await self.refresh_statistics(reason="boot", every_table=True)

    async def initialize_schema(self) -> None:
        recorded = await self._versions_as_they_stand()
        refused = too_old_to_bring_forward(recorded)
        if refused is not None:
            raise DatabaseError(refused)
        await self._ids_after_the_last(recorded)

        due = [one for one in _ordered_components() if recorded.get(one.name, 0) != one.version]
        uncounted = await self._step(due, recorded) if due else None
        await self._settle_after_steps(uncounted)

    async def _ids_after_the_last(self, recorded: Mapping[str, int]) -> None:
        for name, statement in _LAST_IDS.items():
            if not recorded.get(name):
                continue
            try:
                row = await self.fetch_one(statement)
            except (sqlite3.DatabaseError, DatabaseError):
                log.warning("db.last_id_unread", component=name)
                continue
            go_on_after(None if row is None or row["last"] is None else str(row["last"]))

    async def _versions_as_they_stand(self) -> dict[str, int]:
        try:
            return await self._recorded_versions()
        except LibraryDamaged as damaged:
            try:
                rows = await self.fetch_all("SELECT component, version FROM schema_version")
            except sqlite3.OperationalError:
                raise damaged from None
            return {str(row["component"]): int(row["version"]) for row in rows}

    def check_progress(self) -> CheckProgress | None:
        return cast("Database", self)._check.progress()

    async def _step(self, due: Sequence[SchemaComponent], recorded: dict[str, int]) -> set[str]:
        database = cast("Database", self)
        _CHECKING_AFTER_UPDATE.add(database)
        try:
            await self.checked()
        finally:
            _CHECKING_AFTER_UPDATE.discard(database)
        applied: list[tuple[SchemaComponent, int]] = []
        async with self.write() as connection:
            uncounted = await uncounted_tables(connection)
            # quirk: Python's sqlite3 opens a transaction for row changes only, so a CREATE or DROP commits as it runs
            await connection.execute(_BEGIN)
            for component in due:
                on_disk = recorded.get(component.name, 0)
                if on_disk > component.version:
                    raise DatabaseError(
                        f"this database was last used by a newer version of Sift "
                        f"({component.name} schema {on_disk}, this build understands "
                        f"{component.version}). Upgrade Sift, or restore an older backup."
                    )
                with timing_hook(
                    "db.migrate", component=component.name, to_version=component.version
                ):
                    await component.initialize(connection, on_disk)
                    await connection.execute(_RECORD_VERSION, (component.name, component.version))
                applied.append((component, on_disk))
        for component, on_disk in applied:
            recorded[component.name] = component.version
            log.info(
                "db.schema.applied",
                component=component.name,
                from_version=on_disk,
                to_version=component.version,
            )
        return uncounted

    async def _settle_after_steps(self, uncounted: set[str] | None) -> None:
        try:
            for name in invariants_in_order():
                with timing_hook("db.invariant", component=name):
                    async with self.write() as connection:
                        await _INVARIANTS[name](connection)
            if uncounted is not None:
                async with self.write() as connection:
                    lost = await uncounted_tables(connection) - uncounted
                    await _analyzed_for_all(connection, _with_partners(sorted(lost)))
            if uncounted is not None and self._answering:
                await self.refresh_statistics(reason="boot", every_table=True)
            else:
                self._statistics_owed = True
        except LibraryDamaged:
            log.error("db.schema_skipped", reason="damaged")
        if self._point is not None and self._point_parsing is None:
            await self._parse_point_schema(self._point)
        if not self._after_boot and not self.damage.writing_stopped:
            database = cast("Database", self)
            due = [work for work in _AFTER_BOOT if await _owed(database, work)]
            self._after_boot = [
                asyncio.create_task(work(database), name=AFTER_BOOT_TASK) for work in due
            ]

    async def _recorded_versions(self) -> dict[str, int]:
        async with self.write() as connection:
            await connection.execute(
                "CREATE TABLE IF NOT EXISTS schema_version ("
                "  component TEXT PRIMARY KEY,"
                "  version   INTEGER NOT NULL"
                ")"
            )
            cursor = await connection.execute("SELECT component, version FROM schema_version")
            recorded = {
                str(row["component"]): int(row["version"]) for row in await cursor.fetchall()
            }
            await cursor.close()
        return recorded

    async def schema_version(self, component: str) -> int:
        row = await self.fetch_one(
            "SELECT version FROM schema_version WHERE component = ?", (component,)
        )
        return 0 if row is None else int(row["version"])
