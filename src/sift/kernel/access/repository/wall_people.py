# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.access.alias_sources import alias_held
from sift.kernel.access.kept_counts import BYTES, FILES, LENGTHS, CountsOf, any_shown, kept_counts
from sift.kernel.access.merging import not_going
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
    less_going,
    locked_tile,
    one_row,
    ordered,
    plain_total,
    shown,
)
from sift.kernel.access.sites import SITE_CONCEALED, SITE_REACH
from sift.kernel.sql_splice import splice

_A_USERNAME_SHOWS_ITS_PERSON = splice(
    "((:reveal_named = 1 OR NOT {{SITE_CONCEALED}})"
    " AND (:is_admin = 1 OR ("
    "EXISTS (SELECT 1 FROM {{KEPT_USERNAME}} ue"
    " WHERE ue.user_id = :viewer AND ue.kind = 'username' AND ue.object_id = {u}.id"
    " AND ue.permitted - CASE WHEN :reveal = 1 THEN 0 ELSE ue.concealed END > 0)"
    " AND EXISTS (SELECT 1 FROM {{KEPT_PERSON}} pe"
    " WHERE pe.user_id = :viewer AND pe.kind = 'person' AND pe.object_id = {u}.person_id"
    " AND pe.permitted - CASE WHEN :reveal = 1 THEN 0 ELSE pe.concealed END > 0))))",
    KEPT_USERNAME=any_shown("username", reader=":viewer"),
    KEPT_PERSON=any_shown("person", reader=":viewer"),
    SITE_CONCEALED=SITE_CONCEALED.format(site="{u}.site_id"),
)

_VISIBLE_PEOPLE = splice(
    """
WITH RECURSIVE
in_scope(grp, folder_id) AS (
  SELECT g.key, v.value FROM json_each(:folder_ids_groups) g, json_each(g.value) v
  UNION
  SELECT s.grp, f.id FROM folders f JOIN in_scope s ON f.parent_id = s.folder_id
    WHERE :folder_depth_direct = 0
),
counted(person_id, asset_count, size_bytes, duration_ms) AS (
  SELECT ap.person_id, COUNT(*),
         COALESCE(SUM(CASE WHEN :reveal_named = 1 OR v.concealed = 0 THEN a.size_bytes END), 0),
         COALESCE(SUM(CASE WHEN :reveal_named = 1 OR v.concealed = 0 THEN a.duration_ms END), 0)
    FROM asset_people ap
    CROSS JOIN viewer_assets v ON v.asset_id = ap.asset_id AND v.user_id = :viewer
    JOIN assets a ON a.id = ap.asset_id
   WHERE (:reveal = 1 OR v.concealed = 0)
     AND 1 = 1
     -- The wall's own narrowing is spliced in here. See `_filtered`.
   GROUP BY ap.person_id
),
whole(person_id, asset_count, size_bytes, duration_ms) AS (
  SELECT c.object_id, c.permitted - CASE WHEN :reveal = 1 THEN 0 ELSE c.concealed END,
         c.permitted_bytes - CASE WHEN :reveal_named = 1 THEN 0 ELSE c.concealed_bytes END,
         c.permitted_ms - CASE WHEN :reveal_named = 1 THEN 0 ELSE c.concealed_ms END
    FROM {{KEPT}} c
   WHERE c.user_id = :viewer AND c.kind = 'person'
)
SELECT p.id, CASE WHEN {{LOCKED}} THEN '' ELSE p.name END AS name,
       {{LOCKED}} AS locked, COALESCE(st.hidden, 0) AS vault,
       p.keep_local AS keep_local,
       p.keep_from_swaps AS keep_from_swaps,
       COALESCE(CASE WHEN :count_narrowed = 1 THEN c.asset_count ELSE w.asset_count END, 0)
         AS asset_count,
       COALESCE(CASE WHEN :count_narrowed = 1 THEN c.size_bytes ELSE w.size_bytes END, 0)
         AS size_bytes,
       CASE WHEN NOT {{LOCKED}} AND EXISTS (SELECT 1 FROM viewer_assets cv WHERE cv.asset_id = p.cover_asset_id AND cv.user_id = :viewer AND (:reveal_named = 1 OR cv.concealed = 0))
            THEN p.cover_asset_id END AS cover_asset_id,
       CASE WHEN {{LOCKED}} THEN NULL ELSE p.cover_upload_id END AS cover_upload_id,
       p.cover_frame AS cover_frame,
       CASE WHEN NOT {{LOCKED}} AND EXISTS (SELECT 1 FROM viewer_assets cv WHERE cv.asset_id = p.cover_asset_id AND cv.user_id = :viewer AND (:reveal_named = 1 OR cv.concealed = 0))
            THEN p.cover_at_ms END AS cover_at_ms,
       CASE WHEN NOT {{LOCKED}} AND EXISTS (SELECT 1 FROM viewer_assets cv WHERE cv.asset_id = p.cover_asset_id AND cv.user_id = :viewer AND (:reveal_named = 1 OR cv.concealed = 0))
            THEN p.cover_track_id END AS cover_track_id,
       p.pmv_creator AS pmv_creator,
       COALESCE(st.favorite, 0) AS favorite,
       COALESCE(st.pinned, 0) AS pinned,
       st.rating AS rating,
       CASE WHEN :prefix = '' OR p.name LIKE :like ESCAPE '\\' THEN NULL ELSE
         (SELECT al.alias FROM people_aliases al
           WHERE al.person_id = p.id AND al.alias LIKE :like ESCAPE '\\' AND NOT {{HELD}}
           ORDER BY al.alias COLLATE NOCASE LIMIT 1) END AS matched_alias,
       CASE WHEN :prefix = '' OR p.name LIKE :like ESCAPE '\\' THEN NULL ELSE
         (SELECT ac.name FROM usernames ac
           WHERE ac.person_id = p.id AND ac.name LIKE :like ESCAPE '\\'
             AND {{USERNAME_SHOWN_AC}}
           ORDER BY ac.name COLLATE NOCASE LIMIT 1) END AS matched_username,
       COUNT(*) OVER () AS total_count
  FROM people p
  LEFT JOIN counted c ON c.person_id = p.id
  LEFT JOIN whole w ON w.person_id = p.id
  LEFT JOIN person_user_state st ON st.person_id = p.id AND st.user_id = :viewer
 WHERE (:prefix = '' OR (CASE WHEN {{SHOWN}} THEN (p.name LIKE :like ESCAPE '\\'
        OR EXISTS (SELECT 1 FROM people_aliases al
                    WHERE al.person_id = p.id AND al.alias LIKE :like ESCAPE '\\'
                      AND NOT {{HELD}})
        OR EXISTS (SELECT 1 FROM usernames ac
                    WHERE ac.person_id = p.id AND ac.name LIKE :like ESCAPE '\\'
                      AND {{USERNAME_SHOWN_AC}})) ELSE 0 END))
   AND (:person_id IS NULL OR p.id = :person_id)
   AND (:person_ids IS NULL OR p.id IN (SELECT value FROM json_each(:person_ids)))
   AND (:site_id IS NULL OR EXISTS (
         SELECT 1 FROM usernames ac2
           JOIN asset_usernames aa ON aa.username_id = ac2.id
           JOIN asset_people ap ON ap.asset_id = aa.asset_id AND ap.person_id = p.id
           CROSS JOIN viewer_assets v ON v.asset_id = ap.asset_id AND v.user_id = :viewer
          WHERE ac2.site_id = :site_id AND (:reveal = 1 OR v.concealed = 0)
       ))
   AND (:reveal_named = 1 OR COALESCE(st.hidden, 0) = 0)
   AND {{NOT_GOING}}
   AND (:list_empty = 1 OR COALESCE(c.asset_count, 0) > 0
        OR (:username_sites IS NOT NULL AND EXISTS (
              SELECT 1 FROM usernames un
               WHERE un.person_id = p.id
                 AND un.site_id IN (
                       SELECT reach.site_id FROM ({{SITE_REACH}}) reach
                        WHERE reach.ancestor_id IN (SELECT value FROM json_each(:username_sites)))
                 AND {{A_USERNAME_SHOWS_ITS_PERSON}}))
        {{OWN_TAG}})
   AND NOT ({{LOCKED}} AND :prefix <> '')
   AND 1 = 1
   -- The wall's own ROW narrowing is spliced in here. See `_row_narrowed`.
 -- The wall's chosen order, in front of the ordinary one rather than in place of it.
 ORDER BY COALESCE(st.pinned, 0) DESC,
          CASE :entity_sort WHEN 'favorite' THEN COALESCE(st.favorite, 0) END DESC,
          CASE :entity_sort WHEN 'rating' THEN COALESCE(st.rating, 0) END DESC,
          CASE :entity_sort WHEN 'name_az' THEN CASE WHEN {{LOCKED}} THEN NULL ELSE COALESCE(p.name_sort, p.name) END END ASC NULLS LAST,
          CASE :entity_sort WHEN 'name_za' THEN CASE WHEN {{LOCKED}} THEN NULL ELSE COALESCE(p.name_sort, p.name) END END DESC,
          CASE :entity_sort WHEN 'newest' THEN p.id END DESC,
          CASE :entity_sort WHEN 'edited' THEN CASE WHEN {{LOCKED}} THEN NULL ELSE p.edited_at END END DESC NULLS LAST,
          CASE :entity_sort WHEN 'edited' THEN p.id END DESC,
          CASE :entity_sort WHEN 'oldest' THEN p.id END ASC,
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
          COALESCE(c.asset_count, 0) DESC, CASE WHEN {{LOCKED}} THEN NULL ELSE COALESCE(p.name_sort, p.name) END ASC NULLS LAST, p.id ASC
 LIMIT :limit OFFSET :offset
""",
    KEPT=kept_counts(CountsOf.THING, *FILES, *BYTES, *LENGTHS, reader=":viewer", kind="'person'"),
    SITE_REACH=SITE_REACH,
    A_USERNAME_SHOWS_ITS_PERSON=_A_USERNAME_SHOWS_ITS_PERSON.format(u="un"),
    USERNAME_SHOWN_AC=_A_USERNAME_SHOWS_ITS_PERSON.format(u="ac"),
    OWN_TAG=carries_own_tag("person_tags", "person_id", "person", "p.id"),
    LOCKED=locked_tile("person", "p"),
    HELD=alias_held("person", "al"),
    SHOWN=shown("person", "p"),
    NOT_GOING=not_going("'person'", "p.id"),
)


_PEOPLE = _wall(_VISIBLE_PEOPLE, "_VISIBLE_PEOPLE")

PEOPLE_POSITION = _position(_PEOPLE)
_PEOPLE_HEAD, _PEOPLE_ACCESS = _cut(_VISIBLE_PEOPLE, "_VISIBLE_PEOPLE")
_PEOPLE_STORED = _with_stored_counts(_VISIBLE_PEOPLE, "_VISIBLE_PEOPLE")
_PEOPLE_POSITION_STORED = _position(_wall(_PEOPLE_STORED, "_PEOPLE_STORED"))
_PEOPLE_PLAIN = ordered(
    plain_total(
        _PEOPLE_STORED,
        "_PEOPLE_STORED",
        "person",
        "people",
        hidden_by("person_user_state", "person_id"),
        "person_user_state",
        adjust=less_going("person", "people", hidden_by("person_user_state", "person_id")),
    ),
    "_PEOPLE_PLAIN",
)

PERSON_BY_ID = one_row(_PEOPLE_STORED, "_PEOPLE_STORED", "person", "p", "person_id")


def people_query(where: str, rows: str = _NOTHING, *, plain: str | None = None) -> str:
    if not _narrowed(where):
        return _row_narrowed(
            _PEOPLE_PLAIN[plain] if plain and not _narrowed(rows) else _PEOPLE_STORED, rows
        )
    return _row_narrowed(_filtered(_PEOPLE_HEAD, _PEOPLE_ACCESS, where), rows)


def people_position(where: str = _NOTHING, rows: str = _NOTHING) -> str:
    return _position_in(PEOPLE_POSITION, _PEOPLE_POSITION_STORED, where, rows)
