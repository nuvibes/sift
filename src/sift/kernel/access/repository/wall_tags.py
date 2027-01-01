# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.access.kept_counts import BYTES, FILES, LENGTHS, CountsOf, kept_counts
from sift.kernel.access.repository.walls import (
    _NOTHING,
    _cut,
    _filtered,
    _narrowed,
    _one_seam,
    _position,
    _position_in,
    _row_narrowed,
    _wall,
    _with_stored_counts,
    hidden_by,
    locked_tile,
    one_row,
    ordered,
    plain_total,
    shown,
)
from sift.kernel.sql_splice import splice

_VISIBLE_TAGS = splice(
    """
WITH RECURSIVE
in_scope(grp, folder_id) AS (
  SELECT g.key, v.value FROM json_each(:folder_ids_groups) g, json_each(g.value) v
  UNION
  SELECT s.grp, f.id FROM folders f JOIN in_scope s ON f.parent_id = s.folder_id
    WHERE :folder_depth_direct = 0
),
counted(tag_id, asset_count, size_bytes, duration_ms) AS (
  SELECT t.tag_id, COUNT(*),
         COALESCE(SUM(CASE WHEN :reveal_named = 1 OR v.concealed = 0 THEN a.size_bytes END), 0),
         COALESCE(SUM(CASE WHEN :reveal_named = 1 OR v.concealed = 0 THEN a.duration_ms END), 0)
    FROM asset_tags t
    CROSS JOIN viewer_assets v ON v.asset_id = t.asset_id AND v.user_id = :viewer
    JOIN assets a ON a.id = t.asset_id
   WHERE (:reveal = 1 OR v.concealed = 0)
     AND 1 = 1
     -- The wall's own narrowing is spliced in here. See `_filtered`.
   GROUP BY t.tag_id
),
whole(tag_id, asset_count, size_bytes, duration_ms) AS (
  SELECT c.object_id, c.permitted - CASE WHEN :reveal = 1 THEN 0 ELSE c.concealed END,
         c.permitted_bytes - CASE WHEN :reveal_named = 1 THEN 0 ELSE c.concealed_bytes END,
         c.permitted_ms - CASE WHEN :reveal_named = 1 THEN 0 ELSE c.concealed_ms END
    FROM {{KEPT}} c
   WHERE c.user_id = :viewer AND c.kind = 'tag'
)
SELECT t.id, CASE WHEN {{LOCKED}} THEN '' ELSE t.name END AS name,
       {{LOCKED}} AS locked, COALESCE(h.hidden, 0) AS vault, t.created_at,
       t.keep_local AS keep_local,
       t.keep_from_swaps AS keep_from_swaps,
       COALESCE(h.favorite, 0) AS favorite, h.rating AS rating,
       COALESCE(h.pinned, 0) AS pinned,
       COALESCE(CASE WHEN :count_narrowed = 1 THEN c.asset_count ELSE w.asset_count END, 0)
         AS asset_count,
       COALESCE(CASE WHEN :count_narrowed = 1 THEN c.size_bytes ELSE w.size_bytes END, 0)
         AS size_bytes,
       CASE WHEN NOT {{LOCKED}} AND EXISTS (SELECT 1 FROM viewer_assets cv WHERE cv.asset_id = t.cover_asset_id AND cv.user_id = :viewer AND (:reveal_named = 1 OR cv.concealed = 0))
            THEN t.cover_asset_id END AS cover_asset_id,
       CASE WHEN {{LOCKED}} THEN NULL ELSE t.cover_upload_id END AS cover_upload_id,
       t.cover_frame AS cover_frame,
       CASE WHEN NOT {{LOCKED}} AND EXISTS (SELECT 1 FROM viewer_assets cv WHERE cv.asset_id = t.cover_asset_id AND cv.user_id = :viewer AND (:reveal_named = 1 OR cv.concealed = 0))
            THEN t.cover_at_ms END AS cover_at_ms,
       CASE WHEN :prefix = '' OR t.name LIKE :like ESCAPE '\\' THEN NULL ELSE
         (SELECT ta.alias FROM tag_aliases ta
           WHERE ta.tag_id = t.id AND ta.alias LIKE :like ESCAPE '\\'
           ORDER BY ta.alias COLLATE NOCASE LIMIT 1) END AS matched_alias,
       CASE WHEN {{LOCKED}} THEN NULL ELSE
         (SELECT pt.id FROM tags pt WHERE pt.id = t.parent_id AND {{PARENT_SHOWN}}) END AS parent_id,
       CASE WHEN {{LOCKED}} THEN NULL ELSE
         (SELECT pt.name FROM tags pt
           LEFT JOIN tag_user_state ph ON ph.tag_id = pt.id AND ph.user_id = :viewer
           WHERE pt.id = t.parent_id AND (:reveal_named = 1 OR COALESCE(ph.hidden, 0) = 0)
             AND {{PARENT_SHOWN}})
         END AS parent_name,
       COUNT(*) OVER () AS total_count
  FROM tags t
  LEFT JOIN counted c ON c.tag_id = t.id
  LEFT JOIN whole w ON w.tag_id = t.id
  LEFT JOIN tag_user_state h ON h.tag_id = t.id AND h.user_id = :viewer
 WHERE (:tag_id IS NULL OR t.id = :tag_id)
   AND (:prefix = '' OR (CASE WHEN {{SHOWN}} THEN (t.name LIKE :like ESCAPE '\\'
        OR EXISTS (SELECT 1 FROM tag_aliases ta
                    WHERE ta.tag_id = t.id AND ta.alias LIKE :like ESCAPE '\\')) ELSE 0 END))
   AND (:reveal_named = 1 OR COALESCE(h.hidden, 0) = 0)
   AND (:list_empty = 1 OR COALESCE(c.asset_count, 0) > 0)
   AND NOT ({{LOCKED}} AND :prefix <> '')
   AND 1 = 1
   -- The wall's own ROW narrowing is spliced in here. See `_row_narrowed`.
 -- The wall's chosen order, written out here rather than shared with the queries above.
 ORDER BY COALESCE(h.pinned, 0) DESC,
          CASE :entity_sort WHEN 'favorite' THEN COALESCE(h.favorite, 0) END DESC,
          CASE :entity_sort WHEN 'rating' THEN COALESCE(h.rating, 0) END DESC,
          CASE :entity_sort WHEN 'name_az' THEN CASE WHEN {{LOCKED}} THEN NULL ELSE COALESCE(t.name_sort, t.name) END END ASC NULLS LAST,
          CASE :entity_sort WHEN 'name_za' THEN CASE WHEN {{LOCKED}} THEN NULL ELSE COALESCE(t.name_sort, t.name) END END DESC,
          CASE :entity_sort WHEN 'newest' THEN t.id END DESC,
          CASE :entity_sort WHEN 'edited' THEN CASE WHEN {{LOCKED}} THEN NULL ELSE t.edited_at END END DESC NULLS LAST,
          CASE :entity_sort WHEN 'edited' THEN t.id END DESC,
          CASE :entity_sort WHEN 'oldest' THEN t.id END ASC,
          CASE :entity_sort WHEN 'largest' THEN
            COALESCE(CASE WHEN :count_narrowed = 1 THEN c.asset_count ELSE w.asset_count END, 0)
          END DESC,
          CASE :entity_sort WHEN 'smallest' THEN
            COALESCE(CASE WHEN :count_narrowed = 1 THEN c.asset_count ELSE w.asset_count END, 0)
          END ASC,
          CASE :entity_sort WHEN 'largest_total' THEN
            COALESCE(CASE WHEN :count_narrowed = 1 THEN c.size_bytes ELSE w.size_bytes END, 0)
          END DESC,
          CASE :entity_sort WHEN 'smallest_total' THEN
            COALESCE(CASE WHEN :count_narrowed = 1 THEN c.size_bytes ELSE w.size_bytes END, 0)
          END ASC,
          CASE :entity_sort WHEN 'longest_total' THEN
            NULLIF(CASE WHEN :count_narrowed = 1 THEN c.duration_ms ELSE w.duration_ms END, 0)
          END DESC NULLS LAST,
          CASE :entity_sort WHEN 'shortest_total' THEN
            NULLIF(CASE WHEN :count_narrowed = 1 THEN c.duration_ms ELSE w.duration_ms END, 0)
          END ASC NULLS LAST,
          COALESCE(c.asset_count, 0) DESC, CASE WHEN {{LOCKED}} THEN NULL ELSE COALESCE(t.name_sort, t.name) END ASC NULLS LAST, t.id ASC
 LIMIT :limit OFFSET :offset
""",
    KEPT=kept_counts(CountsOf.THING, *FILES, *BYTES, *LENGTHS, reader=":viewer", kind="'tag'"),
    LOCKED=locked_tile("tag", "t"),
    SHOWN=shown("tag", "t"),
    PARENT_SHOWN=shown("tag", "pt"),
)


_TAGS_HEAD, _TAGS_ACCESS = _cut(_VISIBLE_TAGS, "_VISIBLE_TAGS")


_TAGS = _wall(_VISIBLE_TAGS, "_VISIBLE_TAGS")

TAGS_POSITION = _position(_TAGS)


_TAGS_STORED = _with_stored_counts(_VISIBLE_TAGS, "_VISIBLE_TAGS")
_TAGS_POSITION_STORED = _position(_wall(_TAGS_STORED, "_TAGS_STORED"))
_TAGS_PLAIN = ordered(
    plain_total(
        _TAGS_STORED,
        "_TAGS_STORED",
        "tag",
        "tags",
        hidden_by("tag_user_state", "tag_id"),
        "tag_user_state",
    ),
    "_TAGS_PLAIN",
)

TAG_BY_ID = one_row(_TAGS_STORED, "_TAGS_STORED", "tag", "t", "tag_id")


TAGS_BY_ID = _one_seam(
    _TAGS_STORED,
    "_TAGS_STORED",
    "WHERE (:tag_id IS NULL OR t.id = :tag_id)",
    "WHERE t.id IN (SELECT value FROM json_each(:ids))",
)


def tags_query(where: str, rows: str = _NOTHING, *, plain: str | None = None) -> str:
    if not _narrowed(where):
        return _row_narrowed(
            _TAGS_PLAIN[plain] if plain and not _narrowed(rows) else _TAGS_STORED, rows
        )
    return _row_narrowed(_filtered(_TAGS_HEAD, _TAGS_ACCESS, where), rows)


def tags_position(where: str = _NOTHING, rows: str = _NOTHING) -> str:
    return _position_in(TAGS_POSITION, _TAGS_POSITION_STORED, where, rows)
