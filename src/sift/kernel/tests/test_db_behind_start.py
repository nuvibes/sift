# SPDX-License-Identifier: AGPL-3.0-or-later
"""What runs beside the database's own work: the fills behind start-up, the quiet hours the daily
check asks, and the consistent copy a backup takes."""

from __future__ import annotations

import asyncio
import itertools
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import db as db_module
from sift.kernel import db_boot, db_writer
from sift.kernel.db import Database
from sift.kernel.db_library import vacuum_into
from sift.kernel.db_writer import keep_the_log_folded
from sift.testing.eventually import until

pytestmark = pytest.mark.usefixtures("clean_registry")


async def test_the_work_behind_start_up_is_awaited_to_its_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    finished: list[str] = []

    async def slow_fill(_database: Database) -> None:
        await asyncio.sleep(0.05)
        finished.append("filled")

    monkeypatch.setattr(db_boot, "_AFTER_BOOT", [slow_fill])
    database = Database(tmp_path / "f.sqlite3")
    await database.connect()
    try:
        await database.initialize_schema()
        assert finished == []
        await database.after_boot_settled()
        assert finished == ["filled"]
    finally:
        await database.close()


async def test_work_behind_start_up_with_nothing_owed_never_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran: list[str] = []

    async def fill(_database: Database) -> None:
        ran.append("filled")

    async def idle(_database: Database) -> None:
        ran.append("idle")

    async def nothing_owed(_database: Database) -> bool:
        return False

    monkeypatch.setattr(db_boot, "_AFTER_BOOT", [fill, idle])
    monkeypatch.setattr(db_boot, "_OWED", {idle: nothing_owed})
    database = Database(tmp_path / "f.sqlite3")
    await database.connect()
    try:
        await database.initialize_schema()
        assert len(database._after_boot) == 1
        await database.after_boot_settled()
        assert ran == ["filled"]
    finally:
        await database.close()


async def test_quiet_hours_unknown_when_undeclared_or_when_asking_fails(tmp_path: Path) -> None:
    database = Database(tmp_path / "f.sqlite3")
    assert await database._quiet_now() is None

    async def broken() -> bool:
        raise RuntimeError("the settings could not be read")

    database.declare_quiet_hours(broken)
    assert await database._quiet_now() is None

    async def open_now() -> bool:
        return True

    database.declare_quiet_hours(open_now)
    assert await database._quiet_now() is True


def test_a_copy_holds_every_row_of_the_open_library(tmp_path: Path) -> None:
    source, target = tmp_path / "f.sqlite3", tmp_path / "copy.sqlite3"
    connection = sqlite3.connect(source)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    connection.executemany("INSERT INTO t (id) VALUES (?)", [(n,) for n in range(50)])
    connection.commit()
    try:
        # Written while the source stays open, its last write still in the log.
        vacuum_into(source, target)
    finally:
        connection.close()
    copied = sqlite3.connect(target)
    try:
        assert copied.execute("SELECT count(*) FROM t").fetchone()[0] == 50
    finally:
        copied.close()


async def test_a_fold_offered_while_a_write_is_held_is_not_taken(tmp_path: Path) -> None:
    database = Database(tmp_path / "f.sqlite3")
    await database.connect()
    try:
        async with database.write():
            assert await database.fold_the_log_back(between_writes=True) == (False, -1)
    finally:
        await database.close()


async def _kept_until(database: Database, enough: Callable[[], object], **asked: Any) -> None:
    stop = asyncio.Event()
    keeper = asyncio.create_task(keep_the_log_folded(database, stop, **asked))
    await until(enough, "the keeper had enough turns")
    stop.set()
    await keeper


async def test_the_keeper_copies_nothing_into_a_damaged_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = Database(tmp_path / "f.sqlite3")
    await database.connect()
    measured: list[Path] = []

    def sized(path: Path) -> int:
        measured.append(path)
        return 10**9

    monkeypatch.setattr(db_writer, "_log_bytes", sized)
    database.damage.found(source="test", detail="malformed")
    began = time.monotonic()
    try:
        # A tenth of a second is twenty of the keeper's looks.
        await _kept_until(
            database, lambda: time.monotonic() - began > 0.1, interval=0.01, look=0.005
        )
        assert measured == []
    finally:
        await database.close()


@pytest.mark.parametrize(
    ("must_copy_at", "how"),
    [(10**12, {"between_writes": True}), (80, {})],
    ids=["between writes", "immediately past the must-copy point"],
)
async def test_a_log_past_the_copy_point_is_copied(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, must_copy_at: int, how: dict[str, bool]
) -> None:
    database = Database(tmp_path / "f.sqlite3")
    await database.connect()
    asked: list[object] = []

    async def copied(**asked_with: object) -> tuple[int, int]:
        asked.append(asked_with)
        return 0, 0

    monkeypatch.setattr(database, "copy_the_log_back", copied)
    monkeypatch.setattr(db_writer, "_log_bytes", lambda _path: 100)
    try:
        await _kept_until(
            database,
            lambda: asked,
            interval=10.0,
            look=0.005,
            copy_at=50,
            must_copy_at=must_copy_at,
        )
        assert all(asked_with == how for asked_with in asked)
    finally:
        await database.close()


async def test_a_fold_a_write_came_before_is_offered_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = Database(tmp_path / "f.sqlite3")
    await database.connect()
    offered: list[int] = []
    measured: list[int] = []

    async def beaten(**_how: object) -> tuple[bool, int]:
        offered.append(1)
        return False, -1

    def size(_path: Path) -> int:
        measured.append(1)
        return 0

    monkeypatch.setattr(database, "fold_the_log_back", beaten)
    monkeypatch.setattr(db_writer, "_log_bytes", size)
    try:
        await _kept_until(database, lambda: len(offered) > 1, interval=0.005, look=0.005)
        # Offered at every look, and never measured after: nothing was folded to measure.
        assert len(measured) == len(offered)
    finally:
        await database.close()


async def test_the_check_gives_way_only_once_the_log_reaches_its_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = Database(tmp_path / "f.sqlite3")
    sizes = itertools.chain([10, 10, 500], itertools.repeat(0))
    monkeypatch.setattr(db_module, "_log_bytes", lambda _path: next(sizes))
    real_sleep = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda _seconds: real_sleep(0))
    gave_way: list[int] = []
    monkeypatch.setattr(database._check, "give_way", lambda: gave_way.append(1))
    watching = asyncio.create_task(database._give_way_past(100))
    await until(lambda: gave_way, "the check gave way")
    watching.cancel()
    await asyncio.gather(watching, return_exceptions=True)
    assert gave_way == [1]
