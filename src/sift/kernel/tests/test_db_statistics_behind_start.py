# SPDX-License-Identifier: AGPL-3.0-or-later
"""A start leaves its statistics refresh to run behind it: the planner keeps the counts the last run
wrote until it has run, and only what a schema step left uncounted is counted in the start."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from pathlib import Path

import pytest
from structlog.testing import capture_logs

from sift.kernel import db as db_module
from sift.kernel import db_boot
from sift.kernel.db import Connection, Database, register_schema_initializer
from sift.kernel.db_base import Initializer

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_registry")]


def _asked(database: Database, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, bool]]:
    """Every refresh asked of `database`, and none run."""
    asked: list[tuple[str, bool]] = []

    async def counted(*, reason: str, every_table: bool = False, force: bool = False) -> bool:
        asked.append((reason, every_table))
        return True

    monkeypatch.setattr(database, "refresh_statistics", counted)
    return asked


async def test_a_start_that_stepped_does_not_wait_for_its_refresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = Database(tmp_path / "s.sqlite3")
    asked = _asked(database, monkeypatch)
    await database.connect()
    try:
        await database.initialize_schema()
        assert asked == [], "the start waited for its statistics"
        await database.refresh_owed_statistics()
        assert asked == [("boot", True)]
    finally:
        await database.close()


def _only(version: int, step: Initializer) -> None:
    db_module._REGISTRY.clear()
    db_module._INVARIANTS.clear()
    register_schema_initializer("things", version, step)


_GROWN = "INSERT INTO grown VALUES (?, 1)"
_TABLES = (
    (
        "CREATE TABLE indexed (x INTEGER, y INTEGER)",
        "CREATE INDEX ix_indexed_x ON indexed (x)",
        "INSERT INTO indexed VALUES (?, 1)",
    ),
    (
        "CREATE TABLE rebuilt (x INTEGER, y INTEGER)",
        "CREATE INDEX ix_rebuilt_x ON rebuilt (x)",
        "INSERT INTO rebuilt VALUES (?, 1)",
    ),
    (
        "CREATE TABLE grown (x INTEGER, y INTEGER)",
        "CREATE INDEX ix_grown_x ON grown (x)",
        _GROWN,
    ),
)


async def _first(connection: Connection, on_disk: int) -> None:
    for table, index, insert in _TABLES:
        await connection.execute(table)
        await connection.execute(index)
        await connection.executemany(insert, [(n,) for n in range(100)])


async def _second(connection: Connection, on_disk: int) -> None:
    await connection.execute("CREATE INDEX ix_indexed_y ON indexed (y)")
    await connection.execute("CREATE TABLE anew (x INTEGER, y INTEGER)")
    await connection.execute("INSERT INTO anew SELECT x, y FROM rebuilt")
    await connection.execute("DROP TABLE rebuilt")
    await connection.execute("ALTER TABLE anew RENAME TO rebuilt")
    await connection.execute("CREATE INDEX ix_rebuilt_x ON rebuilt (x)")
    await connection.executemany(_GROWN, [(n,) for n in range(900)])


async def _library_a_step_behind(path: Path) -> None:
    _only(1, _first)
    database = Database(path)
    await database.connect()
    try:
        await database.initialize_schema()
        await database.refresh_owed_statistics()
    finally:
        await database.close()
    _only(2, _second)


async def _counts(database: Database) -> dict[str, int]:
    rows = await database.fetch_all("SELECT idx, stat FROM sqlite_stat1 WHERE idx LIKE 'ix_%'")
    return {str(row["idx"]): int(str(row["stat"]).split()[0]) for row in rows}


async def test_what_a_step_left_uncounted_is_counted_before_the_start_returns(
    tmp_path: Path,
) -> None:
    path = tmp_path / "s.sqlite3"
    await _library_a_step_behind(path)
    database = Database(path, readers=1)
    await database.connect()
    try:
        await database.initialize_schema()
        told = {"ix_indexed_x": 100, "ix_indexed_y": 100, "ix_rebuilt_x": 100}
        assert await _counts(database) == {**told, "ix_grown_x": 100}
        await database.refresh_owed_statistics()
        assert await _counts(database) == {**told, "ix_grown_x": 1000}
    finally:
        await database.close()


async def test_a_count_after_a_step_that_fails_leaves_the_start_standing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "s.sqlite3"
    await _library_a_step_behind(path)

    async def refused(connection: Connection, tables: object) -> None:
        raise sqlite3.OperationalError("refused")

    monkeypatch.setattr(db_boot, "analyze_tables", refused)
    database = Database(path)
    await database.connect()
    try:
        with capture_logs() as written:
            await database.initialize_schema()
        assert "db.statistics_refresh_failed" in {one["event"] for one in written}
        assert await database.schema_version("things") == 2
    finally:
        await database.close()


async def test_a_step_under_a_running_sift_refreshes_before_it_returns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A restore of an older library: no start follows it to run the owed refresh."""
    path = tmp_path / "s.sqlite3"
    await _library_a_step_behind(path)
    _only(1, _first)
    database = Database(path)
    asked = _asked(database, monkeypatch)
    await database.connect()
    try:
        await database.initialize_schema()
        await database.refresh_owed_statistics()
        assert asked == [("boot", True)]
        await database.close()
        _only(2, _second)
        await database.connect()
        await database.initialize_schema()
        assert asked == [("boot", True)] * 2
    finally:
        await database.close()


async def test_a_start_with_no_step_does_not_wait_for_its_refresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "s.sqlite3"
    first = Database(path)
    await first.connect()
    try:
        await first.initialize_schema()
    finally:
        await first.close()

    database = Database(path)
    asked: list[tuple[str, bool]] = []

    async def counted(*, reason: str, every_table: bool = False, force: bool = False) -> bool:
        asked.append((reason, every_table))
        return True

    monkeypatch.setattr(database, "refresh_statistics", counted)
    await database.connect()
    try:
        await database.initialize_schema()
        assert asked == [], "the start waited for its statistics"
        await database.refresh_owed_statistics()
        assert asked == [("boot", True)]
        await database.refresh_owed_statistics()
        assert asked == [("boot", True)], "the owed refresh runs once"
    finally:
        await database.close()


#: Two texts of one plan, so the second is prepared afresh rather than taken from the cache.
_PLANS = {
    7: "EXPLAIN QUERY PLAN SELECT * FROM t WHERE x = 1 AND y = 7",
    8: "EXPLAIN QUERY PLAN SELECT * FROM t WHERE x = 1 AND y = 8",
}


async def _planned(reader: Connection, y: int) -> str:
    """The reader's plan, after a real read: a plan alone is made without looking at the file, so
    only a read finds the schema moved."""
    await reader.execute_fetchall("SELECT count(*) FROM t")
    rows = await reader.execute_fetchall(_PLANS[y])
    return " ".join(str(row[-1]) for row in rows)


async def test_a_connection_that_read_before_the_refresh_plans_by_the_new_counts(
    tmp_path: Path,
) -> None:
    async def make(connection: Connection, on_disk: int) -> None:
        await connection.execute("CREATE TABLE t (x INTEGER, y INTEGER)")
        await connection.execute("CREATE INDEX ix_t_x ON t (x)")
        await connection.execute("CREATE INDEX ix_t_y ON t (y)")
        # x tells rows apart, y does not: the counts send a seek through ix_t_x.
        await connection.executemany("INSERT INTO t VALUES (?, 1)", [(n,) for n in range(2000)])

    db_module._REGISTRY.clear()
    db_module._INVARIANTS.clear()
    register_schema_initializer("plans", 1, make)
    database = Database(tmp_path / "s.sqlite3", readers=1)
    await database.connect()
    try:
        await database.initialize_schema()
        async with database.read() as reader:
            assert "ix_t_x" in await _planned(reader, 7)
        # Three times the rows, and now y tells them apart: stale by the boot's rule.
        async with database.write() as writer:
            await writer.executemany(
                "INSERT INTO t VALUES (1, ?)", [(n,) for n in range(10_000, 14_000)]
            )
        assert await database.refresh_statistics(reason="boot", every_table=True, force=True)
        async with database.read() as reader:
            assert "ix_t_y" in await _planned(reader, 8)
    finally:
        await database.close()


async def test_a_damaged_library_owes_no_refresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "s.sqlite3"
    first = Database(path)
    await first.connect()
    try:
        await first.initialize_schema()
    finally:
        await first.close()

    database = Database(path)
    asked: list[str] = []

    async def counted(*, reason: str, every_table: bool = False, force: bool = False) -> bool:
        asked.append(reason)
        return True

    monkeypatch.setattr(database, "refresh_statistics", counted)
    await database.connect()
    try:
        await database.initialize_schema()
        database.damage.found(source="test", detail="database disk image is malformed")
        await database.refresh_owed_statistics()
        assert asked == []
    finally:
        await database.close()
