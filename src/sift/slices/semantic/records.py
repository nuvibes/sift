# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass

from sift.kernel.access.arrivals import HIDDEN_FILES
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling
from sift.kernel.content import Lack
from sift.kernel.content.dashboard_names import names_for_assets
from sift.kernel.db import Database, in_clause
from sift.kernel.db_judged import Run
from sift.kernel.ledger import Actor, record_event
from sift.kernel.sql_splice import splice
from sift.kernel.vocabulary import Subject
from sift.slices.semantic import weights
from sift.slices.semantic.settings import ENABLED_KEY

PAGE = 500

_MARK = """
INSERT INTO semantic_indexed (asset_id, revision, frames, indexed_at)
VALUES (?, ?, ?, ?)
ON CONFLICT(asset_id, revision) DO UPDATE SET
  frames = excluded.frames,
  indexed_at = excluded.indexed_at
"""

_FORGET = "DELETE FROM semantic_indexed WHERE asset_id = ?"

_FORGET_SOME = (
    "DELETE FROM semantic_indexed WHERE rowid IN (SELECT rowid FROM semantic_indexed LIMIT ?)"
)
_FORGET_SOME_OF = (
    "DELETE FROM semantic_indexed WHERE rowid IN"
    " (SELECT rowid FROM semantic_indexed WHERE revision = ? LIMIT ?)"
)
_FORGET_BATCH = 500

_COUNT_DESCRIBED = "SELECT files AS total FROM semantic_counts WHERE revision = ?"

_COUNT_DESCRIBED_HIDDEN = splice(
    "SELECT COUNT(*) AS total FROM ({{HIDDEN}}) h"
    " CROSS JOIN semantic_indexed s ON s.asset_id = h.asset_id AND s.revision = ?",
    HIDDEN=HIDDEN_FILES,
)

_ANY_DESCRIBED = "SELECT 1 AS found FROM semantic_indexed WHERE revision = ? LIMIT 1"

_COUNT_BY_OTHERS = (
    "SELECT COALESCE(SUM(files), 0) AS total FROM semantic_counts"
    " WHERE revision <> ? AND revision <> ?"
)

_ANY_BY_OTHERS = (
    "SELECT EXISTS (SELECT 1 FROM semantic_counts"
    " WHERE revision <> ? AND revision <> ? AND files > 0) AS found"
)

_REVISIONS = "SELECT revision FROM semantic_counts WHERE files > 0 OR frames > 0"

_SETTLED = "SELECT asset_id FROM semantic_indexed WHERE revision = ?"

_SET = "SELECT reading, beside FROM semantic_set WHERE id = 1"
_BEGIN = "UPDATE semantic_set SET beside = ? WHERE id = 1 AND beside IS NULL AND reading <> ?"
_SWITCH = "UPDATE semantic_set SET reading = beside, beside = NULL WHERE id = 1 AND beside = ?"
_DROP_BESIDE = "UPDATE semantic_set SET beside = NULL WHERE id = 1 AND beside = ?"
_HELD_BACK = (
    "SELECT COUNT(*) AS total FROM semantic_indexed r WHERE r.revision = ?"
    " AND NOT EXISTS (SELECT 1 FROM semantic_indexed t WHERE t.asset_id = r.asset_id"
    " AND t.revision = ?)"
)
_HELD_BACK_IDS = (
    "SELECT r.asset_id FROM semantic_indexed r WHERE r.revision = ?"
    " AND NOT EXISTS (SELECT 1 FROM semantic_indexed t WHERE t.asset_id = r.asset_id"
    " AND t.revision = ?) ORDER BY r.asset_id"
)

_LACKS_DESCRIPTION = (
    "NOT EXISTS (SELECT 1 FROM semantic_indexed i WHERE i.asset_id = a.id AND i.revision = ?"
    " AND i.indexed_at >= COALESCE(a.probed_at, 0) * 1000)"
)

_LACKS_BOTH = f"({_LACKS_DESCRIPTION} AND {_LACKS_DESCRIPTION})"

_NEVER_DESCRIBED = "NOT EXISTS (SELECT 1 FROM semantic_indexed e WHERE e.asset_id = a.id)"

_DESCRIBED = (
    "SELECT revision, frames, indexed_at FROM semantic_indexed WHERE asset_id = ? AND revision = ?"
)

_DESCRIBED_AT = (
    "SELECT asset_id, MIN(indexed_at) AS indexed_at FROM semantic_indexed"
    " WHERE asset_id IN (?*) GROUP BY asset_id"
)


@dataclass(frozen=True, slots=True)
class LibrarySet:
    reading: str
    beside: str | None = None

    @property
    def kept(self) -> tuple[str, ...]:
        sets = (self.reading,) if self.beside is None else (self.reading, self.beside)
        return tuple(dict.fromkeys(weights.revision_of(one) for one in sets))


@dataclass(frozen=True, slots=True)
class Described:
    revision: str
    frames: int
    at_ms: int


def mark_in(run: Run, asset_id: str, *, revision: str, frames: int, at_ms: int) -> None:
    run(_MARK, (asset_id, revision, frames, at_ms))


class Records:
    def __init__(self, database: Database) -> None:
        self._database = database

    async def mark(self, asset_id: str, *, revision: str, frames: int, at_ms: int) -> None:
        await self._database.execute(_MARK, (asset_id, revision, frames, at_ms))

    async def forget(self, asset_id: str) -> None:
        await self._database.execute(_FORGET, (asset_id,))

    async def forget_all(self, by: Actor | None = None) -> None:
        while True:
            async with self._database.write() as connection:
                cursor = await connection.execute(_FORGET_SOME, (_FORGET_BATCH,))
            if not cursor.rowcount:
                break
            await asyncio.sleep(0)
        if by is None:
            return
        async with self._database.write() as connection:
            await record_event(
                connection,
                actor=by,
                verb="forgot",
                subject=Subject(kind="setting", id=ENABLED_KEY, name="Smart Search"),
            )

    async def forget_revision(self, revision: str) -> int:
        forgotten = 0
        while True:
            async with self._database.write() as connection:
                cursor = await connection.execute(_FORGET_SOME_OF, (revision, _FORGET_BATCH))
            if not cursor.rowcount:
                return forgotten
            forgotten += int(cursor.rowcount)
            await asyncio.sleep(0)

    async def described(self, asset_id: str, revision: str) -> Described | None:
        row = await self._database.fetch_one(_DESCRIBED, (asset_id, revision))
        if row is None:
            return None
        return Described(
            revision=str(row["revision"]),
            frames=int(row["frames"]),
            at_ms=int(row["indexed_at"]),
        )

    async def described_at_of(self, asset_ids: Sequence[str]) -> dict[str, int]:
        if not asset_ids:
            return {}
        sql, params = in_clause(_DESCRIBED_AT, list(asset_ids))
        rows = await self._database.fetch_all(sql, params)
        return {str(row["asset_id"]): int(row["indexed_at"]) for row in rows}

    async def describes_anything(self, revision: str) -> bool:
        return await self._database.fetch_one(_ANY_DESCRIBED, (revision,)) is not None

    async def described_count(self, revision: str) -> int:
        row = await self._database.fetch_one(_COUNT_DESCRIBED, (revision,))
        return int(row["total"]) if row is not None else 0

    async def described_hidden(self, user_id: str, revision: str) -> int:
        row = await self._database.fetch_one(_COUNT_DESCRIBED_HIDDEN, (user_id, revision))
        return int(row["total"]) if row is not None else 0

    async def library_set(self) -> LibrarySet:
        row = await self._database.fetch_one(_SET)
        if row is None:
            return LibrarySet(reading=weights.STANDARD)
        beside = row["beside"]
        return LibrarySet(
            reading=str(row["reading"]), beside=None if beside is None else str(beside)
        )

    async def begin_beside(self, family: str) -> bool:
        async with telling(self._database, EVERY_ADMIN, About.SETTINGS) as connection:
            cursor = await connection.execute(_BEGIN, (family, family))
        return bool(cursor.rowcount)

    async def switch(self, family: str) -> bool:
        async with telling(self._database, EVERY_ADMIN, About.SETTINGS) as connection:
            cursor = await connection.execute(_SWITCH, (family,))
        return bool(cursor.rowcount)

    async def drop_beside(self, family: str) -> bool:
        async with telling(self._database, EVERY_ADMIN, About.SETTINGS) as connection:
            cursor = await connection.execute(_DROP_BESIDE, (family,))
        return bool(cursor.rowcount)

    async def held_back(self, reading: str, target: str) -> int:
        row = await self._database.fetch_one(_HELD_BACK, (reading, target))
        return int(row["total"]) if row is not None else 0

    async def held_back_ids(self, reading: str, target: str) -> list[str]:
        rows = await self._database.fetch_all(_HELD_BACK_IDS, (reading, target))
        return [str(row["asset_id"]) for row in rows]

    async def names_of(self, asset_ids: Sequence[str]) -> dict[str, str]:
        return await names_for_assets(self._database, asset_ids)

    async def described_by_others(self, kept: Sequence[str]) -> int:
        row = await self._database.fetch_one(_COUNT_BY_OTHERS, _two(kept))
        return int(row["total"]) if row is not None else 0

    async def any_described_by_others(self, kept: Sequence[str]) -> bool:
        row = await self._database.fetch_one(_ANY_BY_OTHERS, _two(kept))
        return row is not None and bool(row["found"])

    async def revisions_held(self) -> list[str]:
        return [str(row["revision"]) for row in await self._database.fetch_all(_REVISIONS)]

    def lack(self, revision: str) -> Lack:
        return Lack(_LACKS_DESCRIPTION, (revision,))

    def lack_both(self, reading: str, beside: str) -> Lack:
        return Lack(_LACKS_BOTH, (reading, beside))

    def never(self) -> Lack:
        return Lack(_NEVER_DESCRIBED)

    async def settled_ids(self, revision: str) -> set[str]:
        rows = await self._database.fetch_all(_SETTLED, (revision,))
        return {str(row["asset_id"]) for row in rows}


def _two(kept: Sequence[str]) -> tuple[str, str]:
    return (kept[0], kept[-1])
