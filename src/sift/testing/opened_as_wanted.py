# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
import functools
import weakref
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

import pytest

from sift.kernel import db_inline_reads, db_readers
from sift.kernel.db import Connection, Database
from sift.kernel.db_judged import statement_budget
from sift.testing.prepared_library import still_as_given
from sift.testing.prepared_steps import marked


@dataclass(slots=True)
class _Kept:
    writer: Connection
    readers: list[Connection]
    extensions: frozenset[str]


@dataclass(slots=True)
class _State:
    open: weakref.WeakKeyDictionary[Database, asyncio.AbstractEventLoop] = field(
        default_factory=weakref.WeakKeyDictionary
    )
    kept: dict[Path, _Kept] = field(default_factory=dict)
    borrowing: weakref.WeakKeyDictionary[Database, int] = field(
        default_factory=weakref.WeakKeyDictionary
    )
    read_seconds: float | None = None


STATE = _State()

_LATER = cast("Connection", object())

_connect = Database.connect
_close = Database.close
_sweep = Database.sweep
_timed = db_readers.time_a_point_read
_borrow = Database._borrow

_COMES_BACK_SECONDS = 0.03


def _beside_itself(database: Database) -> bool:
    return any(
        one is not database and one.path == database.path and one._writer is not None
        for one in list(STATE.open)
    )


@functools.wraps(_connect)
async def _opened_as_wanted(self: Database, *, still_damaged: bool = False) -> None:
    if marked() or self._writer is not None or statement_budget().heard is not None:
        return await _connect(self, still_damaged=still_damaged)

    beside = _beside_itself(self)
    kept = STATE.kept.pop(self.path, None) if beside else None
    STATE.open[self] = asyncio.get_running_loop()

    async def writer_alone(*, writer: bool = False) -> Connection:
        if not writer:
            return _LATER
        if kept is None:
            return await Database._open(self, writer=True)
        self._open_connections += [kept.writer, *kept.readers]
        self._extensions = kept.extensions
        return kept.writer

    async def checked_already() -> None:
        self._first_check.set()

    async def no_inline_connection() -> None:
        return None

    wanted = self._readers
    self._readers = 0
    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(self, "_open", writer_alone)
            if beside or still_as_given(self.path):
                patch.setattr(self, "_keep_checking", checked_already)
            if beside:
                patch.setattr(self, "_decide_where_point_reads_run", no_inline_connection)
            await _connect(self, still_damaged=still_damaged)
    finally:
        self._readers = wanted
    for reader in kept.readers if kept else ():
        self._read_pool.put_nowait(reader)
        self._opened += 1


def _let_go_whole(database: Database) -> _Kept | None:
    writer = database._writer
    idle = database._opened == database._read_pool.qsize()
    at_work = database._after_boot or database._held_until_close or database._write_lock.locked()
    if writer is None or not idle or at_work or writer.in_transaction:
        return None
    if database.damage.writing_stopped or database._sweeper is not _LATER:
        return None
    readers = [database._read_pool.get_nowait() for _ in range(database._opened)]
    for connection in (writer, *readers):
        database._open_connections.remove(connection)
    database._writer = None
    return _Kept(writer, readers, database._extensions)


@functools.wraps(_close)
async def _kept_or_closed(self: Database) -> None:
    if self in STATE.open and self._writer is not None:
        if _beside_itself(self):
            kept = None if self.path in STATE.kept else _let_go_whole(self)
            if kept is not None:
                STATE.kept[self.path] = kept
        elif self.path in STATE.kept:
            left = STATE.kept.pop(self.path)
            for connection in (*left.readers, left.writer):
                await connection.close()
    await _close(self)


def _from_the_sweeper(database: Database) -> Connection | None:
    sweeper, lane = database._sweeper, database._sweep_lock
    if sweeper is None or sweeper is _LATER or lane.locked() or lane._waiters:
        return None
    database._sweeper = _LATER
    database._opened += 1
    return sweeper


def _from_the_readers(database: Database) -> Connection | None:
    if database._read_pool.empty() or STATE.borrowing.get(database):
        return None
    database._opened -= 1
    return database._read_pool.get_nowait()


@functools.wraps(_borrow)
async def _borrowed(self: Database) -> Connection:
    if self in STATE.open and not self._opened and self._readers:
        swept = _from_the_sweeper(self)
        if swept is not None:
            return swept
    STATE.borrowing[self] = STATE.borrowing.get(self, 0) + 1
    try:
        return await _borrowed_from_the_pool(self)
    finally:
        STATE.borrowing[self] -= 1


async def _borrowed_from_the_pool(self: Database) -> Connection:
    at_home = STATE.open.get(self) is asyncio.get_running_loop()
    if at_home and self._read_pool.empty() and 0 < self._opened < self._readers:
        with contextlib.suppress(TimeoutError):
            return await asyncio.wait_for(self._read_pool.get(), _COMES_BACK_SECONDS)
    return await _borrow(self)


@functools.wraps(_sweep)
@asynccontextmanager
async def _swept(self: Database, what: str = "sweep") -> AsyncIterator[Connection]:
    async with self._opening:
        if self._sweeper is _LATER:
            self._sweeper = _from_the_readers(self) or await self._open()
    async with _sweep(self, what) as connection:
        yield connection


@functools.wraps(_timed)
def _timed_once(database_path: Path) -> float:
    if marked():
        return _timed(database_path)
    if STATE.read_seconds is None:
        measured = _timed(database_path)
        if measured == float("inf"):
            return measured
        STATE.read_seconds = measured
    return STATE.read_seconds


_PATCH = pytest.MonkeyPatch()
_PATCH.setattr(db_inline_reads, "time_a_point_read", _timed_once)
_PATCH.setattr(Database, "connect", _opened_as_wanted)
_PATCH.setattr(Database, "close", _kept_or_closed)
_PATCH.setattr(Database, "sweep", _swept)
_PATCH.setattr(Database, "_borrow", _borrowed)


@pytest.hookimpl(trylast=True)
def pytest_runtest_teardown() -> None:
    while STATE.kept:
        _path, left = STATE.kept.popitem()
        for connection in (*left.readers, left.writer):
            connection.stop()
