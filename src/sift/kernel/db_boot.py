# SPDX-License-Identifier: AGPL-3.0-or-later
"""The start of a library: every component's schema brought forward, the planner's statistics kept
current, and the work that runs behind start-up. Mixed into `Database`."""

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

#: Work a component runs once the schema is up, behind start-up rather than in it: a fill too long
#: for a boot, done in short writes. Each is handed the database and stopped when it closes.
_AFTER_BOOT: list[Callable[[Database], Coroutine[Any, Any, None]]] = []

#: Whether a piece of that work has anything to do, asked by the start itself before it says it is
#: up: work with nothing owed never starts, so no pass behind the start reads the schema.
_OWED: dict[Callable[..., Any], Callable[[Database], Coroutine[Any, Any, bool]]] = {}


#: Set while a start waits on the file check before it brings the schema forward after an update.
_CHECKING_AFTER_UPDATE: set[Database] = set()


def checking_after_update() -> bool:
    """Whether a start is checking its library before an update's steps, for the start screen."""
    return bool(_CHECKING_AFTER_UPDATE)


def check_after_update_progress() -> CheckProgress | None:
    """How far that check is, or None where none is reading."""
    return next((one.check_progress() for one in list(_CHECKING_AFTER_UPDATE)), None)


def after_boot(
    work: Callable[[Database], Coroutine[Any, Any, None]],
    owed: Callable[[Database], Coroutine[Any, Any, bool]] | None = None,
) -> None:
    """Run `work` in the background once every component's schema is up, and only where `owed`,
    asked during the start, says there is something to do."""
    _AFTER_BOOT.append(work)
    if owed is not None:
        _OWED[work] = owed


async def _owed(database: Database, work: Callable[..., Any]) -> bool:
    check = _OWED.get(work)
    return check is None or await check(database)


#: Tables one statement joins row for row, analysed together: `assets` counted afresh beside a
#: stale `viewer_assets` makes the planner build a Bloom filter over every row the viewer may see
#: to read a page of sixty.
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
    """Move the schema cookie, so every other connection reads the schema again and the new counts
    with it. A connection loads `sqlite_stat1` only as it parses the schema, and an ANALYZE where
    the table already exists leaves the cookie as it was: without this, a connection that read
    before the refresh would plan by the old counts for as long as it stays open."""
    rows = await connection.execute_fetchall(_SCHEMA_COOKIE)
    cookie = int(next(iter(rows))[0])
    # nosemgrep: sift-no-string-built-sql (an integer read from the file itself)
    await connection.execute(f"PRAGMA schema_version = {cookie + 1}")


async def _analyzed_for_all(connection: aiosqlite.Connection, tables: Sequence[str]) -> None:
    """Analyze these tables and have every connection read the new counts."""
    if not tables:
        return
    try:
        await analyze_tables(connection, tables)
        await _told_to_every_connection(connection)
    except sqlite3.OperationalError:
        # Housekeeping does not get to stop a boot.
        log.exception("db.statistics_refresh_failed")


def _with_partners(stale: Sequence[str]) -> list[str]:
    """`stale` with every table analysed together with one of them."""
    tables = set(stale)
    for group in ANALYSED_TOGETHER:
        if tables & set(group):
            tables |= set(group)
    return sorted(tables)


async def _told_of_partners(connection: aiosqlite.Connection) -> dict[str, str]:
    """What the statistics say of each table analysed together with another, by table."""
    named = json.dumps(sorted({table for group in ANALYSED_TOGETHER for table in group}))
    try:
        rows = await connection.execute_fetchall(_TOLD_OF_PARTNERS, (named,))
    except aiosqlite.OperationalError:
        # No statistics written yet: nothing is told of any table.
        return {}
    return {str(row[0]): str(row[1]) for row in rows}


def _partners_left(before: Mapping[str, str], after: Mapping[str, str]) -> list[str]:
    """The tables to analyse because a partner's statistics moved and theirs did not."""
    moved = {
        table for table in after.keys() | before.keys() if before.get(table) != after.get(table)
    }
    return [table for table in _with_partners(sorted(moved)) if table not in moved]


class SchemaAtStart(LogUpkeep):
    """Mixed into `Database`: the schema steps, the statistics and the work behind start-up."""

    _writer: aiosqlite.Connection | None
    _statistics_at: float
    _point: Choosing | None
    _point_parsing: asyncio.Task[None] | None
    _after_boot: list[asyncio.Task[None]]
    #: Whether this start's statistics refresh waits for `refresh_owed_statistics`.
    _statistics_owed = False
    #: Whether Sift answers requests already, so a schema brought forward now is a restore's.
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
        """Re-analyze the tables whose statistics have gone stale. True when it actually ran.

        SQLite chooses indexes from counts it writes only when asked, and stale counts make a
        statement pick the wrong side of a join for ever, silently. Runs at boot after the
        migrations, at the end of every whole-library pass, and daily; on the writer, since it
        writes. `every_table` is the boot form (each `stale_tables` table); `reason` says who asked.
        Debounced, except with `force`, which is a person pressing a button.
        """
        self._require_writer()
        now = time.monotonic()
        if not force and now - self._statistics_at < STATISTICS_MIN_INTERVAL_SECONDS:
            return False
        # Set before the work, so a second caller waiting for the writer is turned away.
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
                    # nosemgrep: sift-no-string-built-sql (a name from ANALYSED_TOGETHER)
                    await connection.execute(_ANALYZE_ONE.format(table=table))
        else:
            try:
                # Counted on a reader, then each table analyzed in a write of its own.
                async with self.read() as connection:
                    stale = _with_partners(await stale_tables(connection))
                for table in stale:
                    async with self.write() as connection:
                        await connection.execute(_ANALYSIS_LIMIT)
                        # nosemgrep: sift-no-string-built-sql (a plain name off sqlite_stat1)
                        await connection.execute(_ANALYZE_ONE.format(table=table))
                if stale:
                    async with self.write() as connection:
                        await _told_to_every_connection(connection)
            except Exception:
                # Housekeeping does not get to stop a boot.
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
        """The start's statistics refresh, once the server answers requests."""
        self._answering = True
        if not self._statistics_owed or self.damage.writing_stopped:
            return
        self._statistics_owed = False
        await self.refresh_statistics(reason="boot", every_table=True)

    async def initialize_schema(self) -> None:
        """Bring every registered component up to its declared version, in dependency order.

        A second boot with nothing changed does nothing at all: each component's recorded version
        already matches, so its initializer is not called.
        """
        recorded = await self._versions_as_they_stand()
        # Every component is asked before any changes, so a library is never left half forward.
        refused = too_old_to_bring_forward(recorded)
        if refused is not None:
            raise DatabaseError(refused)
        await self._ids_after_the_last(recorded)

        due = [one for one in _ordered_components() if recorded.get(one.name, 0) != one.version]
        uncounted = await self._step(due, recorded) if due else None
        await self._settle_after_steps(uncounted)

    async def _ids_after_the_last(self, recorded: Mapping[str, int]) -> None:
        """Before anything here mints an id. A damaged file is started on as it stands."""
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
        """Each component's recorded version. A damaged file is read as it stands: the start goes
        on, and writes are refused. A file with no versions at all cannot be started on."""
        try:
            return await self._recorded_versions()
        except LibraryDamaged as damaged:
            try:
                rows = await self.fetch_all("SELECT component, version FROM schema_version")
            except sqlite3.OperationalError:
                raise damaged from None
            return {str(row["component"]): int(row["version"]) for row in rows}

    def check_progress(self) -> CheckProgress | None:
        """How far the check of the file in flight is, or None with none in flight."""
        return cast("Database", self)._check.progress()

    async def _step(self, due: Sequence[SchemaComponent], recorded: dict[str, int]) -> set[str]:
        """Every due component brought to its version in one transaction, begun only once the
        first check of the file has found it sound: the writer is not held while the check reads
        the whole file, and a damaged file is refused with no step begun. Returns the tables the
        planner had no count for before it."""
        database = cast("Database", self)
        _CHECKING_AFTER_UPDATE.add(database)
        try:
            await self.checked()
        finally:
            _CHECKING_AFTER_UPDATE.discard(database)
        # A damaged file is refused by the write itself, before the step's transaction begins.
        applied: list[tuple[SchemaComponent, int]] = []
        async with self.write() as connection:
            uncounted = await uncounted_tables(connection)
            # Explicit, as the driver opens a transaction for row changes only: a step's CREATE or
            # DROP would otherwise be committed the moment it runs.
            await connection.execute(_BEGIN)
            for component in due:
                on_disk = recorded.get(component.name, 0)
                if on_disk > component.version:
                    # Through a newer Sift: running an older initializer over it destroys data.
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
        """The invariants, the statistics, the inline schema, then the work behind start-up.
        `uncounted` is what `_step` returned, or None where no step ran."""
        try:
            for name in invariants_in_order():
                with timing_hook("db.invariant", component=name):
                    async with self.write() as connection:
                        await _INVARIANTS[name](connection)
            if uncounted is not None:
                # A table a step rebuilt or gave an index has lost its counts, and a request
                # would walk the wrong index of it. Every other table keeps the last run's.
                async with self.write() as connection:
                    lost = await uncounted_tables(connection) - uncounted
                    await _analyzed_for_all(connection, _with_partners(sorted(lost)))
            if uncounted is not None and self._answering:
                # A restore: no start follows it to run the owed refresh.
                await self.refresh_statistics(reason="boot", every_table=True)
            else:
                self._statistics_owed = True
        except LibraryDamaged:
            log.error("db.schema_skipped", reason="damaged")
        # Parsed for the inline connection on a thread, before anything is served.
        if self._point is not None and self._point_parsing is None:
            await self._parse_point_schema(self._point)
        if not self._after_boot and not self.damage.writing_stopped:
            database = cast("Database", self)
            due = [work for work in _AFTER_BOOT if await _owed(database, work)]
            self._after_boot = [asyncio.create_task(work(database)) for work in due]

    async def _recorded_versions(self) -> dict[str, int]:
        """Each component's version on disk, read on the writer, which a step's DDL leaves with
        the schema already parsed (a reader asked would parse it whole again)."""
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
        """The version recorded on disk. 0 means the component has never been initialized."""
        row = await self.fetch_one(
            "SELECT version FROM schema_version WHERE component = ?", (component,)
        )
        return 0 if row is None else int(row["version"])
