# SPDX-License-Identifier: AGPL-3.0-or-later
"""The write-ahead log kept small: copied back and folded on the writer, under its lock.

One connection checkpoints, the writer, and only between its transactions: SQLite releases before
3.51.3 can lose part of a committed transaction when two connections checkpoint one log while
another commits (`db_engine`). Every other connection of the process is read-only and cannot.
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Literal

from sift.kernel.db_base import PRAGMAS, DatabaseError
from sift.kernel.db_hooks import _IN_WRITE
from sift.kernel.db_judged import _MAINTENANCE
from sift.kernel.log import get_logger

if TYPE_CHECKING:
    import aiosqlite

    from sift.kernel.db_damage import DamageWatch
    from sift.kernel.db_writer import WriteTurn

log = get_logger(__name__)
#: Said by anything that takes the writer when this task already holds it.
_INSIDE_A_WRITE = (
    "write() may not be opened inside another write(): it would wait for a lock this task already "
    "holds and never return. Hand the connection you already have down to whatever needs it, so "
    "the whole write is one transaction."
)

#: The writer's wait for a lock, put back after a fold that may not wait at all.
_BUSY_TIMEOUT = next(pragma for pragma in PRAGMAS if "busy_timeout" in pragma)
_NO_WAITING = "PRAGMA busy_timeout=0"


class LogUpkeep:
    """Mixed into `Database`: the log's own statements, which are nobody's write."""

    _write_lock: WriteTurn
    damage: DamageWatch

    def _require_writer(self) -> aiosqlite.Connection:
        raise NotImplementedError

    @asynccontextmanager
    async def _held_for_upkeep(self) -> AsyncIterator[aiosqlite.Connection]:
        """The writer's lock for one of the database's own statements, in no transaction; refused
        inside a write block, whose lock this task holds. A damaged file is never copied into."""
        if _IN_WRITE.get():
            raise DatabaseError(_INSIDE_A_WRITE)
        self.damage.refuse()
        async with self._write_lock:
            self.damage.refuse()
            yield self._require_writer()

    async def _checkpoint(
        self, mode: Literal["PASSIVE", "TRUNCATE"], *, between_writes: bool = False
    ) -> tuple[int, int, int] | None:
        """The one checkpoint in Sift, on the writer under its lock between its transactions:
        (busy, pages in the log, pages copied). PASSIVE copies what it can and waits for nothing.
        TRUNCATE also starts the log over, which needs every reader on the newest picture; it is
        offered without waiting for them, so the writer is never held behind a reader's long read.
        Most of a turn is the flush at its end, and writes queue behind it: `between_writes` starts
        one only while no write is held or waiting, and answers None otherwise."""
        statement = (
            "PRAGMA wal_checkpoint(TRUNCATE)"
            if mode == "TRUNCATE"
            else "PRAGMA wal_checkpoint(PASSIVE)"
        )
        # Taken immediately when free: nothing runs between this look and the lock.
        if between_writes and self._write_lock.locked():
            return None
        async with self._held_for_upkeep() as writer:
            token = _MAINTENANCE.set(True)
            began = time.monotonic()
            try:
                if mode == "TRUNCATE":
                    await writer.execute(_NO_WAITING)
                try:
                    cursor = await writer.execute(statement)
                    try:
                        row = await cursor.fetchone()
                    finally:
                        await cursor.close()
                finally:
                    if mode == "TRUNCATE":
                        await writer.execute(_BUSY_TIMEOUT)
            finally:
                _MAINTENANCE.reset(token)
            held_ms = round((time.monotonic() - began) * 1000, 1)
        if row is None:  # pragma: no cover (the pragma always answers)
            return 1, 0, 0
        busy, pages, copied = int(row[0]), int(row[1]), int(row[2])
        log.debug("db.log_copied", mode=mode, pages=pages, copied=copied, held_ms=held_ms)
        return busy, pages, copied

    async def copy_the_log_back(self, *, between_writes: bool = False) -> tuple[int, int] | None:
        """Copy the write-ahead log into the database: (pages in the log, pages copied), or None
        when `between_writes` found a write first. Copied in full, the next write starts the log
        over rather than grow it."""
        done = await self._checkpoint("PASSIVE", between_writes=between_writes)
        if done is None:
            return None
        _busy, pages, copied = done
        return pages, copied

    async def fold_the_log_back(self, *, between_writes: bool = False) -> tuple[bool, int]:
        """Fold the write-ahead log back into the database: (did it, pages still there).

        The pages are copied first in a turn of their own, so the turn that starts the log over has
        little left to do."""
        await self.copy_the_log_back(between_writes=between_writes)
        done = await self._checkpoint("TRUNCATE", between_writes=between_writes)
        if done is None:
            return False, -1
        busy, remaining, _copied = done
        # On success TRUNCATE reports zero for both counts, so all this can say is whether it got in.
        return busy == 0, remaining
