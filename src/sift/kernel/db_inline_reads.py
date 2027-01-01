# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import sqlite3
import threading
from pathlib import Path

from sift.kernel import db_functions
from sift.kernel.db_base import PRAGMAS, Params
from sift.kernel.db_judged import STEP_EVERY, _counting_cell, _step_counter
from sift.kernel.db_library import _read_only_uri
from sift.kernel.db_readers import (
    _SCHEMA_COOKIE,
    POINT_READ_LIMIT_SECONDS,
    PointRead,
    _parse_the_schema,
    time_a_point_read,
)
from sift.kernel.db_two_texts import Choosing, is_not_empty
from sift.kernel.log import get_logger

log = get_logger(__name__)


class InlinePointReads:
    path: Path
    _point: Choosing | None
    _point_thread: int | None
    _point_read_seconds: float
    _point_cookie: int | None
    _point_parsing: asyncio.Task[None] | None

    async def _decide_where_point_reads_run(self) -> None:
        self._point_read_seconds = await asyncio.to_thread(time_a_point_read, self.path)
        if self._point_read_seconds > POINT_READ_LIMIT_SECONDS:
            return
        connection = sqlite3.connect(
            _read_only_uri(self.path),
            uri=True,
            isolation_level=None,
            check_same_thread=False,
            factory=Choosing,
        )
        connection.execute("PRAGMA trusted_schema=OFF")
        connection.row_factory = sqlite3.Row
        db_functions.register(connection)
        for pragma in PRAGMAS:
            connection.execute(pragma)
        connection.execute("PRAGMA query_only=ON")
        cell = _counting_cell(connection)
        if cell is not None:
            connection.set_progress_handler(_step_counter(cell), STEP_EVERY)
        self._point = connection
        self._point_thread = threading.get_ident()
        await self._parse_point_schema(connection)

    @property
    def point_reads_inline(self) -> bool:
        return self._point is not None

    @property
    def point_read_seconds(self) -> float:
        return self._point_read_seconds

    def _inline(self, statement: str | PointRead, params: Params = ()) -> sqlite3.Connection | None:
        if not isinstance(statement, PointRead):
            return None
        if self._point is None:
            return None
        if threading.get_ident() != self._point_thread:
            return None
        if self._point_parsing is not None:
            return None
        # quirk: SQLite parses a changed schema inside the next statement run, but not for PRAGMA schema_version
        cookie = int(self._point.execute(_SCHEMA_COOKIE).fetchone()[0])
        if cookie != self._point_cookie:
            self._point_parsing = asyncio.get_running_loop().create_task(
                self._parse_point_schema(self._point)
            )
            return None
        if is_not_empty(self._point, statement.sql, params):
            return None
        return self._point

    async def _parse_point_schema(self, point: sqlite3.Connection) -> None:
        try:
            self._point_cookie = await asyncio.to_thread(_parse_the_schema, point)
        except sqlite3.Error as error:
            log.warning("db.point_schema_unread", detail=str(error))
        finally:
            self._point_parsing = None
