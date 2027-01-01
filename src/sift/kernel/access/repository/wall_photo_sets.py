# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.access.kept_counts import BYTES, FILES, LENGTHS, CountsOf, kept_counts
from sift.kernel.access.photo_sets_deleting import not_being_deleted
from sift.kernel.access.repository.walls import (
    _NOTHING,
    _cut,
    _filtered,
    _narrowed,
    _position,
    _position_in,
    _row_narrowed,
    _wall,
    _with_stored_counts,
    carries_own_tag,
    hidden_by,
    locked_tile,
    one_row,
    ordered,
    plain_total,
    shown,
)
from sift.kernel.sql_splice import splice

_VISIBLE_PHOTO_SETS = splice(
    """
WITH RECURSIVE
in_scope(grp, folder_id) AS (
  SELECT g.key, v.value FROM json_each(:folder_ids_groups) g, json_each(g.value) v
  UNION
  SELECT s.grp, f.id FROM folders f JOIN in_scope s ON f.parent_id = s.folder_id
    WHERE :folder_depth_direct = 0
),
counted(photo_set_id, item_count, size_bytes, duration_ms) AS (
  SELECT psi.photo_set_id, COUNT(*),
         COALESCE(SUM(CASE WHEN :reveal_named = 1 OR v.concealed = 0 THEN a.size_bytes END), 0),
         COALESCE(SUM(CASE WHEN :reveal_named = 1 OR v.concealed = 0 THEN a.duration_ms END), 0)
    FROM photo_set_items psi
    CROSS JOIN viewer_assets v ON v.asset_id = psi.asset_id AND v.user_id = :viewer
    JOIN assets a ON a.id = psi.asset_id
   WHERE (:reveal = 1 OR v.concealed = 0)
     AND 1 = 1
     -- The wall's own narrowing is spliced in here. See `_filtered`.
   GROUP BY psi.photo_set_id
),
whole(photo_set_id, item_count, size_bytes, duration_ms) AS (
  SELECT c.object_id, c.permitted - CASE WHEN :reveal = 1 THEN 0 ELSE c.concealed END,
         c.permitted_bytes - CASE WHEN :reveal_named = 1 THEN 0 ELSE c.concealed_bytes END,
         c.permitted_ms - CASE WHEN :reveal_named = 1 THEN 0 ELSE c.concealed_ms END
    FROM {{KEPT}} c
   WHERE c.user_id = :viewer AND c.kind = 'photo_set'
)
SELECT ps.id, CASE WHEN {{LOCKED}} THEN '' ELSE ps.name END AS name,
       {{LOCKED}} AS locked, COALESCE(h.hidden, 0) AS vault, ps.created_at,
       ps.origin, ps.folder_id,
       CASE WHEN {{LOCKED}} THEN NULL ELSE ps.origin_url END AS origin_url,
       CASE WHEN {{LOCKED}} THEN NULL ELSE ps.notes END AS notes,
       COALESCE(h.favorite, 0) AS favorite, h.rating AS rating,
       COALESCE(h.pinned, 0) AS pinned,
       CASE WHEN NOT {{LOCKED}} AND EXISTS (SELECT 1 FROM viewer_assets cv WHERE cv.asset_id = ps.cover_asset_id AND cv.user_id = :viewer AND (:reveal_named = 1 OR cv.concealed = 0))
            THEN ps.cover_asset_id END AS cover_asset_id,
       CASE WHEN {{LOCKED}} THEN NULL ELSE ps.cover_upload_id END AS cover_upload_id,
       ps.cover_frame AS cover_frame,
       CASE WHEN NOT {{LOCKED}} AND EXISTS (SELECT 1 FROM viewer_assets cv WHERE cv.asset_id = ps.cover_asset_id AND cv.user_id = :viewer AND (:reveal_named = 1 OR cv.concealed = 0))
            THEN ps.cover_at_ms END AS cover_at_ms,
       COALESCE(CASE WHEN :count_narrowed = 1 THEN n.item_count ELSE w.item_count END, 0)
         AS item_count,
       COALESCE(CASE WHEN :count_narrowed = 1 THEN n.size_bytes ELSE w.size_bytes END, 0)
         AS size_bytes,
       COUNT(*) OVER () AS total_count
  FROM photo_sets ps
  LEFT JOIN counted n ON n.photo_set_id = ps.id
  LEFT JOIN whole w ON w.photo_set_id = ps.id
  LEFT JOIN photo_set_user_state h ON h.photo_set_id = ps.id AND h.user_id = :viewer
 WHERE (:photo_set_id IS NULL OR ps.id = :photo_set_id)
   AND {{STANDS}}
   AND (:prefix = '' OR (CASE WHEN {{SHOWN}} THEN ps.name LIKE :like ESCAPE '\\' ELSE 0 END))
   AND (:reveal_named = 1 OR COALESCE(h.hidden, 0) = 0)
   AND (:list_empty = 1 OR COALESCE(n.item_count, 0) > 0
        {{OWN_TAG}})
   AND NOT ({{LOCKED}} AND :prefix <> '')
   AND 1 = 1
   -- The wall's own ROW narrowing is spliced in here. See `_row_narrowed`.
 -- The wall's chosen order. Written out rather than shared: see the tag query above, which also
 ORDER BY COALESCE(h.pinned, 0) DESC,
          CASE :entity_sort WHEN 'favorite' THEN COALESCE(h.favorite, 0) END DESC,
          CASE :entity_sort WHEN 'rating' THEN COALESCE(h.rating, 0) END DESC,
          CASE :entity_sort WHEN 'name_az' THEN CASE WHEN {{LOCKED}} THEN NULL ELSE COALESCE(ps.name_sort, ps.name) END END ASC NULLS LAST,
          CASE :entity_sort WHEN 'name_za' THEN CASE WHEN {{LOCKED}} THEN NULL ELSE COALESCE(ps.name_sort, ps.name) END END DESC,
          CASE :entity_sort WHEN 'newest' THEN ps.id END DESC,
          CASE :entity_sort WHEN 'edited' THEN CASE WHEN {{LOCKED}} THEN NULL ELSE ps.edited_at END END DESC NULLS LAST,
          CASE :entity_sort WHEN 'edited' THEN ps.id END DESC,
          CASE :entity_sort WHEN 'oldest' THEN ps.id END ASC,
          CASE :entity_sort WHEN 'largest' THEN
            COALESCE(CASE WHEN :count_narrowed = 1 THEN n.item_count ELSE w.item_count END, 0)
          END DESC,
          CASE :entity_sort WHEN 'smallest' THEN
            COALESCE(CASE WHEN :count_narrowed = 1 THEN n.item_count ELSE w.item_count END, 0)
          END ASC,
          CASE :entity_sort WHEN 'largest_total' THEN
            COALESCE(CASE WHEN :count_narrowed = 1 THEN n.size_bytes ELSE w.size_bytes END, 0)
          END DESC,
          CASE :entity_sort WHEN 'smallest_total' THEN
            COALESCE(CASE WHEN :count_narrowed = 1 THEN n.size_bytes ELSE w.size_bytes END, 0)
          END ASC,
          CASE :entity_sort WHEN 'longest_total' THEN
            NULLIF(CASE WHEN :count_narrowed = 1 THEN n.duration_ms ELSE w.duration_ms END, 0)
          END DESC NULLS LAST,
          CASE :entity_sort WHEN 'shortest_total' THEN
            NULLIF(CASE WHEN :count_narrowed = 1 THEN n.duration_ms ELSE w.duration_ms END, 0)
          END ASC NULLS LAST,
          CASE WHEN {{LOCKED}} THEN NULL ELSE COALESCE(ps.name_sort, ps.name) END ASC NULLS LAST, ps.id ASC
 LIMIT :limit OFFSET :offset
""",
    KEPT=kept_counts(
        CountsOf.THING, *FILES, *BYTES, *LENGTHS, reader=":viewer", kind="'photo_set'"
    ),
    LOCKED=locked_tile("photo_set", "ps"),
    SHOWN=shown("photo_set", "ps"),
    STANDS=not_being_deleted("ps.id"),
    OWN_TAG=carries_own_tag("photo_set_tags", "photo_set_id", "photo_set", "ps.id"),
)

_PHOTO_SETS = _wall(_VISIBLE_PHOTO_SETS, "_VISIBLE_PHOTO_SETS")

PHOTO_SETS_POSITION = _position(_PHOTO_SETS)
_PHOTO_SETS_HEAD, _PHOTO_SETS_ACCESS = _cut(_VISIBLE_PHOTO_SETS, "_VISIBLE_PHOTO_SETS")
_PHOTO_SETS_STORED = _with_stored_counts(_VISIBLE_PHOTO_SETS, "_VISIBLE_PHOTO_SETS")
_PHOTO_SETS_POSITION_STORED = _position(_wall(_PHOTO_SETS_STORED, "_PHOTO_SETS_STORED"))
_LESS_DELETING = splice(
    """
     - (SELECT COUNT(*) FROM photo_set_deleting dx
         WHERE (:list_empty = 1 OR EXISTS (SELECT 1 FROM {{KEPT}} dn
                 WHERE dn.user_id = :viewer AND dn.kind = 'photo_set'
                   AND dn.object_id = dx.photo_set_id
                   AND dn.permitted - CASE WHEN :reveal = 1 THEN 0 ELSE dn.concealed END > 0))
           AND (:reveal_named = 1 OR dx.photo_set_id NOT IN ({{HIDDEN}})))""",
    KEPT=kept_counts(
        CountsOf.THING, *FILES, reader=":viewer", kind="'photo_set'", object_id="dx.photo_set_id"
    ),
    HIDDEN=hidden_by("photo_set_user_state", "photo_set_id"),
)

_PHOTO_SETS_PLAIN = ordered(
    plain_total(
        _PHOTO_SETS_STORED,
        "_PHOTO_SETS_STORED",
        "photo_set",
        "photo_sets",
        hidden_by("photo_set_user_state", "photo_set_id"),
        "photo_set_user_state",
        adjust=_LESS_DELETING,
    ),
    "_PHOTO_SETS_PLAIN",
)

PHOTO_SET_BY_ID = one_row(
    _PHOTO_SETS_STORED, "_PHOTO_SETS_STORED", "photo_set", "ps", "photo_set_id"
)


def photo_sets_query(where: str, rows: str = _NOTHING, *, plain: str | None = None) -> str:
    if not _narrowed(where):
        return _row_narrowed(
            _PHOTO_SETS_PLAIN[plain] if plain and not _narrowed(rows) else _PHOTO_SETS_STORED, rows
        )
    return _row_narrowed(_filtered(_PHOTO_SETS_HEAD, _PHOTO_SETS_ACCESS, where), rows)


def photo_sets_position(where: str = _NOTHING, rows: str = _NOTHING) -> str:
    return _position_in(PHOTO_SETS_POSITION, _PHOTO_SETS_POSITION_STORED, where, rows)
