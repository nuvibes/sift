# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which files have been described, by which model, and what is still waiting; no assets query."""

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

#: Bounds the rows one job writes, not the work.
PAGE = 500

#: One record per file and set: a switch-over writes the new set's beside the old one's.
_MARK = """
INSERT INTO semantic_indexed (asset_id, revision, frames, indexed_at)
VALUES (?, ?, ?, ?)
ON CONFLICT(asset_id, revision) DO UPDATE SET
  frames = excluded.frames,
  indexed_at = excluded.indexed_at
"""

_FORGET = "DELETE FROM semantic_indexed WHERE asset_id = ?"

#: A batch per write, so the removal never holds the one writer for minutes.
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

#: Files from another model than the two kept, the one read and the one a switch-over writes:
#: out of every search until described again.
_COUNT_BY_OTHERS = (
    "SELECT COALESCE(SUM(files), 0) AS total FROM semantic_counts"
    " WHERE revision <> ? AND revision <> ?"
)

_ANY_BY_OTHERS = (
    "SELECT EXISTS (SELECT 1 FROM semantic_counts"
    " WHERE revision <> ? AND revision <> ? AND files > 0) AS found"
)

#: Every revision that holds anything, for the clearing of the ones no longer kept.
_REVISIONS = "SELECT revision FROM semantic_counts WHERE files > 0 OR frames > 0"

_SETTLED = "SELECT asset_id FROM semantic_indexed WHERE revision = ?"

#: Which set the library reads and which a switch-over writes beside it (`schema._CREATE_SET`).
_SET = "SELECT reading, beside FROM semantic_set WHERE id = 1"
_BEGIN = "UPDATE semantic_set SET beside = ? WHERE id = 1 AND beside IS NULL AND reading <> ?"
#: The switch itself: one row, one write, whatever the size of the library.
_SWITCH = "UPDATE semantic_set SET reading = beside, beside = NULL WHERE id = 1 AND beside = ?"
_DROP_BESIDE = "UPDATE semantic_set SET beside = NULL WHERE id = 1 AND beside = ?"
_HELD_BACK = (
    "SELECT COUNT(*) AS total FROM semantic_indexed r WHERE r.revision = ?"
    " AND NOT EXISTS (SELECT 1 FROM semantic_indexed t WHERE t.asset_id = r.asset_id"
    " AND t.revision = ?)"
)
#: The files `_HELD_BACK` counts, in an order a page can be cut from.
_HELD_BACK_IDS = (
    "SELECT r.asset_id FROM semantic_indexed r WHERE r.revision = ?"
    " AND NOT EXISTS (SELECT 1 FROM semantic_indexed t WHERE t.asset_id = r.asset_id"
    " AND t.revision = ?) ORDER BY r.asset_id"
)

#: Not described by this model since the file was last read: `describe_asset`'s own rule,
#: so a file read again after its description is owed one, and met by the Build.
_LACKS_DESCRIPTION = (
    "NOT EXISTS (SELECT 1 FROM semantic_indexed i WHERE i.asset_id = a.id AND i.revision = ?"
    " AND i.indexed_at >= COALESCE(a.probed_at, 0) * 1000)"
)

#: Described by neither of two, while a switch-over is under way.
_LACKS_BOTH = f"({_LACKS_DESCRIPTION} AND {_LACKS_DESCRIPTION})"

#: Described by this model at any time, also before the file was last read.
_EVER_DESCRIBED = (
    "EXISTS (SELECT 1 FROM semantic_indexed e WHERE e.asset_id = a.id AND e.revision = ?)"
)

#: When as well as which model: "already done" holds only for a file not read again since.
_DESCRIBED = (
    "SELECT revision, frames, indexed_at FROM semantic_indexed WHERE asset_id = ? AND revision = ?"
)

#: The earliest description of each file under any set: a tile read by either is read again.
_DESCRIBED_AT = (
    "SELECT asset_id, MIN(indexed_at) AS indexed_at FROM semantic_indexed"
    " WHERE asset_id IN (?*) GROUP BY asset_id"
)


@dataclass(frozen=True, slots=True)
class LibrarySet:
    """The set of models a library reads, and the set a switch-over is describing it with."""

    reading: str
    beside: str | None = None

    @property
    def kept(self) -> tuple[str, ...]:
        """The revisions whose descriptions are kept: every other one is cleared."""
        sets = (self.reading,) if self.beside is None else (self.reading, self.beside)
        return tuple(dict.fromkeys(weights.revision_of(one) for one in sets))


@dataclass(frozen=True, slots=True)
class Described:
    """What is on record about one file."""

    revision: str
    frames: int
    at_ms: int
    """When it was described, in milliseconds. Read because the revision alone cannot say whether
    a description is still ABOUT the file: nothing forgets one when a file's bytes are rewritten in
    place, so a caller deciding whether to describe again compares this against when the file was
    last read."""


def mark_in(run: Run, asset_id: str, *, revision: str, frames: int, at_ms: int) -> None:
    """Record a file as described, inside the caller's write (`in_one_trip`)."""
    run(_MARK, (asset_id, revision, frames, at_ms))


class Records:
    """The reads and writes of the one ordinary table this feature owns."""

    def __init__(self, database: Database) -> None:
        self._database = database

    async def mark(self, asset_id: str, *, revision: str, frames: int, at_ms: int) -> None:
        """Record that a file has been described, replacing any earlier record of it."""
        await self._database.execute(_MARK, (asset_id, revision, frames, at_ms))

    async def forget(self, asset_id: str) -> None:
        await self._database.execute(_FORGET, (asset_id,))

    async def forget_all(self, by: Actor | None = None) -> None:
        """What removing the index does to this half of it, with the act written down."""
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
        """Forget which files one set described, a batch a write. Returns how many."""
        forgotten = 0
        while True:
            async with self._database.write() as connection:
                cursor = await connection.execute(_FORGET_SOME_OF, (revision, _FORGET_BATCH))
            if not cursor.rowcount:
                return forgotten
            forgotten += int(cursor.rowcount)
            await asyncio.sleep(0)

    async def described(self, asset_id: str, revision: str) -> Described | None:
        """What is on record about one file under one set's revision."""
        row = await self._database.fetch_one(_DESCRIBED, (asset_id, revision))
        if row is None:
            return None
        return Described(
            revision=str(row["revision"]),
            frames=int(row["frames"]),
            at_ms=int(row["indexed_at"]),
        )

    async def described_at_of(self, asset_ids: Sequence[str]) -> dict[str, int]:
        """When each of these files was last described, in milliseconds; absent if never."""
        if not asset_ids:
            return {}
        sql, params = in_clause(_DESCRIBED_AT, list(asset_ids))
        rows = await self._database.fetch_all(sql, params)
        return {str(row["asset_id"]): int(row["indexed_at"]) for row in rows}

    async def describes_anything(self, revision: str) -> bool:
        """Whether this model has described any file at all. See `_ANY_DESCRIBED`."""
        return await self._database.fetch_one(_ANY_DESCRIBED, (revision,)) is not None

    async def described_count(self, revision: str) -> int:
        """How many files this model has described; an older model's numbers do not count."""
        row = await self._database.fetch_one(_COUNT_DESCRIBED, (revision,))
        return int(row["total"]) if row is not None else 0

    async def described_hidden(self, user_id: str, revision: str) -> int:
        """How many of this user's hidden files this model has described."""
        row = await self._database.fetch_one(_COUNT_DESCRIBED_HIDDEN, (user_id, revision))
        return int(row["total"]) if row is not None else 0

    async def library_set(self) -> LibrarySet:
        """The set of models this library reads, and the one a switch-over writes beside it."""
        row = await self._database.fetch_one(_SET)
        if row is None:
            return LibrarySet(reading=weights.STANDARD)
        beside = row["beside"]
        return LibrarySet(
            reading=str(row["reading"]), beside=None if beside is None else str(beside)
        )

    async def begin_beside(self, family: str) -> bool:
        """Start describing the library with `family` beside the set it reads. False when a
        switch-over is under way already, or the library reads `family`."""
        # The Smart Search pane draws the switch-over: every admin's open pane reads it again.
        async with telling(self._database, EVERY_ADMIN, About.SETTINGS) as connection:
            cursor = await connection.execute(_BEGIN, (family, family))
        return bool(cursor.rowcount)

    async def switch(self, family: str) -> bool:
        """Read `family` from now on, the set written beside: one row in one write."""
        async with telling(self._database, EVERY_ADMIN, About.SETTINGS) as connection:
            cursor = await connection.execute(_SWITCH, (family,))
        return bool(cursor.rowcount)

    async def drop_beside(self, family: str) -> bool:
        """Stop writing `family` beside; what it wrote is then cleared like any other set's."""
        async with telling(self._database, EVERY_ADMIN, About.SETTINGS) as connection:
            cursor = await connection.execute(_DROP_BESIDE, (family,))
        return bool(cursor.rowcount)

    async def held_back(self, reading: str, target: str) -> int:
        """How many files `reading` described and `target` has not, whatever keeps them from it:
        the ones a switch waits for and the ones it does not (`ContentStore.reach_of`)."""
        row = await self._database.fetch_one(_HELD_BACK, (reading, target))
        return int(row["total"]) if row is not None else 0

    async def held_back_ids(self, reading: str, target: str) -> list[str]:
        """The files `held_back` counts, by id."""
        rows = await self._database.fetch_all(_HELD_BACK_IDS, (reading, target))
        return [str(row["asset_id"]) for row in rows]

    async def names_of(self, asset_ids: Sequence[str]) -> dict[str, str]:
        """What each of these files is called now, for the ids that still exist."""
        return await names_for_assets(self._database, asset_ids)

    async def described_by_others(self, kept: Sequence[str]) -> int:
        """How many files another model than `kept`'s described, held but out of every search."""
        row = await self._database.fetch_one(_COUNT_BY_OTHERS, _two(kept))
        return int(row["total"]) if row is not None else 0

    async def any_described_by_others(self, kept: Sequence[str]) -> bool:
        """Whether `described_by_others` is above nought, without counting them."""
        row = await self._database.fetch_one(_ANY_BY_OTHERS, _two(kept))
        return row is not None and bool(row["found"])

    async def revisions_held(self) -> list[str]:
        """Every revision that holds a description or a frame."""
        return [str(row["revision"]) for row in await self._database.fetch_all(_REVISIONS)]

    def lack(self, revision: str) -> Lack:
        """Not described by this model, as a condition for the content store's library count."""
        return Lack(_LACKS_DESCRIPTION, (revision,))

    def lack_both(self, reading: str, beside: str) -> Lack:
        """Described by neither the set read nor the one a switch-over writes."""
        return Lack(_LACKS_BOTH, (reading, beside))

    def ever(self, revision: str) -> Lack:
        """Described by this model, however long ago, as a condition beside `lack`'s."""
        return Lack(_EVER_DESCRIBED, (revision,))

    async def settled_ids(self, revision: str) -> set[str]:
        """The files this model already described, compared in memory, never joined to assets."""
        rows = await self._database.fetch_all(_SETTLED, (revision,))
        return {str(row["asset_id"]) for row in rows}


def _two(kept: Sequence[str]) -> tuple[str, str]:
    """The one or two revisions kept, as the two values the statements bind."""
    return (kept[0], kept[-1])
