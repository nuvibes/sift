# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.access.alias_sources import alias_held
from sift.kernel.access.kept_counts import BYTES, FILES, LENGTHS, CountsOf, kept_counts
from sift.kernel.access.merging import not_going
from sift.kernel.access.repository.walls import (
    _NOTHING,
    HIDDEN_SITES,
    _cut,
    _filtered,
    _narrowed,
    _one_seam,
    _position,
    _position_in,
    _row_narrowed,
    _wall,
    _with_stored_counts,
    carries_own_tag,
    less_going,
    locked_tile,
    one_row,
    ordered,
    plain_total,
    shown,
)
from sift.kernel.access.sites import SITE_CONCEALED, SITE_REACH, site_address
from sift.kernel.sql_splice import splice

_VISIBLE_SITES = splice(
    """

WITH RECURSIVE
in_scope(grp, folder_id) AS (
  SELECT g.key, v.value FROM json_each(:folder_ids_groups) g, json_each(g.value) v
  UNION
  SELECT s.grp, f.id FROM folders f JOIN in_scope s ON f.parent_id = s.folder_id
    WHERE :folder_depth_direct = 0
),
lineage(site_id, ancestor_id) AS ({{SITE_REACH}}),
counted(site_id, asset_count, size_bytes, duration_ms) AS (
  SELECT r.ancestor_id, COUNT(*), COALESCE(SUM(r.size_bytes), 0), COALESCE(SUM(r.duration_ms), 0)
    FROM (
  SELECT DISTINCT li.ancestor_id, aa.asset_id,
         CASE WHEN :reveal_named = 1 OR v.concealed = 0 THEN a.size_bytes END AS size_bytes,
         CASE WHEN :reveal_named = 1 OR v.concealed = 0 THEN a.duration_ms END AS duration_ms
    FROM asset_usernames aa
    JOIN usernames ac ON ac.id = aa.username_id
    CROSS JOIN viewer_assets v ON v.asset_id = aa.asset_id AND v.user_id = :viewer
    JOIN assets a ON a.id = aa.asset_id
    JOIN lineage li ON li.site_id = ac.site_id
   WHERE (:reveal = 1 OR v.concealed = 0)
     AND ac.site_id IS NOT NULL
     AND 1 = 1
     -- The wall's own narrowing is spliced in here. See `_filtered`.
    ) r
   GROUP BY r.ancestor_id
),
whole(site_id, asset_count, size_bytes, duration_ms) AS (
  SELECT c.object_id, c.permitted - CASE WHEN :reveal = 1 THEN 0 ELSE c.concealed END,
         c.permitted_bytes - CASE WHEN :reveal_named = 1 THEN 0 ELSE c.concealed_bytes END,
         c.permitted_ms - CASE WHEN :reveal_named = 1 THEN 0 ELSE c.concealed_ms END
    FROM {{KEPT}} c
   WHERE c.user_id = :viewer AND c.kind = 'site'
)
SELECT pl.id, CASE WHEN {{LOCKED}} THEN '' ELSE pl.name END AS name,
       {{LOCKED}} AS locked, CASE WHEN {{LOCKED}} THEN NULL ELSE {{SITE_ADDRESS}} END AS site_url,
       CASE WHEN {{LOCKED}} THEN NULL ELSE pl.notes END AS notes, COALESCE(st.hidden, 0) AS vault,
       pl.keep_local AS keep_local,
       pl.keep_from_swaps AS keep_from_swaps,
       COALESCE(CASE WHEN :count_narrowed = 1 THEN c.asset_count ELSE w.asset_count END, 0)
         AS asset_count,
       COALESCE(CASE WHEN :count_narrowed = 1 THEN c.size_bytes ELSE w.size_bytes END, 0)
         AS size_bytes,
       CASE WHEN NOT {{LOCKED}} AND EXISTS (SELECT 1 FROM viewer_assets cv WHERE cv.asset_id = pl.cover_asset_id AND cv.user_id = :viewer AND (:reveal_named = 1 OR cv.concealed = 0))
            THEN pl.cover_asset_id END AS cover_asset_id,
       CASE WHEN {{LOCKED}} THEN NULL ELSE pl.cover_upload_id END AS cover_upload_id,
       pl.cover_frame AS cover_frame,
       CASE WHEN NOT {{LOCKED}} AND EXISTS (SELECT 1 FROM viewer_assets cv WHERE cv.asset_id = pl.cover_asset_id AND cv.user_id = :viewer AND (:reveal_named = 1 OR cv.concealed = 0))
            THEN pl.cover_at_ms END AS cover_at_ms,
       COALESCE(st.favorite, 0) AS favorite,
       COALESCE(st.pinned, 0) AS pinned,
       st.rating AS rating,
       CASE WHEN :prefix = '' OR pl.name LIKE :like ESCAPE '\\' THEN NULL ELSE
         (SELECT pa.alias FROM site_aliases pa
           WHERE pa.site_id = pl.id AND pa.alias LIKE :like ESCAPE '\\' AND NOT {{HELD}}
           ORDER BY pa.alias COLLATE NOCASE LIMIT 1) END AS matched_alias,
       COUNT(*) OVER () AS total_count
  FROM sites pl
  LEFT JOIN counted c ON c.site_id = pl.id
  LEFT JOIN whole w ON w.site_id = pl.id
  LEFT JOIN site_user_state st ON st.site_id = pl.id AND st.user_id = :viewer
 WHERE (:site_id IS NULL OR pl.id = :site_id)
   AND (:parent_id IS NULL OR pl.parent_id = :parent_id)
   AND {{NOT_GOING}}
   AND (:prefix = '' OR (CASE WHEN {{SHOWN}} THEN (pl.name LIKE :like ESCAPE '\\'
        OR EXISTS (SELECT 1 FROM site_aliases pa
                    WHERE pa.site_id = pl.id AND pa.alias LIKE :like ESCAPE '\\'
                      AND NOT {{HELD}})) ELSE 0 END))
   AND (:reveal_named = 1 OR NOT {{SITE_CONCEALED_SITE}})
   AND (:list_empty = 1 OR COALESCE(c.asset_count, 0) > 0
        {{OWN_TAG}})
   AND NOT ({{LOCKED}} AND :prefix <> '')
   AND 1 = 1
   -- The wall's own ROW narrowing is spliced in here. See `_row_narrowed`.
 -- The wall's chosen order, written out here rather than shared with the people query above.
 ORDER BY COALESCE(st.pinned, 0) DESC,
          CASE :entity_sort WHEN 'favorite' THEN COALESCE(st.favorite, 0) END DESC,
          CASE :entity_sort WHEN 'rating' THEN COALESCE(st.rating, 0) END DESC,
          CASE :entity_sort WHEN 'name_az' THEN CASE WHEN {{LOCKED}} THEN NULL ELSE COALESCE(pl.name_sort, pl.name) END END ASC NULLS LAST,
          CASE :entity_sort WHEN 'name_za' THEN CASE WHEN {{LOCKED}} THEN NULL ELSE COALESCE(pl.name_sort, pl.name) END END DESC,
          CASE :entity_sort WHEN 'newest' THEN pl.id END DESC,
          CASE :entity_sort WHEN 'edited' THEN CASE WHEN {{LOCKED}} THEN NULL ELSE pl.edited_at END END DESC NULLS LAST,
          CASE :entity_sort WHEN 'edited' THEN pl.id END DESC,
          CASE :entity_sort WHEN 'oldest' THEN pl.id END ASC,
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
          COALESCE(c.asset_count, 0) DESC, CASE WHEN {{LOCKED}} THEN NULL ELSE COALESCE(pl.name_sort, pl.name) END ASC NULLS LAST, pl.id ASC
 LIMIT :limit OFFSET :offset
""",
    KEPT=kept_counts(CountsOf.THING, *FILES, *BYTES, *LENGTHS, reader=":viewer", kind="'site'"),
    SITE_REACH=SITE_REACH,
    SITE_CONCEALED_SITE=SITE_CONCEALED.format(site="pl.id"),
    SITE_ADDRESS=site_address("pl"),
    LOCKED=locked_tile("site", "pl"),
    HELD=alias_held("site", "pa"),
    SHOWN=shown("site", "pl"),
    NOT_GOING=not_going("'site'", "pl.id"),
    OWN_TAG=carries_own_tag("site_tags", "site_id", "site", "pl.id"),
)
_SITES_HEAD, _SITES_ACCESS = _cut(_VISIBLE_SITES, "_VISIBLE_SITES")
_SITES = _wall(_VISIBLE_SITES, "_VISIBLE_SITES")
SITES_POSITION = _position(_SITES)
_SITES_STORED = _with_stored_counts(_VISIBLE_SITES, "_VISIBLE_SITES")
_SITES_POSITION_STORED = _position(_wall(_SITES_STORED, "_SITES_STORED"))
_SITES_PLAIN = ordered(
    plain_total(
        _SITES_STORED,
        "_SITES_STORED",
        "site",
        "sites",
        HIDDEN_SITES,
        "site_user_state",
        adjust=less_going("site", "sites", HIDDEN_SITES),
    ),
    "_SITES_PLAIN",
)

SITE_BY_ID = one_row(_SITES_STORED, "_SITES_STORED", "site", "pl", "site_id")

SITES_BY_ID = _one_seam(
    _SITES_STORED,
    "_SITES_STORED",
    "WHERE (:site_id IS NULL OR pl.id = :site_id)",
    "WHERE pl.id IN (SELECT value FROM json_each(:ids))",
)


def sites_query(where: str, rows: str = _NOTHING, *, plain: str | None = None) -> str:
    if not _narrowed(where):
        return _row_narrowed(
            _SITES_PLAIN[plain] if plain and not _narrowed(rows) else _SITES_STORED, rows
        )
    return _row_narrowed(_filtered(_SITES_HEAD, _SITES_ACCESS, where), rows)


def sites_position(where: str = _NOTHING, rows: str = _NOTHING) -> str:
    return _position_in(SITES_POSITION, _SITES_POSITION_STORED, where, rows)
