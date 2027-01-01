# SPDX-License-Identifier: AGPL-3.0-or-later
"""A test's new database is given the library this process made with this code's own steps, and it
is the one those steps make. A test that could tell the difference gets the steps themselves."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

import pytest

from sift.kernel.access import visibility, visibility_settled
from sift.kernel.db import (
    DEFAULT_READERS,
    Connection,
    Database,
    register_schema_initializer,
)
from sift.testing.prepared_steps import STATE

pytestmark = pytest.mark.integration

_SCHEMA = "SELECT type, name, tbl_name, sql FROM sqlite_schema ORDER BY type, name"
_TABLES = "SELECT name FROM sqlite_schema WHERE type = 'table' ORDER BY name"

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


async def test_an_ordinary_database_is_given_what_the_steps_make(
    opened: Opened, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = STATE.given
    given = await _all(await opened("given.sqlite3"))
    assert STATE.given == before + 1, "something every test has stood in for it is not in QUIET"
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


async def test_a_test_that_stands_in_for_a_part_of_sift_runs_the_steps(
    opened: Opened, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = STATE.given
    monkeypatch.setattr(visibility_settled, "LEFT_FROM", 1_000)
    await opened("stood-in.sqlite3")
    assert STATE.given == before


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
