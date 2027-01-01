# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.access.filter_parts import foreign_owner
from sift.kernel.access.kept_counts import BYTES, FILES, LENGTHS, CountsOf, kept_counts
from sift.kernel.access.repository.walls import (
    _NOTHING,
    _cut,
    _filtered,
    _narrowed,
    _picked,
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

_VISIBLE_COLLECTIONS = splice(
    """
WITH RECURSIVE
in_scope(grp, folder_id) AS (
  SELECT g.key, v.value FROM json_each(:folder_ids_groups) g, json_each(g.value) v
  UNION
  SELECT s.grp, f.id FROM folders f JOIN in_scope s ON f.parent_id = s.folder_id
    WHERE :folder_depth_direct = 0
),
counted(collection_id, item_count, size_bytes, duration_ms) AS (
  SELECT ci.collection_id, COUNT(*),
         COALESCE(SUM(CASE WHEN :reveal_named = 1 OR v.concealed = 0 THEN a.size_bytes END), 0),
         COALESCE(SUM(CASE WHEN :reveal_named = 1 OR v.concealed = 0 THEN a.duration_ms END), 0)
    FROM collection_items ci
    CROSS JOIN viewer_assets v ON v.asset_id = ci.asset_id AND v.user_id = :viewer
    JOIN assets a ON a.id = ci.asset_id
   WHERE (:reveal = 1 OR v.concealed = 0)
     AND 1 = 1
     -- The wall's own narrowing is spliced in here. See `_filtered`.
   GROUP BY ci.collection_id
),
whole(collection_id, item_count, size_bytes, duration_ms) AS (
  SELECT c.object_id, c.permitted - CASE WHEN :reveal = 1 THEN 0 ELSE c.concealed END,
         c.permitted_bytes - CASE WHEN :reveal_named = 1 THEN 0 ELSE c.concealed_bytes END,
         c.permitted_ms - CASE WHEN :reveal_named = 1 THEN 0 ELSE c.concealed_ms END
    FROM {{KEPT}} c
   WHERE c.user_id = :viewer AND c.kind = 'collection'
)
SELECT c.id, CASE WHEN {{LOCKED}} THEN '' ELSE c.name END AS name,
       {{LOCKED}} AS locked, COALESCE(h.hidden, 0) AS vault, c.owner_id, c.created_at,
       COALESCE(h.favorite, 0) AS favorite, h.rating AS rating,
       COALESCE(h.pinned, 0) AS pinned,
       CASE WHEN NOT {{LOCKED}} AND EXISTS (SELECT 1 FROM viewer_assets cv WHERE cv.asset_id = c.cover_asset_id AND cv.user_id = :viewer AND (:reveal_named = 1 OR cv.concealed = 0))
            THEN c.cover_asset_id END AS cover_asset_id,
       CASE WHEN {{LOCKED}} THEN NULL ELSE c.cover_upload_id END AS cover_upload_id,
       c.cover_frame AS cover_frame,
       CASE WHEN NOT {{LOCKED}} AND EXISTS (SELECT 1 FROM viewer_assets cv WHERE cv.asset_id = c.cover_asset_id AND cv.user_id = :viewer AND (:reveal_named = 1 OR cv.concealed = 0))
            THEN c.cover_at_ms END AS cover_at_ms,
       COALESCE(w.item_count, 0) AS item_count,
       COALESCE(w.size_bytes, 0) AS size_bytes,
       CASE WHEN {{FOREIGN}} THEN (SELECT gn.username FROM users gn WHERE gn.id = c.owner_id)
            END AS guest_owner,
       COUNT(*) OVER () AS total_count
  FROM collections c
  LEFT JOIN counted n ON n.collection_id = c.id
  LEFT JOIN whole w ON w.collection_id = c.id
  LEFT JOIN collection_user_state h ON h.collection_id = c.id AND h.user_id = :viewer
 WHERE (:collection_id IS NULL OR c.id = :collection_id)
   AND (:prefix = '' OR (CASE WHEN {{SHOWN}} THEN c.name LIKE :like ESCAPE '\\' ELSE 0 END))
   AND (:reveal_named = 1 OR COALESCE(h.hidden, 0) = 0)
   AND (:list_empty = 1 OR COALESCE(n.item_count, 0) > 0
        OR (:own_empty = 1 AND c.owner_id = :viewer)
        {{OWN_TAG}})
   AND (:guest_shelves = 1 OR NOT {{FOREIGN}})
   AND NOT ({{LOCKED}} AND :prefix <> '')
   AND 1 = 1
   -- The wall's own ROW narrowing is spliced in here. See `_row_narrowed`.
 -- The wall's chosen order. Written out rather than shared: see the tag query above.
 ORDER BY COALESCE(h.pinned, 0) DESC,
          CASE :entity_sort WHEN 'favorite' THEN COALESCE(h.favorite, 0) END DESC,
          CASE :entity_sort WHEN 'rating' THEN COALESCE(h.rating, 0) END DESC,
          CASE :entity_sort WHEN 'name_az' THEN CASE WHEN {{LOCKED}} THEN NULL ELSE COALESCE(c.name_sort, c.name) END END ASC NULLS LAST,
          CASE :entity_sort WHEN 'name_za' THEN CASE WHEN {{LOCKED}} THEN NULL ELSE COALESCE(c.name_sort, c.name) END END DESC,
          CASE :entity_sort WHEN 'newest' THEN c.id END DESC,
          CASE :entity_sort WHEN 'edited' THEN CASE WHEN {{LOCKED}} THEN NULL ELSE c.edited_at END END DESC NULLS LAST,
          CASE :entity_sort WHEN 'edited' THEN c.id END DESC,
          CASE :entity_sort WHEN 'oldest' THEN c.id END ASC,
          CASE :entity_sort WHEN 'largest' THEN COALESCE(w.item_count, 0) END DESC,
          CASE :entity_sort WHEN 'smallest' THEN COALESCE(w.item_count, 0) END ASC,
          CASE :entity_sort WHEN 'largest_total' THEN COALESCE(w.size_bytes, 0) END DESC,
          CASE :entity_sort WHEN 'smallest_total' THEN COALESCE(w.size_bytes, 0) END ASC,
          CASE :entity_sort WHEN 'longest_total' THEN NULLIF(w.duration_ms, 0) END DESC NULLS LAST,
          CASE :entity_sort WHEN 'shortest_total' THEN NULLIF(w.duration_ms, 0) END ASC NULLS LAST,
          CASE WHEN {{LOCKED}} THEN NULL ELSE COALESCE(c.name_sort, c.name) END ASC NULLS LAST, c.id ASC
 LIMIT :limit OFFSET :offset
""",
    KEPT=kept_counts(
        CountsOf.THING, *FILES, *BYTES, *LENGTHS, reader=":viewer", kind="'collection'"
    ),
    LOCKED=locked_tile("collection", "c"),
    SHOWN=shown("collection", "c"),
    OWN_TAG=carries_own_tag("collection_tags", "collection_id", "collection", "c.id"),
    FOREIGN=foreign_owner("c.owner_id"),
)
_COLLECTIONS_HEAD, _COLLECTIONS_ACCESS = _cut(_VISIBLE_COLLECTIONS, "_VISIBLE_COLLECTIONS")
_COLLECTIONS = _wall(_VISIBLE_COLLECTIONS, "_VISIBLE_COLLECTIONS")
COLLECTIONS_POSITION = _position(_COLLECTIONS)
_COLLECTIONS_STORED = _with_stored_counts(_VISIBLE_COLLECTIONS, "_VISIBLE_COLLECTIONS")
_COLLECTIONS_POSITION_STORED = _position(_wall(_COLLECTIONS_STORED, "_COLLECTIONS_STORED"))
_GUEST_SHELVES_TOTAL = splice(
    """
     - CASE WHEN :guest_shelves = 1 THEN 0 ELSE (
         SELECT COUNT(*) FROM users gu CROSS JOIN collections gc ON gc.owner_id = gu.id
          WHERE gu.role <> 'admin' AND gu.id <> :viewer AND {{COUNTED_GC}}) END
     + CASE WHEN :list_empty = 1 OR :own_empty = 0 THEN 0 ELSE (
         SELECT COUNT(*) FROM collections gc
          WHERE gc.owner_id = :viewer AND NOT {{HAS_FILES}} AND {{NOT_HIDDEN}}) END""",
    COUNTED_GC="(:list_empty = 1 OR {{HAS_FILES}}) AND {{NOT_HIDDEN}}",
    HAS_FILES="EXISTS (SELECT 1 FROM {{KEPT}} gn"
    " WHERE gn.user_id = :viewer AND gn.kind = 'collection' AND gn.object_id = gc.id"
    " AND gn.permitted - CASE WHEN :reveal = 1 THEN 0 ELSE gn.concealed END > 0)",
    KEPT=kept_counts(
        CountsOf.THING, *FILES, reader=":viewer", kind="'collection'", object_id="gc.id"
    ),
    NOT_HIDDEN="(:reveal_named = 1 OR NOT EXISTS (SELECT 1 FROM collection_user_state gh"
    " WHERE gh.user_id = :viewer AND gh.collection_id = gc.id AND gh.hidden = 1))",
)
_COLLECTIONS_PLAIN = ordered(
    plain_total(
        _COLLECTIONS_STORED,
        "_COLLECTIONS_STORED",
        "collection",
        "collections",
        hidden_by("collection_user_state", "collection_id"),
        "collection_user_state",
        adjust=_GUEST_SHELVES_TOTAL,
    ),
    "_COLLECTIONS_PLAIN",
)

COLLECTION_BY_ID = one_row(
    _COLLECTIONS_STORED, "_COLLECTIONS_STORED", "collection", "c", "collection_id"
)


def collections_query(where: str, rows: str = _NOTHING, *, plain: str | None = None) -> str:
    if not _narrowed(where):
        return _row_narrowed(
            _COLLECTIONS_PLAIN[plain] if plain and not _narrowed(rows) else _COLLECTIONS_STORED,
            rows,
        )
    statement = _filtered(_COLLECTIONS_HEAD, _COLLECTIONS_ACCESS, where)
    return _row_narrowed(_picked(statement, "collection_items ci", where), rows)


def collections_position(where: str = _NOTHING, rows: str = _NOTHING) -> str:
    return _position_in(COLLECTIONS_POSITION, _COLLECTIONS_POSITION_STORED, where, rows)
