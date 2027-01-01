# SPDX-License-Identifier: AGPL-3.0-or-later
# quirk: SQLite before 3.51.3 can lose a commit when two connections checkpoint one log at the same time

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
_INSIDE_A_WRITE = (
    "write() may not be opened inside another write(): it would wait for a lock this task already "
    "holds and never return. Hand the connection you already have down to whatever needs it, so "
    "the whole write is one transaction."
)

_BUSY_TIMEOUT = next(pragma for pragma in PRAGMAS if "busy_timeout" in pragma)
_NO_WAITING = "PRAGMA busy_timeout=0"


class LogUpkeep:
    _write_lock: WriteTurn
    damage: DamageWatch

    def _require_writer(self) -> aiosqlite.Connection:
        raise NotImplementedError

    @asynccontextmanager
    async def _held_for_upkeep(self) -> AsyncIterator[aiosqlite.Connection]:
        if _IN_WRITE.get():
            raise DatabaseError(_INSIDE_A_WRITE)
        self.damage.refuse()
        async with self._write_lock:
            self.damage.refuse()
            yield self._require_writer()

    async def _checkpoint(
        self, mode: Literal["PASSIVE", "TRUNCATE"], *, between_writes: bool = False
    ) -> tuple[int, int, int] | None:
        statement = (
            "PRAGMA wal_checkpoint(TRUNCATE)"
            if mode == "TRUNCATE"
            else "PRAGMA wal_checkpoint(PASSIVE)"
        )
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
        if row is None:  # pragma: no cover
            return 1, 0, 0
        busy, pages, copied = int(row[0]), int(row[1]), int(row[2])
        log.debug("db.log_copied", mode=mode, pages=pages, copied=copied, held_ms=held_ms)
        return busy, pages, copied

    async def copy_the_log_back(self, *, between_writes: bool = False) -> tuple[int, int] | None:
        done = await self._checkpoint("PASSIVE", between_writes=between_writes)
        if done is None:
            return None
        _busy, pages, copied = done
        return pages, copied

    async def fold_the_log_back(self, *, between_writes: bool = False) -> tuple[bool, int]:
        await self.copy_the_log_back(between_writes=between_writes)
        done = await self._checkpoint("TRUNCATE", between_writes=between_writes)
        if done is None:
            return False, -1
        busy, remaining, _copied = done
        return busy == 0, remaining
