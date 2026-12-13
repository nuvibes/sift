# SPDX-License-Identifier: AGPL-3.0-or-later
"""Counting the writes a call opens, for the tests that hold a selection's write to paced pages."""

from __future__ import annotations

import contextlib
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


async def count_of(database: Database, sql: str, params: tuple[object, ...] = ()) -> int:
    """The one number a `SELECT COUNT(*) AS n` answers."""
    row = await database.fetch_one(sql, params)
    assert row is not None
    return int(row["n"])


def pages(items: int, size: int) -> int:
    """How many writes `items` take at `size` a page."""
    return -(-items // size)
