# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from enum import StrEnum

from sift.kernel.access.default_covers import LOOP_ART_MARKS
from sift.kernel.access.entity_facets import tag_seen
from sift.kernel.access.loop_reach import loop_shown
from sift.kernel.access.repository.walls import (
    _ORDER_AT,
    _PAGE_AT,
    _SELECT_AT,
    _cut,
    _filtered,
    _one_seam,
    _position,
    _wall,
)
from sift.kernel.access.visibility_verdict import (
    ANY_COPY_MISSING,
    CONCEALED_BY_THIS_FILE,
)
from sift.kernel.sql_splice import splice

_TAGGED = (
    "(EXISTS (SELECT 1 FROM loop_tags g WHERE g.loop_id = l.id AND g.tag_id = :loop_tag)"
    " OR EXISTS (SELECT 1 FROM asset_tags t WHERE t.asset_id = l.asset_id AND t.tag_id = :loop_tag))"
)

_VISIBLE_LOOPS = splice(
    """
WITH RECURSIVE
in_scope(grp, folder_id) AS (
  SELECT g.key, v.value FROM json_each(:folder_ids_groups) g, json_each(g.value) v
  UNION
  SELECT s.grp, f.id FROM folders f JOIN in_scope s ON f.parent_id = s.folder_id
    WHERE :folder_depth_direct = 0
)
SELECT l.id, l.asset_id, l.name, l.start_ms, l.end_ms, l.created_at, l.created_by,
       COALESCE(h.favorite, 0) AS favorite, h.rating AS rating,
       COALESCE(h.pinned, 0) AS pinned,
       COALESCE(h.view_count, 0) AS view_count,
       COALESCE(h.o_count, 0) AS o_count,
       v.concealed AS vault_hidden,
       {{CONCEALED_BY_THIS_FILE}} AS concealed_here,
       {{ANY_COPY_MISSING}} AS unreachable,
       a.media_type, a.width, a.height, a.duration_ms, a.original_filename,
       EXISTS (SELECT 1 FROM derivatives d
                WHERE d.asset_id = a.id AND d.kind = 'thumb') AS has_thumb,
       EXISTS (SELECT 1 FROM derivatives d
                WHERE d.asset_id = a.id AND d.kind = 'thumb'
                  AND json_extract(d.params, '$.at_ms') = l.start_ms) AS has_still,
       {{ART_MARKS}} AS art_marks,
       (SELECT group_concat(ordered.mark, char(31)) FROM (
          SELECT t.id || char(30) || t.name AS mark
            FROM tags t JOIN loop_tags lt ON lt.tag_id = t.id
           WHERE lt.loop_id = l.id AND {{TAG_SEEN}} ORDER BY t.name
        ) ordered) AS own_tags,
       CASE WHEN EXISTS (SELECT 1 FROM viewer_assets cv WHERE cv.asset_id = l.asset_id AND cv.user_id = :viewer AND (:reveal_named = 1 OR cv.concealed = 0)) THEN 1 ELSE 0 END AS showable,
       COUNT(*) OVER () AS total_count
  FROM loops l
  JOIN viewer_assets v ON v.asset_id = l.asset_id AND v.user_id = :viewer
  JOIN assets a ON a.id = l.asset_id
  LEFT JOIN asset_user_state h ON h.asset_id = l.asset_id AND h.user_id = :viewer
 WHERE 1 = 1
   -- The Loops asked about are named here. See `LoopsOf`.
   AND (:loop_called IS NULL
        OR v.asset_id = l.asset_id AND (
           l.name LIKE :loop_called ESCAPE '\\'
        OR a.title LIKE :loop_called ESCAPE '\\'
        OR a.original_filename LIKE :loop_called ESCAPE '\\'
        OR EXISTS (SELECT 1 FROM asset_locations fl
                    WHERE fl.asset_id = l.asset_id
                      AND fl.filename LIKE :loop_called ESCAPE '\\')))
   AND (:reveal = 1 OR v.concealed = 0)
   AND {{LOOP_SHOWN}}
   AND 1 = 1
     -- The wall's own narrowing is spliced in here. See `_filtered`.
   AND (:loop_tag IS NULL OR :is_admin = 0 OR {{TAGGED}})
   AND (:loop_tag IS NULL OR :is_admin = 1 OR v.asset_id = l.asset_id AND {{TAGGED}})
 -- The wall's chosen order: the same words every other wall is ordered by, so somebody who has
 ORDER BY
          COALESCE(h.pinned, 0) DESC,
          CASE :entity_sort WHEN 'favorite' THEN COALESCE(h.favorite, 0) END DESC,
          CASE :entity_sort WHEN 'rating' THEN COALESCE(h.rating, 0) END DESC,
          CASE :entity_sort WHEN 'name_az' THEN COALESCE(l.name, '') END COLLATE NOCASE ASC,
          CASE :entity_sort WHEN 'name_za' THEN COALESCE(l.name, '') END COLLATE NOCASE DESC,
          CASE :entity_sort WHEN 'newest' THEN l.id END DESC,
          CASE :entity_sort WHEN 'edited' THEN l.edited_at END DESC NULLS LAST,
          CASE :entity_sort WHEN 'edited' THEN l.id END DESC,
          CASE :entity_sort WHEN 'oldest' THEN l.id END ASC,
          CASE :entity_sort WHEN 'largest' THEN l.end_ms - l.start_ms END DESC,
          CASE :entity_sort WHEN 'smallest' THEN l.end_ms - l.start_ms END ASC,
          l.id DESC
 LIMIT :limit OFFSET :offset
""",
    ANY_COPY_MISSING=ANY_COPY_MISSING,
    CONCEALED_BY_THIS_FILE=CONCEALED_BY_THIS_FILE,
    TAGGED=_TAGGED,
    LOOP_SHOWN=loop_shown("l"),
    TAG_SEEN=tag_seen("t.id", "ts"),
    ART_MARKS=LOOP_ART_MARKS.format(loop="l"),
)


class LoopsOf(StrEnum):
    EVERY_FILE = "every_file"
    ONE_FILE = "one_file"
    ITSELF = "itself"


_FROM_LOOPS = "\n  JOIN viewer_assets v ON"
_ASKED = " WHERE 1 = 1\n   -- The Loops asked about are named here. See `LoopsOf`.\n"

_BY_WHICH = {
    LoopsOf.EVERY_FILE: ("\n  CROSS JOIN viewer_assets v ON", " WHERE 1 = 1\n"),
    LoopsOf.ONE_FILE: (
        _FROM_LOOPS,
        " WHERE v.asset_id = :loop_asset_id AND l.asset_id = :loop_asset_id\n",
    ),
    LoopsOf.ITSELF: (_FROM_LOOPS, " WHERE l.id = :loop_id\n"),
}


def _asking(which: LoopsOf) -> str:
    joined, asked = _BY_WHICH[which]
    statement = _one_seam(_VISIBLE_LOOPS, "_VISIBLE_LOOPS", _FROM_LOOPS, joined)
    return _one_seam(statement, "_VISIBLE_LOOPS", _ASKED, asked)


_TOTAL = "COUNT(*) OVER () AS total_count"

_LOOPS = {which: _wall(_asking(which), "_VISIBLE_LOOPS") for which in LoopsOf}
_PAGED = _LOOPS[LoopsOf.ITSELF]
_DRAWN = _one_seam(_PAGED.columns, "_VISIBLE_LOOPS", _TOTAL, "pg.total_count AS total_count")
_POSITIONS = {which: _position(wall) for which, wall in _LOOPS.items()}


def loops_query(where: str, which: LoopsOf = LoopsOf.EVERY_FILE) -> str:
    wall = _LOOPS[which]
    head, rest = _cut(wall.body, "_VISIBLE_LOOPS")
    return (
        wall.ctes
        + "\n, paged(loop_id, total_count) AS MATERIALIZED (\nSELECT l.id, COUNT(*) OVER ()"
        + wall.from_at
        + _filtered(head, rest, where)
        + _ORDER_AT
        + wall.order
        + _PAGE_AT
        + ")"
        + _SELECT_AT
        + _DRAWN
        + "\n  FROM paged pg\n  CROSS JOIN "
        + _PAGED.source
        + _PAGED.body.replace("l.id = :loop_id", "l.id = pg.loop_id")
        + _ORDER_AT
        + _PAGED.order
        + _PAGED.tail
    )


def loops_position(where: str, which: LoopsOf = LoopsOf.EVERY_FILE) -> str:
    head, rest = _cut(_POSITIONS[which], "_POSITIONS")
    return _filtered(head, rest, where)
