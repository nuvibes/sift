# SPDX-License-Identifier: AGPL-3.0-or-later
"""How many faces of each group waiting for a name one viewer may see, off the stored per-user
counts (`viewer_entity_counts`), never a row per face; the walls of groups off the faces feature's
kept rows beside them (`face_pile_seen`, `face_pile_sizes`), never a row per group."""

from __future__ import annotations

import json
from collections.abc import Sequence

from sift.kernel.access.constraints import NO_FILTER
from sift.kernel.access.kept_counts import FILES, CountsOf, kept_counts, kept_from_counts
from sift.kernel.access.repository.assets import (
    waiting_pile_count_query,
    waiting_pile_page_query,
    waiting_pile_position_query,
)
from sift.kernel.access.repository.core import RepositoryCore
from sift.kernel.access.repository.views import _is_object_id
from sift.kernel.access.viewer import Viewer
from sift.kernel.access.visibility import WAITING_FACES_KIND
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.kernel.sql_splice import splice

#: The faces of a group this viewer may see: the stored count, less what their vault holds back
#: unless it reveals it. The reading `waiting_pile_page_query` makes.
_SEEN = "c.permitted - CASE WHEN :reveal = 1 THEN 0 ELSE c.concealed END"

# The faces feature keeps these two from the counts by triggers, so they hold what the counts hold.
_GROUPS_SEEN = (
    "(SELECT c.user_id, c.object_id AS pile_id, fp.status, c.permitted AS open,"  # noqa: S608
    " c.permitted - c.concealed AS shut, fp.mostly_weak AS weak"
    " FROM {{KEPT}} c JOIN face_piles fp ON fp.id = c.object_id"
    " WHERE c.user_id = :viewer AND c.kind = '" + WAITING_FACES_KIND + "')"
)
_GROUPS_BY_SIZE = (
    "(SELECT g.user_id, g.status, r.value AS revealed,"  # noqa: S608
    " CASE r.value WHEN 1 THEN g.open ELSE g.shut END AS seen, COUNT(*) AS piles"
    " FROM " + _GROUPS_SEEN + " g CROSS JOIN json_each('[0,1]') r"
    " WHERE CASE r.value WHEN 1 THEN g.open ELSE g.shut END >= 1 GROUP BY 1, 2, 3, 4)"
)
_SEEN_ROWS, _SIZES_KEPT = (
    kept_from_counts(table, made, *FILES, reader=":viewer", kind=f"'{WAITING_FACES_KIND}'")
    for table, made in (("face_pile_seen", _GROUPS_SEEN), ("face_pile_sizes", _GROUPS_BY_SIZE))
)

#: The groups of one status this viewer sees any face of, split at `:at_least`, off the kept
#: count of groups by size (`face_pile_sizes`): a row per size, never a row per group.
_SIZES = splice(
    """
SELECT COALESCE(SUM(CASE WHEN seen >= :at_least THEN piles END), 0) AS at_least,
       COALESCE(SUM(CASE WHEN seen < :at_least THEN piles END), 0) AS under
  FROM {{SIZES}}
 WHERE user_id = :viewer AND status = :pile_status AND revealed = :reveal
""",
    SIZES=_SIZES_KEPT,
)

#: How many groups a page of them pages through, off the same kept sizes.
_PILES_COUNTED = splice(
    """
SELECT COALESCE(SUM(piles), 0) AS total_count
  FROM {{SIZES}}
 WHERE user_id = :viewer AND status = :pile_status AND revealed = :reveal
   AND seen >= :pile_floor AND (:pile_ceiling = 0 OR seen <= :pile_ceiling)
""",
    SIZES=_SIZES_KEPT,
)

#: One page of the groups, the most faces this viewer may see first, the id breaking ties, and the
#: groups that are mostly not faces after every other: two walks of `face_pile_seen`'s index, each in
#: this order, `{{SEEN}}` the vault's column, `{{TOP}}` the ceiling.
_WALK = """
SELECT pile_id, {{SEEN}} AS visible, weak
  FROM {{SEEN_ROWS}}
 WHERE user_id = :viewer AND status = :pile_status AND weak = {{WEAK}}
   AND {{SEEN}} >= :pile_floor{{TOP}}
"""
_PAGE = (
    _WALK.replace("{{WEAK}}", "0")
    + " UNION ALL "
    + _WALK.replace("{{WEAK}}", "1")
    + " ORDER BY weak, visible DESC, pile_id LIMIT :limit OFFSET :offset"
)

#: Where one group sits on that page's wall, counting from one: the groups of more faces off the
#: kept sizes, which for a group that is mostly not faces is every group, less the ones of that
#: kind that come after it (a few), and the groups of as many with a smaller id, off the index.
_PLACE = """
SELECT (SELECT COALESCE(SUM(z.piles), 0) FROM {{SIZES}} z
         WHERE z.user_id = :viewer AND z.status = :pile_status AND z.revealed = :reveal
           AND z.seen >= :pile_floor AND (s.weak = 1 OR z.seen > s.{{SEEN}})
           AND (:pile_ceiling = 0 OR z.seen <= :pile_ceiling))
     - (SELECT COUNT(*) FROM {{SEEN_ROWS}} w
         WHERE w.user_id = :viewer AND w.status = :pile_status AND w.weak = 1
           AND w.{{SEEN}} >= :pile_floor AND (:pile_ceiling = 0 OR w.{{SEEN}} <= :pile_ceiling)
           AND CASE s.weak WHEN 1 THEN w.{{SEEN}} <= s.{{SEEN}} ELSE w.{{SEEN}} > s.{{SEEN}} END)
     + (SELECT COUNT(*) FROM {{SEEN_ROWS}} o
         WHERE o.user_id = :viewer AND o.status = :pile_status AND o.weak = s.weak
           AND o.{{SEEN}} = s.{{SEEN}}
           AND o.pile_id < s.pile_id)
     + 1 AS position
  FROM {{SEEN_ROWS}} s
 WHERE s.user_id = :viewer AND s.pile_id = :pile_id AND s.status = :pile_status
   AND s.{{SEEN}} >= :pile_floor AND (:pile_ceiling = 0 OR s.{{SEEN}} <= :pile_ceiling)
"""

_CEILING = " AND {{SEEN}} <= :pile_ceiling"

#: The statements by whether the vault's rows count (`reveal`) and whether a ceiling binds.
_PAGES = {
    (reveal, bounded): splice(
        _PAGE, SEEN_ROWS=_SEEN_ROWS, SEEN=seen, TOP=splice(_CEILING, SEEN=seen) if bounded else ""
    )
    for reveal, seen in ((1, "open"), (0, "shut"))
    for bounded in (True, False)
}
_PLACES = {
    reveal: splice(_PLACE, SEEN_ROWS=_SEEN_ROWS, SIZES=_SIZES_KEPT, SEEN=seen)
    for reveal, seen in ((1, "open"), (0, "shut"))
}

#: The faces of each of some groups this viewer may see; a group they see none of is absent.
_SEEN_OF = splice(
    """
SELECT c.object_id AS pile_id, {{SEEN}} AS seen
  FROM json_each(:piles) p
  JOIN {{KEPT}} c
    ON c.user_id = :viewer AND c.kind = '{{KIND}}' AND c.object_id = p.value
 WHERE {{SEEN}} >= 1
""",
    KEPT=kept_counts(CountsOf.THING, *FILES, reader=":viewer", kind="'{{KIND}}'"),
    SEEN=_SEEN,
    KIND=WAITING_FACES_KIND,
)


class WaitingReads(RepositoryCore):
    """The groups of faces waiting for a name, counted as one viewer may see them."""

    async def waiting_pile_sizes(
        self, viewer: Viewer, status: str, *, at_least: int
    ) -> tuple[int, int]:
        """How many groups of `status` this viewer sees at least `at_least` faces of, and how
        many they see fewer of (but some): `waiting_pile_count` over both bounds in one read."""
        row = await self._db.fetch_one(
            _SIZES,
            {
                "viewer": viewer.id,
                "reveal": self._reveal_existence(viewer),
                "pile_status": status,
                "at_least": max(1, at_least),
            },
        )
        return (0, 0) if row is None else (int(row["at_least"]), int(row["under"]))

    async def waiting_pile_page(
        self,
        viewer: Viewer,
        status: str,
        *,
        limit: int,
        offset: int,
        floor: int = 1,
        ceiling: int = 0,
    ) -> tuple[list[tuple[str, int]], int]:
        """One page of the groups of `status` waiting, each with how many faces this viewer may
        see, the most first, and how many groups the wall holds. `floor` and `ceiling` bound a
        group by those faces; one and no ceiling is every group."""
        bound = self._pile_bounds(viewer, status, floor, ceiling)
        rows = await self._db.fetch_all(
            _PAGES[(int(bound["reveal"]), int(bound["pile_ceiling"]) > 0)],
            {**bound, "limit": max(1, min(limit, MAX_PAGE_SIZE)), "offset": max(0, offset)},
        )
        total = await self._db.fetch_one(_PILES_COUNTED, bound)
        page = [(str(row["pile_id"]), int(row["visible"])) for row in rows]
        return page, 0 if total is None else int(total["total_count"])

    async def waiting_pile_place(
        self,
        viewer: Viewer,
        status: str,
        pile_id: str,
        *,
        floor: int = 1,
        ceiling: int = 0,
    ) -> int | None:
        """How far down `waiting_pile_page`'s wall a group sits, counting from zero, or None for a
        group not there, one this viewer may see nothing of, and one outside the bounds, alike."""
        if not pile_id:
            return None
        bound = self._pile_bounds(viewer, status, floor, ceiling)
        row = await self._db.fetch_one(_PLACES[int(bound["reveal"])], {**bound, "pile_id": pile_id})
        return None if row is None else int(row["position"]) - 1

    def _pile_bounds(
        self, viewer: Viewer, status: str, floor: int, ceiling: int
    ) -> dict[str, int | str]:
        """The bindings every read of one wall of groups takes, so they bound one wall."""
        return {
            "viewer": viewer.id,
            "reveal": self._reveal_existence(viewer),
            "pile_status": status,
            "pile_floor": max(1, floor),
            "pile_ceiling": max(0, ceiling),
        }

    async def waiting_faces_of(self, viewer: Viewer, pile_ids: Sequence[str]) -> dict[str, int]:
        """How many unnamed faces of each of these groups this viewer may see, whatever the
        group's status; a group they see none of is absent."""
        wanted = list(dict.fromkeys(pile_ids))
        if not wanted:
            return {}
        rows = await self._db.fetch_all(
            _SEEN_OF,
            {
                "viewer": viewer.id,
                "reveal": self._reveal_existence(viewer),
                "piles": json.dumps(wanted),
            },
        )
        return {str(row["pile_id"]): int(row["seen"]) for row in rows}

    async def waiting_piles(
        self,
        viewer: Viewer,
        status: str,
        *,
        limit: int,
        offset: int,
        floor: int = 1,
        ceiling: int = 0,
    ) -> tuple[list[tuple[str, int]], int]:
        """One page of the groups waiting, each with how many faces this viewer may see, and the
        total, from one statement so the two agree. `floor` and `ceiling` bound a group by the faces
        this viewer may see; one and no ceiling is every group."""
        size = max(1, min(limit, MAX_PAGE_SIZE))
        rows = await self._db.fetch_all(
            waiting_pile_page_query(),
            self._waiting(viewer, status, floor, ceiling, limit=size, offset=max(0, offset)),
        )
        page = [(str(row["pile_id"]), int(row["visible"])) for row in rows]
        return page, int(rows[0]["total_count"]) if rows else 0

    async def waiting_pile_count(
        self, viewer: Viewer, status: str, *, floor: int = 1, ceiling: int = 0
    ) -> int:
        """How many groups `waiting_piles` pages through for these bounds, and nothing else."""
        rows = await self._db.fetch_all(
            waiting_pile_count_query(), self._waiting(viewer, status, floor, ceiling)
        )
        return int(rows[0]["total_count"])

    async def waiting_pile_position(
        self,
        viewer: Viewer,
        status: str,
        pile_id: str,
        *,
        floor: int = 1,
        ceiling: int = 0,
    ) -> int | None:
        """How far down that wall a group sits, counting from zero, or None: for a group not there,
        one this viewer may see nothing of, and one outside `waiting_piles`' own `floor` and
        `ceiling`, alike."""
        if not _is_object_id(pile_id):
            return None
        rows = await self._db.fetch_all(
            waiting_pile_position_query(),
            self._waiting(viewer, status, floor, ceiling, pile_id=pile_id),
        )
        return int(rows[0]["position"]) - 1 if rows else None

    def _waiting(
        self, viewer: Viewer, status: str, floor: int, ceiling: int, **more: object
    ) -> dict[str, object]:
        """The bindings every read of the groups waiting takes, so the three bound one wall;
        `more` (a page's `limit` and `offset`, a `pile_id`) is laid over them."""
        _where, bound = NO_FILTER.predicate()
        piles = {
            "pile_status": status,
            "pile_floor": max(1, floor),
            "pile_ceiling": max(0, ceiling),
        }
        reveal = self._reveal_existence(viewer)
        held = self._params(viewer, asset_id=None, reveal=reveal, limit=1, offset=0, bound=bound)
        return {**held, **piles, **more}
