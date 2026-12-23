# SPDX-License-Identifier: AGPL-3.0-or-later
"""A start with no schema step leaves its statistics refresh to run behind it: the start does not
wait for it, and the planner keeps the counts the last run wrote until it has run."""

from __future__ import annotations

from pathlib import Path

import pytest

from sift.kernel import db as db_module
from sift.kernel.db import Connection, Database, register_schema_initializer

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_registry")]


async def test_a_start_that_stepped_refreshes_before_it_returns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = Database(tmp_path / "s.sqlite3")
    asked: list[str] = []
    real = database.refresh_statistics

    async def counted(*, reason: str, every_table: bool = False, force: bool = False) -> bool:
        asked.append(reason)
        return await real(reason=reason, every_table=every_table, force=force)

    monkeypatch.setattr(database, "refresh_statistics", counted)
    await database.connect()
    try:
        await database.initialize_schema()
        assert asked == ["boot"]
        await database.refresh_owed_statistics()
        assert asked == ["boot"], "nothing is owed after a start that refreshed"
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
