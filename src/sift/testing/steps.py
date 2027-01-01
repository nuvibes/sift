# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from pathlib import Path
from typing import Any

from sift.kernel.db_two_texts import Choosing


class Counted:
    def __init__(self, path: Any) -> None:
        self.connection = sqlite3.connect(
            f"{Path(path).absolute().as_uri()}?mode=ro", uri=True, factory=Choosing
        )
        self.connection.row_factory = sqlite3.Row
        self.steps = 0
        self.each: list[int] = []
        self.texts: list[str] = []
        self.connection.execute("SELECT COUNT(*) FROM sqlite_schema").fetchall()
        self.connection.set_progress_handler(self._step, 1)

    def _step(self) -> int:
        self.steps += 1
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
