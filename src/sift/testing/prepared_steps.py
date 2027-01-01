# SPDX-License-Identifier: AGPL-3.0-or-later
"""A test's new database is given a made library, instead of making one of its own.

Bringing an empty file forward takes over a second and leaves the same library each time: every
step, every invariant, the statistics. Each test process does it once, keeps what it left in
memory, and gives it to each database a test brings forward from nothing. What follows runs as it
does in the application: the inline connection's schema, and the work behind a start. The library
an application starts on (`prepared_library`) has had them all too, and is not asked again.

It is done for real where the file is not empty, where a test has registered a step of its own, and
where the test stands something in for a part of Sift, since a step may call it. A test about the
steps themselves is marked `starts_empty`.
"""

from __future__ import annotations

import functools
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
import tempfile
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import pytest

from sift.kernel import db_boot, db_schema
from sift.kernel.db import DATABASE_FILENAME, Database
from sift.testing.prepared_library import STARTS_EMPTY, MadeOf, just_given, registered_now

#: What every test has stood in for it (`fixtures`), and what many put away so that nothing runs
#: beside them. No step or invariant calls any of it.
QUIET = frozenset(
    {
        ("sift.kernel.attention", "ATTENTION"),
        ("sift.kernel.media_share", "_share"),
        ("sift.kernel.subprocess", "_background_rate"),
        ("sift.kernel.access.visibility_refill", "RUN_PAGES"),
        ("sift.kernel.jobs.worker_pool", "start"),
        ("sift.slices.performance.benchmark", "__call__"),
    }
)

_TABLES = "SELECT COUNT(*) FROM sqlite_schema"


@dataclass(slots=True)
class _State:
    item: pytest.Item | None = None
    made_of: MadeOf | None = None
    library: sqlite3.Connection | None = None
    #: How many databases were given the copy, for the test of this.
    given: int = 0


STATE = _State()

#: Set while a database that was given the copy finishes its start.
_GIVEN: ContextVar[bool] = ContextVar("_GIVEN", default=False)


def _owner(target: object) -> str:
    if isinstance(target, ModuleType):
        return target.__name__
    return target.__module__ if isinstance(target, type) else type(target).__module__


def _stood_in(item: pytest.Item) -> bool:
    """Whether the test has put something in the place of a part of Sift."""
    patch = getattr(item, "funcargs", {}).get("monkeypatch")
    return any(
        _owner(target).startswith("sift.") and (_owner(target), name) not in QUIET
        for target, name, _was in getattr(patch, "_setattr", ())
    )


def _sifts_own(made_of: MadeOf) -> bool:
    """Whether every step and invariant is the application's. One of a test's own is never run
    here: the test counts its runs."""
    steps = [one.initialize for one in made_of.components.values()]
    return bool(steps) and all(
        step.__module__.startswith("sift.") and ".tests." not in step.__module__
        for step in (*steps, *made_of.invariants.values())
    )


def marked() -> bool:
    """Whether the test running now is to get everything a start does: one marked so, and the
    database's own tests (`test_db*.py`), which are about the opening itself."""
    item = STATE.item
    if item is None or item.path.name.startswith("test_db"):
        return True
    return item.get_closest_marker(STARTS_EMPTY) is not None


def _ordinary() -> bool:
    return not marked() and STATE.item is not None and not _stood_in(STATE.item)


_bring_forward = Database.initialize_schema
_in_order = db_schema.invariants_in_order


async def _make(made_of: MadeOf) -> None:
    """Bring one library forward for real, without the work behind a start, and keep it."""
    behind = db_boot._AFTER_BOOT[:]
    db_boot._AFTER_BOOT.clear()
    try:
        with tempfile.TemporaryDirectory(prefix="sift-prepared-") as folder:
            database = Database(Path(folder) / DATABASE_FILENAME, readers=1)
            await database.connect()
            try:
                await _bring_forward(database)
                library = sqlite3.connect(":memory:", check_same_thread=False)
                async with database.write() as connection:
                    await connection.backup(library)
            finally:
                await database.close()
    finally:
        db_boot._AFTER_BOOT[:] = behind
    STATE.made_of, STATE.library = made_of, library


async def _settled_already(database: Database) -> None:
    """What follows the steps and the invariants, on a library that has had both."""
    await database.checked()
    settled = _GIVEN.set(True)
    try:
        await database._settle_after_steps(None)
    finally:
        _GIVEN.reset(settled)


async def _give(database: Database) -> None:
    """Write the kept library over an empty one."""
    library = STATE.library
    assert library is not None
    async with database.write() as connection:
        await connection._execute(library.backup, connection._conn)  # type: ignore[no-untyped-call]
    STATE.given += 1


@functools.wraps(_bring_forward)
async def _given(self: Database) -> None:
    if just_given(self.path) and _ordinary():
        return await _settled_already(self)
    async with self.write() as connection:
        empty = not next(iter(await connection.execute_fetchall(_TABLES)))[0]
    made_of = registered_now()
    if not (empty and _sifts_own(made_of) and _ordinary()):
        return await _bring_forward(self)
    if STATE.library is None or STATE.made_of != made_of:
        await _make(made_of)
    await _give(self)
    await _settled_already(self)


@functools.wraps(_in_order)
def _none_where_given() -> list[str]:
    return [] if _GIVEN.get() else list(_in_order())


_PATCH = pytest.MonkeyPatch()
_PATCH.setattr(Database, "initialize_schema", _given)
_PATCH.setattr(db_boot, "invariants_in_order", _none_where_given)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> None:
    STATE.item = item
