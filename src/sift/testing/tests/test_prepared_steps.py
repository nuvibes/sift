# SPDX-License-Identifier: AGPL-3.0-or-later
"""A test's new database is given the library this process made with this code's own steps, and it
is the one those steps make. A test that could tell the difference gets the steps themselves."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any, cast

import pytest
from structlog.testing import capture_logs

from sift.kernel import media_share
from sift.kernel.access import visibility, visibility_by_link
from sift.kernel.db import (
    DEFAULT_READERS,
    Connection,
    Database,
    register_schema_initializer,
)
from sift.kernel.db_judged import statement_budget
from sift.kernel.tunnels.process import TunnelProcess
from sift.slices.media_edit import operations
from sift.testing.prepared_steps import STATE, pytest_runtest_setup

pytestmark = pytest.mark.integration

_SCHEMA = "SELECT type, name, tbl_name, sql FROM sqlite_schema ORDER BY type, name"
_TABLES = "SELECT name FROM sqlite_schema WHERE type = 'table' ORDER BY name"

#: The PRAGMAs that do something, or read the whole file, when they are asked.
_ACTS = {
    "foreign_key_check",
    "incremental_vacuum",
    "integrity_check",
    "optimize",
    "quick_check",
    "shrink_memory",
    "wal_checkpoint",
}
#: What differs between any two files, and what only says what has been used so far.
_OF_THE_FILE = {"data_version", "database_list", "freelist_count", "page_count", "schema_version"}
_OF_THE_USE = {"module_list", "_opened", "_point_cookie"}

Opened = Callable[[str], Awaitable[Database]]


@pytest.fixture
async def opened(tmp_path: Path) -> AsyncIterator[Opened]:
    made: list[Database] = []

    async def one(name: str) -> Database:
        database = Database(tmp_path / name)
        made.append(database)
        await database.connect()
        await database.initialize_schema()
        await database.after_boot_settled()
        return database

    yield one
    for database in made:
        await database.close()


async def _all(database: Database) -> dict[str, list[str]]:
    """The schema, and every table's rows, each as text and in order."""
    found = {"": [repr(tuple(row)) for row in await database.fetch_all(_SCHEMA)]}
    for (table,) in await database.fetch_all(_TABLES):
        # nosemgrep: sift-no-string-built-sql (a table's name, read from the schema)
        rows = await database.fetch_all(f'SELECT * FROM "{table}"')  # noqa: S608
        found[str(table)] = sorted(repr(tuple(row)) for row in rows)
    return found


async def _left_on(database: Database) -> dict[str, object]:
    """Every setting of the writer's connection, and every plain value the database object holds."""
    found: dict[str, object] = {}
    async with database.write() as connection:
        for (name,) in await connection.execute_fetchall("SELECT name FROM pragma_pragma_list"):
            if name in _ACTS or name in _OF_THE_FILE:
                continue
            # nosemgrep: sift-no-string-built-sql (a setting's name, read from SQLite)
            rows = await connection.execute_fetchall(f"PRAGMA {name}")
            found[str(name)] = [tuple(row) for row in rows]
    plain = (bool, int, str, type(None))
    found |= {name: held for name, held in vars(database).items() if isinstance(held, plain)}
    return {name: held for name, held in found.items() if name not in _OF_THE_USE}


async def test_a_given_database_is_left_as_the_steps_leave_one(
    made: None, opened: Opened, monkeypatch: pytest.MonkeyPatch
) -> None:
    given = await _left_on(await opened("given.sqlite3"))
    with monkeypatch.context() as patch:
        patch.setattr(STATE, "item", None)
        stepped = await _left_on(await opened("stepped.sqlite3"))
    assert len(given) > 30
    assert {name for name in given if given[name] != stepped[name]} == set()


async def test_an_ordinary_database_is_given_what_the_steps_make(
    made: None, opened: Opened, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = STATE.given
    given = await _all(await opened("given.sqlite3"))
    assert STATE.given == before + 1
    with monkeypatch.context() as patch:
        patch.setattr(STATE, "item", None)
        stepped = await _all(await opened("stepped.sqlite3"))
    assert STATE.given == before + 1
    assert given.keys() == stepped.keys()
    assert not [name for name in given if given[name] != stepped[name]]


@pytest.mark.starts_empty
async def test_a_marked_test_runs_the_steps(opened: Opened) -> None:
    before = STATE.given
    database = await opened("marked.sqlite3")
    assert STATE.given == before
    assert database._opened == DEFAULT_READERS


@pytest.fixture
async def made(opened: Opened) -> None:
    """This process's library, made by the start of a test that was without."""
    await opened("first.sqlite3")
    if STATE.wanted is not None:
        await asyncio.to_thread(pytest_runtest_setup, cast(pytest.Item, STATE.item))


@pytest.mark.parametrize(
    ("where", "name"),
    [
        pytest.param(visibility, "refresh_everything", id="a name of the module that reads it"),
        pytest.param(Database, "write", id="a name read off something else"),
    ],
)
async def test_a_test_that_stands_in_for_what_a_step_reads_runs_the_steps(
    made: None, opened: Opened, monkeypatch: pytest.MonkeyPatch, where: object, name: str
) -> None:
    before = STATE.given
    monkeypatch.setattr(where, name, getattr(where, name))
    await opened("stood-in.sqlite3")
    assert STATE.given == before


@pytest.mark.parametrize(
    ("where", "name"),
    [
        pytest.param(media_share, "_share", id="a name no step reads"),
        pytest.param(TunnelProcess, "start", id="a name a step reads off something else"),
    ],
)
async def test_a_test_that_stands_in_for_what_no_step_reads_is_given_the_copy(
    made: None, opened: Opened, monkeypatch: pytest.MonkeyPatch, where: object, name: str
) -> None:
    before = STATE.given
    monkeypatch.setattr(where, name, None)
    await opened("beside.sqlite3")
    assert STATE.given == before + 1


@pytest.mark.parametrize(
    ("held", "given"),
    [
        pytest.param(visibility_by_link.WAYS, 0, id="one the steps read"),
        pytest.param(operations._STILL_NAME_BY_MIME, 1, id="one no step reads"),
    ],
)
async def test_a_test_that_changes_a_dictionary_runs_the_steps_that_read_it(
    made: None,
    opened: Opened,
    monkeypatch: pytest.MonkeyPatch,
    held: dict[str, object],
    given: int,
) -> None:
    before = STATE.given
    key = next(iter(held))
    monkeypatch.setitem(held, key, held[key])
    await opened("changed.sqlite3")
    assert STATE.given == before + given


@pytest.mark.parametrize("how", ["trace", "statements", "logs"])
async def test_a_test_that_listens_hears_the_steps(made: None, tmp_path: Path, how: str) -> None:
    before = STATE.given
    database = Database(tmp_path / "heard.sqlite3")
    await database.connect()
    heard: list[Any] = []
    try:
        if how == "trace":
            async with database.write() as connection:
                await connection.set_trace_callback(heard.append)
        if how == "statements":
            statement_budget().heard = heard
        if how == "logs":
            with capture_logs() as logged:
                await database.initialize_schema()
            heard += logged
        else:
            await database.initialize_schema()
    finally:
        statement_budget().heard = None
        await database.close()
    assert STATE.given == before
    assert len(heard) > 20


async def test_a_step_of_the_tests_own_runs_once_in_its_own_database(
    opened: Opened, clean_registry: None
) -> None:
    ran: list[int] = []

    async def step(_connection: Connection, on_disk: int) -> None:
        ran.append(on_disk)

    before = STATE.given
    register_schema_initializer("only_this_test_has_it", 1, step)
    await opened("its-own.sqlite3")
    assert ran == [0]
    assert STATE.given == before


async def test_a_library_already_there_keeps_what_it_holds(opened: Opened) -> None:
    database = await opened("again.sqlite3")
    await database.execute("CREATE TABLE put_here (id TEXT)")
    before = STATE.given
    await database.initialize_schema()
    assert STATE.given == before
    assert await database.fetch_all("SELECT id FROM put_here") == []


async def test_a_given_database_keeps_its_own_triggers_true(opened: Opened) -> None:
    async with (await opened("whole.sqlite3")).write() as connection:
        assert await visibility.differences(connection) == []
