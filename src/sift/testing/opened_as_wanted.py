# SPDX-License-Identifier: AGPL-3.0-or-later
"""A test's library opens the connections it uses, and no others.

Every connection parses the whole schema before its first answer, about 50 ms, and opening a
library opens six. Here the writer alone is opened with the file, the readers and the sweeper as
they are wanted, and how long a read takes on this machine is measured once. One more reader is
wanted only where none has come back in half the time it takes to open, and where the asker is on the
event loop the library was opened on, as nothing else can wait for it. The first is the sweeper's
connection, where one is open and nothing sweeps.

A test also opens the library of an application it has running, to put rows in it and read them
back, seven times a test and more. Opened beside itself so, a library is not checked again and gets
no inline connection, and its connections are kept for the next time, until the application closes.

A test marked `starts_empty` opens everything, as the application does, and so does one that is
counting the steps of what it opens.
"""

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
from sift.testing.prepared_steps import marked


@dataclass(slots=True)
class _Kept:
    """The connections of a library that was opened beside itself, for the next one."""

    writer: Connection
    readers: list[Connection]
    extensions: frozenset[str]


@dataclass(slots=True)
class _State:
    #: Every library opened and not let go yet, and the event loop it was opened on: to tell one
    #: opened beside itself, and who can wait for its readers.
    open: weakref.WeakKeyDictionary[Database, asyncio.AbstractEventLoop] = field(
        default_factory=weakref.WeakKeyDictionary
    )
    kept: dict[Path, _Kept] = field(default_factory=dict)
    #: How long a read takes on this machine, once measured.
    read_seconds: float | None = None


STATE = _State()

#: In the place of a sweeper not opened yet.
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
            if beside:
                patch.setattr(self, "_keep_checking", checked_already)
                patch.setattr(self, "_decide_where_point_reads_run", no_inline_connection)
            await _connect(self, still_damaged=still_damaged)
    finally:
        self._readers = wanted
    for reader in kept.readers if kept else ():
        self._read_pool.put_nowait(reader)
        self._opened += 1


def _let_go_whole(database: Database) -> _Kept | None:
    """The connections of a library opened beside itself, out of its hands, where nothing is using
    them and no work of its own is left to stop."""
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
            # Before its own: the last connection to close folds the log back.
            left = STATE.kept.pop(self.path)
            for connection in (*left.readers, left.writer):
                await connection.close()
    await _close(self)


def _from_the_sweeper(database: Database) -> Connection | None:
    """The sweeper's connection for a reader, where nothing sweeps or is waiting to."""
    sweeper, lane = database._sweeper, database._sweep_lock
    if sweeper is None or sweeper is _LATER or lane.locked() or lane._waiters:
        return None
    database._sweeper = _LATER
    database._opened += 1
    return sweeper


@functools.wraps(_borrow)
async def _borrowed(self: Database) -> Connection:
    if self in STATE.open and not self._opened and self._readers:
        swept = _from_the_sweeper(self)
        if swept is not None:
            return swept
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
            self._sweeper = await self._open()
    async with _sweep(self, what) as connection:
        yield connection


@functools.wraps(_timed)
def _timed_once(database_path: Path) -> float:
    if marked():
        return _timed(database_path)
    if STATE.read_seconds is None:
        measured = _timed(database_path)
        # No answer is an answer about that file alone.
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
    """What a test left because its own library was never closed."""
    while STATE.kept:
        _path, left = STATE.kept.popitem()
        for connection in (*left.readers, left.writer):
            connection.stop()
