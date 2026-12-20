# SPDX-License-Identifier: AGPL-3.0-or-later
"""The first open of a database tries again, for a few seconds, on a disk error alone.

Windows lets go of a killed process's files in its own time, and until it has, the file can
answer a disk error to the next process that opens it."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from pathlib import Path

import aiosqlite  # nosemgrep: sift-no-database-driver-outside-kernel
import pytest
from structlog.testing import capture_logs

from sift.kernel import db as db_module
from sift.kernel.db import Database
from sift.testing.recorded_asyncio import RecordedAsyncio

#: SQLite's codes: SQLITE_IOERR_SHORT_READ, SQLITE_BUSY, SQLITE_CANTOPEN, SQLITE_CORRUPT, SQLITE_NOTADB.
_IOERR_SHORT_READ = 10 | (2 << 8)
_BUSY = 5
_CANTOPEN = 14
_CORRUPT = 11
_NOTADB = 26


def _error(code: int, text: str) -> sqlite3.OperationalError:
    error = sqlite3.OperationalError(text)
    error.sqlite_errorcode = code
    return error


class _Failing:
    """`Database._set_up` answering `error` on its first `times` opens of the writer (or of any
    connection, `writers_only` False), counted."""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        error: BaseException,
        times: int,
        *,
        writers_only: bool = True,
    ) -> None:
        self.error = error
        self.times = times
        self.opens = 0
        real = Database._set_up

        async def failing(
            database: Database, connection: aiosqlite.Connection, *, writer: bool
        ) -> None:
            if writer or not writers_only:
                self.opens += 1
                if self.opens <= self.times:
                    raise self.error
            await real(database, connection, writer=writer)

        monkeypatch.setattr(Database, "_set_up", failing)


async def test_a_disk_error_on_the_first_two_opens_then_the_open_succeeds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    failing = _Failing(monkeypatch, _error(_IOERR_SHORT_READ, "disk I/O error"), times=2)
    database = Database(tmp_path / "waited.sqlite3", readers=1)
    with capture_logs() as logs:
        await database.connect()
    try:
        assert failing.opens == 3
        assert await database.fetch_one("SELECT 1 AS one") is not None
        waited = [entry for entry in logs if entry["event"] == "db.open_waited"]
        assert len(waited) == 1, "one line for the start, not one per try"
        assert waited[0]["tries"] == 3
        assert waited[0]["waited_ms"] >= 0
    finally:
        await database.close()


async def test_a_disk_error_past_the_bound_raises_the_original_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(db_module, "FIRST_OPEN_WAIT_SECONDS", 0.3)
    original = _error(_IOERR_SHORT_READ, "disk I/O error")
    failing = _Failing(monkeypatch, original, times=1_000)
    database = Database(tmp_path / "gave_up.sqlite3", readers=1)
    recorded = RecordedAsyncio()
    monkeypatch.setattr(db_module, "asyncio", recorded)
    with pytest.raises(sqlite3.OperationalError) as raised:
        await database.connect()

    assert raised.value is original
    assert failing.opens >= 2
    assert sum(recorded.slept) <= 0.3, "gave up rather than pause past the bound"
    await database.close()


@pytest.mark.parametrize(
    ("code", "text"),
    [
        (_CORRUPT, "database disk image is malformed"),
        (_NOTADB, "file is not a database"),
        (_BUSY, "database is locked"),
        (_CANTOPEN, "unable to open database file"),
    ],
)
async def test_damage_and_every_other_answer_are_not_tried_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int, text: str
) -> None:
    original = _error(code, text)
    failing = _Failing(monkeypatch, original, times=1_000)
    database = Database(tmp_path / "once.sqlite3", readers=1)

    with pytest.raises(sqlite3.OperationalError) as raised:
        await database.connect()

    assert raised.value is original
    assert failing.opens == 1
    await database.close()


async def test_a_disk_error_that_reads_as_damage_is_not_tried_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    failing = _Failing(monkeypatch, _error(10, "database disk image is malformed"), times=1_000)
    database = Database(tmp_path / "worded.sqlite3", readers=1)

    with pytest.raises(sqlite3.OperationalError):
        await database.connect()

    assert failing.opens == 1
    await database.close()


async def test_a_later_open_is_not_tried_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = Database(tmp_path / "later.sqlite3", readers=1)
    await database.connect()
    try:
        original = _error(_IOERR_SHORT_READ, "disk I/O error")
        failing = _Failing(monkeypatch, original, times=1_000, writers_only=False)
        with pytest.raises(sqlite3.OperationalError) as raised:
            await database._open()
        assert raised.value is original
        assert failing.opens == 1
    finally:
        await database.close()


async def test_an_open_that_succeeds_at_once_says_nothing_of_waiting(tmp_path: Path) -> None:
    database = Database(tmp_path / "plain.sqlite3", readers=1)
    with capture_logs() as logs:
        await database.connect()
    try:
        assert not [entry for entry in logs if entry["event"] == "db.open_waited"]
    finally:
        await database.close()
