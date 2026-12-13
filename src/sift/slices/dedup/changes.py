# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pairs' change list (`schema`), read by a kept grouping so a read costs what changed.

A grouping takes the list's mark before it reads the pairs, so a change landing between the two is
read again on the next read, never missed. Each changed pair is placed by its row as it is now.
"""

from __future__ import annotations

from collections.abc import Mapping

from sift.kernel.db import Database
from sift.kernel.sql_splice import splice
from sift.slices.dedup.dials import _DIALS_SHOW, Dials, _filter_params

#: More changes than this since a grouping was kept, and it groups again rather than replay them.
CHANGES_LIMIT = 5000

#: The newest mark, or the floor when the list is empty.
_MARK = (
    "SELECT MAX(COALESCE((SELECT MAX(mark) FROM dedup_pair_changes), 0),"
    " (SELECT floor FROM dedup_pair_floor WHERE id = 1)) AS mark"
)

#: Whether the list still reaches back to a mark, and how many changes it holds after it.
_REACH = (
    "SELECT (SELECT floor FROM dedup_pair_floor WHERE id = 1) AS floor,"
    " (SELECT COUNT(*) FROM (SELECT 1 FROM dedup_pair_changes WHERE mark > :mark LIMIT :limit))"
    " AS n"
)

#: Each pair changed since a mark: whether it changed while it stayed waiting, and whether these
#: dials show its row as it is now; a pair gone is not shown.
_CHANGED = splice(
    """
WITH recent AS (
  SELECT pair, kind FROM dedup_pair_changes WHERE mark > :mark ORDER BY mark LIMIT :limit
)
SELECT pair, MAX(kind) AS kind,
       COALESCE((SELECT status = 'pending' AND {{DIALS_SHOW}}
                   FROM dedup_candidates WHERE id = pair), 0) AS shown
  FROM recent
 GROUP BY pair
""",
    DIALS_SHOW=_DIALS_SHOW,
)

_LET_GO = "DELETE FROM dedup_pair_changes WHERE mark < :mark"
_RAISE_FLOOR = "UPDATE dedup_pair_floor SET floor = MAX(floor, :mark) WHERE id = 1"


class PairChanges:
    """The list's three uses: the mark a grouping is made at, what changed since, and letting go."""

    def __init__(self, database: Database) -> None:
        self._db = database

    async def mark(self) -> int:
        row = await self._db.fetch_one(_MARK)
        return 0 if row is None else int(row["mark"])

    async def changed(self, dials: Dials, mark: int) -> Mapping[str, bool] | None:
        """Each pair changed since `mark` and whether `dials` show it now; None when the list no
        longer reaches back, holds too many, or a pair changed while it stayed waiting."""
        binds = {"mark": mark, "limit": CHANGES_LIMIT + 1}
        reach = await self._db.fetch_one(_REACH, binds)
        if reach is None or mark < int(reach["floor"]) or int(reach["n"]) > CHANGES_LIMIT:
            return None
        if not int(reach["n"]):
            return {}
        rows = await self._db.fetch_all(
            _CHANGED, {**binds, **_filter_params(dials.level, dials.max_duration_gap_ms)}
        )
        if any(int(row["kind"]) == 2 for row in rows):
            return None
        return {str(row["pair"]): bool(row["shown"]) for row in rows}

    async def let_go(self, mark: int) -> None:
        """Forget the changes before a grouping just kept at `mark`; one kept before groups again."""
        async with self._db.write() as connection:
            await connection.execute(_LET_GO, {"mark": mark})
            await connection.execute(_RAISE_FLOOR, {"mark": mark})
