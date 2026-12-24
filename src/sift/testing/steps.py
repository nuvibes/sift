# SPDX-License-Identifier: AGPL-3.0-or-later
"""The engine steps a read takes, counted on a plain connection: a test's measure of a statement's
cost that no clock and no busy machine moves."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from pathlib import Path
from typing import Any

from sift.kernel.db_two_texts import Choosing


class Counted:
    """Stands where a `Database` is read from: every statement's steps, in all and one by one."""

    def __init__(self, path: Any) -> None:
        # Read only: a count never writes, and no second writer opens beside the library's own.
        self.connection = sqlite3.connect(
            f"{Path(path).absolute().as_uri()}?mode=ro", uri=True, factory=Choosing
        )
        self.connection.row_factory = sqlite3.Row
        #: Every step counted, and each statement's own, in the order asked, beside its text.
        self.steps = 0
        self.each: list[int] = []
        self.texts: list[str] = []
        # A connection's first statement reads the whole schema, about seven steps an object:
        # read here, so no statement counted below carries it.
        self.connection.execute("SELECT COUNT(*) FROM sqlite_schema").fetchall()
        self.connection.set_progress_handler(self._step, 1)

    def _step(self) -> int:
        self.steps += 1
        # A statement run on `connection` itself is counted in all and belongs to no read.
        if self.each:
            self.each[-1] += 1
        return 0

    async def fetch_all(self, statement: Any, params: Any = ()) -> list[Any]:
        self.texts.append(getattr(statement, "sql", statement))
        self.each.append(0)
        return self.connection.execute(self.texts[-1], params).fetchall()

    async def fetch_held(self, held: Any, params: Any) -> list[Any]:
        return await self.fetch_all(held, params)

    async def fetch_one(self, statement: Any, params: Any = ()) -> Any:
        rows = await self.fetch_all(statement, params)
        return rows[0] if rows else None
