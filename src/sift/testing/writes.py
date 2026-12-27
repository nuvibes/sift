# SPDX-License-Identifier: AGPL-3.0-or-later
"""Counting the writes a call opens, for the tests that hold a selection's write to paced pages."""

from __future__ import annotations

import contextlib
import sqlite3
from collections.abc import AsyncIterator
from typing import Any

import pytest

from sift.kernel.db import Connection, Database
from sift.kernel.ids import new_id


class Writes:
    """Counts the writes opened on `database` from here on, and fails the one numbered `fail_at`
    before it begins, as a crash between two pages would."""

    def __init__(self, database: Database, monkeypatch: pytest.MonkeyPatch) -> None:
        self.opened = 0
        self.fail_at = 0
        real = database.write

        @contextlib.asynccontextmanager
        async def counted(*args: Any, **kwargs: Any) -> AsyncIterator[Connection]:
            self.opened += 1
            if self.opened == self.fail_at:
                raise RuntimeError("cut short between two pages")
            async with real(*args, **kwargs) as connection:
                yield connection

        monkeypatch.setattr(database, "write", counted)


def most_bound_values() -> int:
    """How many values this engine binds in one statement, asked of the engine itself."""
    with sqlite3.connect(":memory:") as engine:
        return engine.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER)


async def some_files(database: Database, how_many: int) -> list[str]:
    """That many picture rows, nothing else about them."""
    files = [new_id() for _ in range(how_many)]
    async with database.write() as connection:
        await connection.executemany(
            "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
            " VALUES (?, ?, 1, 'image', 0)",
            [(one, f"d-{one}") for one in files],
        )
    return files


async def every_file_hidden(database: Database, user_id: str) -> None:
    """Every file in this User's Hidden, each given a place on a disk if it has none, so what they
    are filed under is counted for them, and counted as hidden."""
    async with database.write() as connection:
        root = new_id()
        await connection.execute(
            "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'Harbor', ?, 0)",
            (root, f"/{root}"),
        )
        await connection.execute(
            "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename,"
            " first_seen_at, last_seen_at) SELECT 'at-' || a.id, a.id, ?, a.id, a.id, 0, 0"
            " FROM assets a"
            " WHERE NOT EXISTS (SELECT 1 FROM asset_locations l WHERE l.asset_id = a.id)",
            (root,),
        )
        await connection.execute(
            "INSERT INTO asset_user_state (asset_id, user_id, hidden, hidden_at, updated_at)"
            " SELECT id, ?, 1, 0, 0 FROM assets WHERE 1"
            " ON CONFLICT (asset_id, user_id) DO UPDATE SET hidden = 1",
            (user_id,),
        )


async def count_of(database: Database, sql: str, params: tuple[object, ...] = ()) -> int:
    """The one number a `SELECT COUNT(*) AS n` answers."""
    row = await database.fetch_one(sql, params)
    assert row is not None
    return int(row["n"])


def pages(items: int, size: int) -> int:
    """How many writes `items` take at `size` a page."""
    return -(-items // size)
