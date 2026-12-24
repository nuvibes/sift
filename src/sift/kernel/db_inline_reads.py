# SPDX-License-Identifier: AGPL-3.0-or-later
"""The inline lane: point reads run on the event loop itself where this machine is fast enough."""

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
    """The one connection point reads use on the loop's own thread, and when a read may take it."""

    path: Path
    _point: Choosing | None
    _point_thread: int | None
    _point_read_seconds: float
    _point_cookie: int | None
    _point_parsing: asyncio.Task[None] | None

    async def _decide_where_point_reads_run(self) -> None:
        """Time this machine, and open the inline connection only if it earns one: timed on a
        thread, opened here on the loop's own thread that will use it. No half-on state."""
        self._point_read_seconds = await asyncio.to_thread(time_a_point_read, self.path)
        if self._point_read_seconds > POINT_READ_LIMIT_SECONDS:
            return
        # Not tied to this thread: its schema is parsed on a thread (`_parse_point_schema`).
        # Read-only at the file, so it can never write, nor checkpoint the log (`db_upkeep`).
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
        # Sealed shut as well as refused by `_refuse_writes`, so no form of write can pass.
        connection.execute("PRAGMA query_only=ON")
        cell = _counting_cell(connection)
        if cell is not None:
            connection.set_progress_handler(_step_counter(cell), STEP_EVERY)
        self._point = connection
        self._point_thread = threading.get_ident()
        await self._parse_point_schema(connection)

    @property
    def point_reads_inline(self) -> bool:
        """Whether point reads run on the event loop on this machine. Shown on the health screen:
        an admin comparing two installs has to be able to see which of them is which."""
        return self._point is not None

    @property
    def point_read_seconds(self) -> float:
        """What one bounded read of this database measured at start-up, in seconds."""
        return self._point_read_seconds

    def _inline(self, statement: str | PointRead, params: Params = ()) -> sqlite3.Connection | None:
        """The connection this statement may run on right here, or None to hand it to a thread: a
        declared point read, a connection that exists, on its own thread, schema current, and of
        two texts (`db_two_texts`) the one that seeks: the other reads every file owed."""
        if not isinstance(statement, PointRead):
            return None
        if self._point is None:
            return None
        if threading.get_ident() != self._point_thread:
            return None
        if self._point_parsing is not None:
            return None
        # A schema behind the file's would parse whole on the loop; the cookie read parses nothing,
        # so the read that finds it moved goes to a thread, and so does the parse.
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
        """Bring the inline connection's schema up to the file's, on a thread, while `_inline`
        sends every read elsewhere. The cookie is read first, so a schema moved meanwhile is
        parsed again. `close` waits for a parse in flight, so the connection outlives it."""
        try:
            self._point_cookie = await asyncio.to_thread(_parse_the_schema, point)
        except sqlite3.Error as error:
            log.warning("db.point_schema_unread", detail=str(error))
        finally:
            self._point_parsing = None
