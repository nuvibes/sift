# SPDX-License-Identifier: AGPL-3.0-or-later
"""A start whose schema step fails leaves the library as it was: a table the step created is gone,
one it dropped is back, a component stepped before the failing one is back too, and the next start
brings every component forward once."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest

from sift.kernel import db as db_module
from sift.kernel.db import Connection, Database, register_schema_initializer

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_registry")]

Step = Callable[[Connection, int], Awaitable[None]]


class _Broken(Exception):
    """A step that cannot finish."""


async def _first(connection: Connection, on_disk: int) -> None:
    if on_disk == 0:
        await connection.execute("CREATE TABLE kept (id INTEGER PRIMARY KEY, name TEXT)")
        await connection.execute("INSERT INTO kept (name) VALUES ('before')")


async def _creates(connection: Connection, on_disk: int) -> None:
    await _first(connection, on_disk)
    await connection.execute("CREATE TABLE made (id INTEGER PRIMARY KEY)")


async def _creates_then_breaks(connection: Connection, on_disk: int) -> None:
    await _creates(connection, on_disk)
    await connection.execute("INSERT INTO kept (name) VALUES ('by the step')")
    raise _Broken


async def _drops_then_breaks(connection: Connection, on_disk: int) -> None:
    await connection.execute("DROP TABLE kept")
    raise _Broken


async def _breaks(connection: Connection, on_disk: int) -> None:
    raise _Broken


async def _start(path: Path, components: dict[str, tuple[int, Step]]) -> None:
    db_module._REGISTRY.clear()
    db_module._INVARIANTS.clear()
    for name, (version, step) in components.items():
        register_schema_initializer(name, version, step)
    database = Database(path)
    await database.connect()
    try:
        await database.initialize_schema()
    finally:
        await database.close()


def _as_it_stands(path: Path) -> tuple[dict[str, int], set[str], list[str]]:
    """Each recorded version, the tables there, and the rows of `kept`, read raw."""
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        versions = dict(connection.execute("SELECT component, version FROM schema_version"))
        tables = {
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_schema WHERE type = 'table' AND name IN ('kept', 'made')"
            )
        }
        rows = (
            [str(row[0]) for row in connection.execute("SELECT name FROM kept ORDER BY id")]
            if "kept" in tables
            else []
        )
    finally:
        connection.close()
    return versions, tables, rows


async def test_a_table_a_failed_step_created_is_gone_and_the_next_start_steps_once(
    tmp_path: Path,
) -> None:
    path = tmp_path / "library.sqlite3"
    await _start(path, {"pages": (1, _first)})
    before = _as_it_stands(path)
    assert before == ({"pages": 1}, {"kept"}, ["before"])

    with pytest.raises(_Broken):
        await _start(path, {"pages": (2, _creates_then_breaks)})

    assert _as_it_stands(path) == before

    await _start(path, {"pages": (2, _creates)})

    assert _as_it_stands(path) == ({"pages": 2}, {"kept", "made"}, ["before"])


async def test_a_table_a_failed_step_dropped_is_still_there_with_its_rows(tmp_path: Path) -> None:
    path = tmp_path / "library.sqlite3"
    await _start(path, {"pages": (1, _first)})
    before = _as_it_stands(path)

    with pytest.raises(_Broken):
        await _start(path, {"pages": (2, _drops_then_breaks)})

    assert _as_it_stands(path) == before == ({"pages": 1}, {"kept"}, ["before"])


async def test_a_component_stepped_before_the_failing_one_goes_back_with_it(
    tmp_path: Path,
) -> None:
    path = tmp_path / "library.sqlite3"
    calls: list[int] = []

    async def counted(connection: Connection, on_disk: int) -> None:
        calls.append(on_disk)
        await _creates(connection, on_disk)

    async def nothing(connection: Connection, on_disk: int) -> None:
        return None

    await _start(path, {"pages": (1, _first), "second": (1, nothing)})
    before = _as_it_stands(path)
    assert before == ({"pages": 1, "second": 1}, {"kept"}, ["before"])

    with pytest.raises(_Broken):
        await _start(path, {"pages": (2, counted), "second": (2, _breaks)})

    assert calls == [1]
    assert _as_it_stands(path) == before

    await _start(path, {"pages": (2, counted), "second": (2, nothing)})

    assert calls == [1, 1]
    assert _as_it_stands(path) == ({"pages": 2, "second": 2}, {"kept", "made"}, ["before"])
