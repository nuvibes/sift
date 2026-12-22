# SPDX-License-Identifier: AGPL-3.0-or-later
"""The schema steps begin only once the start's check has found the file sound, and the writer is
free while it reads, the start saying meanwhile that it checks after an update: a damaged file, in
a table the steps touch or in one they do not, is refused with no step begun."""

from __future__ import annotations

import asyncio
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from pathlib import Path

import pytest

from sift.kernel import db as db_module
from sift.kernel import db_damage
from sift.kernel.db import Connection, Database, register_schema_initializer
from sift.kernel.db_boot import checking_after_update
from sift.kernel.db_damage import DamageWatch, LibraryDamaged, QuickCheck
from sift.kernel.tests.test_db_damage import _damage_an_index_page
from sift.testing.eventually import EVENTUALLY_SECONDS

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_registry")]

_ROWS = 3000


#: Two tables alike, each with an index deep enough to have leaves under its root.
_TABLES = (
    (
        "CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT)",
        "CREATE INDEX ix_t_name ON t (name)",
        "INSERT INTO t (name) VALUES (?)",
    ),
    (
        "CREATE TABLE u (id INTEGER PRIMARY KEY, name TEXT)",
        "CREATE INDEX ix_u_name ON u (name)",
        "INSERT INTO u (name) VALUES (?)",
    ),
)


async def _first(connection: Connection, on_disk: int) -> None:
    for table, index, insert in _TABLES:
        await connection.execute(table)
        await connection.execute(index)
        await connection.executemany(insert, [(f"name-{n:05}",) for n in range(_ROWS)])


def _only(version: int, step: object) -> None:
    db_module._REGISTRY.clear()
    db_module._INVARIANTS.clear()
    register_schema_initializer("pages", version, step)  # type: ignore[arg-type]


async def _library(path: Path) -> None:
    _only(1, _first)
    database = Database(path)
    await database.connect()
    try:
        await database.initialize_schema()
    finally:
        await database.close()


def _stepped(path: Path) -> tuple[int, bool, int]:
    """The recorded version, whether the step's table exists, and the step's rows, read raw."""
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        version = connection.execute(
            "SELECT version FROM schema_version WHERE component = 'pages'"
        ).fetchone()[0]
        made = connection.execute(
            "SELECT count(*) FROM sqlite_schema WHERE name = 'stepped'"
        ).fetchone()[0]
        rows = connection.execute(
            "SELECT count(*) FROM t NOT INDEXED WHERE name = 'by the step'"
        ).fetchone()[0]
    finally:
        connection.close()
    return int(version), bool(made), int(rows)


async def _start_with_the_check_held(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Database, asyncio.Event, asyncio.Event, asyncio.Task[None]]:
    """A start whose check waits to be let go; the step says when it has written."""
    answered = asyncio.Event()
    stepped = asyncio.Event()
    real = db_damage.check_once

    async def held(check: QuickCheck, watch: DamageWatch, *, reason: str) -> bool | None:
        await answered.wait()
        return await real(check, watch, reason=reason)

    async def second(connection: Connection, on_disk: int) -> None:
        await connection.execute("CREATE TABLE stepped (x)")
        await connection.execute("INSERT INTO t (name) VALUES ('by the step')")
        stepped.set()

    monkeypatch.setattr("sift.kernel.db.check_once", held)
    _only(2, second)
    database = Database(path)
    await database.connect()
    starting = asyncio.create_task(database.initialize_schema())
    return database, answered, stepped, starting


async def test_the_steps_wait_for_the_check_with_the_writer_free(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "sift.sqlite3"
    await _library(path)
    database, answered, stepped, starting = await _start_with_the_check_held(path, monkeypatch)
    try:
        await asyncio.sleep(0.2)
        assert not stepped.is_set(), "a step began before the check answered"
        assert checking_after_update()
        async with asyncio.timeout(EVENTUALLY_SECONDS):
            async with database.write() as connection:
                await connection.execute("INSERT INTO u (name) VALUES ('beside the check')")
        answered.set()
        await asyncio.wait_for(starting, timeout=EVENTUALLY_SECONDS)
        assert _stepped(path) == (2, True, 1)
        assert not checking_after_update()
    finally:
        await database.close()


@pytest.mark.parametrize("table", ["t", "u"], ids=["a-table-the-step-writes", "another-table"])
async def test_damage_anywhere_rolls_every_step_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, table: str
) -> None:
    path = tmp_path / "sift.sqlite3"
    await _library(path)
    _damage_an_index_page(path, index=f"ix_{table}_name")
    database, answered, stepped, starting = await _start_with_the_check_held(path, monkeypatch)
    try:
        await asyncio.sleep(0.2)
        answered.set()
        with pytest.raises(LibraryDamaged):
            await asyncio.wait_for(starting, timeout=EVENTUALLY_SECONDS)
        assert database.damage.writing_stopped
        assert not stepped.is_set(), "a step began in a damaged file"
    finally:
        await database.close()
    assert _stepped(path) == (1, False, 0), "a step was committed into a damaged file"
