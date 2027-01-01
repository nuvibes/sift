# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time
from collections.abc import Callable

from sift.kernel.access import Repository
from sift.kernel.db import Database

_NAME = "SELECT name FROM photo_sets WHERE id = ?"


class PhotoSetServiceBase:
    def __init__(
        self,
        database: Database,
        access: Repository,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._db = database
        self._access = access
        self._clock = clock

    @property
    def database(self) -> Database:
        return self._db

    def _now(self) -> int:
        return int(self._clock())

    async def _name_of(self, photo_set_id: str) -> str | None:
        row = await self._db.fetch_one(_NAME, (photo_set_id,))
        return None if row is None else str(row["name"])
