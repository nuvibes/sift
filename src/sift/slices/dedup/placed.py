# SPDX-License-Identifier: AGPL-3.0-or-later
"""The groups as the files still in the library make them.

A library folder removed from Sift leaves its files' rows, their pairs and every answer given, so
adding it back restores them; a scan compares only files whose fingerprint moved, and would not find
those pairs again. So the pairs stay, and the ones with a file that has no place left are taken out
here, before anything is counted. A file marked missing (a drive unplugged) still has its place."""

from __future__ import annotations

import json
from collections.abc import Sequence
from functools import partial

from sift.kernel.changes import About, mark_of
from sift.kernel.content.duplicates import DuplicateReads
from sift.kernel.db import Database, Row
from sift.kernel.memo import MarkedMemo
from sift.kernel.threads import in_turn
from sift.slices.dedup.dials import Dials
from sift.slices.dedup.grouping import DEFAULT_MAX_GROUP, Group, PairRow, group_pairs

#: The waiting pairs with a file that has no place left. From the kept list of those files, so it
#: costs what has left rather than every pair; the unary + keeps each lookup on the file's index.
_LEFT = """
SELECT c.id FROM placeless_assets p
 CROSS JOIN dedup_candidates c ON c.asset_a = p.asset_id AND +c.status = 'pending'
UNION
SELECT c.id FROM placeless_assets p
 CROSS JOIN dedup_candidates c ON c.asset_b = p.asset_id AND +c.status = 'pending'
"""

_PAIRS = """
SELECT id, asset_a, asset_b, method, distance FROM dedup_candidates
 WHERE id IN (SELECT value FROM json_each(?))
 ORDER BY distance, id
"""

#: Every write that gives a file a place or takes its last one announces one of these.
_FILES_MOVE = (About.LIBRARY, About.ARRIVALS)

#: Answers kept: the one now, for a few sets of dials.
_KEPT = 4


class Placed:
    """The pairs that left with their files, and the groups without them, each worked out once
    until files move."""

    def __init__(self, database: Database, reads: DuplicateReads) -> None:
        self._db = database
        self._reads = reads
        self._left: MarkedMemo[frozenset[str]] = MarkedMemo(kept=_KEPT)
        self._groups: MarkedMemo[list[Group]] = MarkedMemo(kept=_KEPT)

    @staticmethod
    def _at(pairs_mark: str) -> str | None:
        files = mark_of(_FILES_MOVE, pictures=False)
        return None if files is None else f"{pairs_mark}:{files}"

    async def left(self, pairs_mark: str) -> frozenset[str]:
        """The waiting pairs, whatever the dials, with a file no longer in the library."""
        return await self._left.get("left", self._at(pairs_mark), self._read_left)

    async def _read_left(self) -> frozenset[str]:
        rows = await self._db.sweep_all(_LEFT, what="pairs whose files left the library")
        return frozenset(str(row["id"]) for row in rows)

    async def groups(self, every: list[Group], dials: Dials, pairs_mark: str) -> list[Group]:
        """`every`, the groups these dials make of all the pairs, less the files that left."""
        # The mark before the read, so files that move meanwhile are read again.
        at = self._at(pairs_mark)
        left = await self.left(pairs_mark)
        if not left:
            return every
        return await self._groups.get(dials, at, partial(self._without, every, left, dials))

    async def _without(
        self, every: Sequence[Group], left: frozenset[str], dials: Dials
    ) -> list[Group]:
        torn = await in_turn(_torn, every, left)
        remade: dict[int, list[Group]] = {}
        if any(torn.values()):
            rows = await self._db.sweep_all(
                _PAIRS,
                (json.dumps([one for pairs in torn.values() for one in pairs]),),
                what="near-duplicate pairs",
            )
            sides = sorted({str(row[side]) for row in rows for side in ("asset_a", "asset_b")})
            facts = await self._reads.measures_of(sides)
            by_id = {str(row["id"]): _pair_of(row) for row in rows}
            for at, pairs in torn.items():
                mine = [by_id[one] for one in pairs if one in by_id]
                remade[at] = group_pairs(mine, facts=facts, rule=dials.rule, cap=DEFAULT_MAX_GROUP)
        # What is left of a group keeps the group's place, so the list does not move under a page.
        return [
            one
            for at, group in enumerate(every)
            for one in (remade.get(at, []) if at in torn else [group])
        ]


def _torn(every: Sequence[Group], left: frozenset[str]) -> dict[int, list[str]]:
    """Each group that lost a pair, by its place, with the pairs it still has."""
    return {
        at: [one for one in group.pairs if one not in left]
        for at, group in enumerate(every)
        if not left.isdisjoint(group.pairs)
    }


def _pair_of(row: Row) -> PairRow:
    return PairRow(
        id=row["id"],
        asset_a=row["asset_a"],
        asset_b=row["asset_b"],
        method=row["method"],
        distance=row["distance"],
    )
