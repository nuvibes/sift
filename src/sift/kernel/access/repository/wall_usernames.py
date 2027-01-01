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
    _position,
    _position_in,
    _wall,
    _with_stored_counts,
    ordered,
    plain_total,
    shown,
)
from sift.kernel.access.sites import SITE_CONCEALED
from sift.kernel.sql_splice import splice

_VISIBLE_USERNAMES = splice(
    """
WITH RECURSIVE
in_scope(grp, folder_id) AS (
  SELECT g.key, v.value FROM json_each(:folder_ids_groups) g, json_each(g.value) v
  UNION
  SELECT s.grp, f.id FROM folders f JOIN in_scope s ON f.parent_id = s.folder_id
    WHERE :folder_depth_direct = 0
),
counted(username_id, asset_count, size_bytes, duration_ms) AS (
  SELECT aa.username_id, COUNT(*),
         COALESCE(SUM(CASE WHEN :reveal_named = 1 OR v.concealed = 0 THEN a.size_bytes END), 0),
         COALESCE(SUM(CASE WHEN :reveal_named = 1 OR v.concealed = 0 THEN a.duration_ms END), 0)
    FROM asset_usernames aa
    CROSS JOIN viewer_assets v ON v.asset_id = aa.asset_id AND v.user_id = :viewer
    JOIN assets a ON a.id = aa.asset_id
   WHERE (:reveal = 1 OR v.concealed = 0)
     AND 1 = 1
     -- The wall's own narrowing is spliced in here. See `_filtered`.
   GROUP BY aa.username_id
),
whole(username_id, asset_count, size_bytes, duration_ms) AS (
  SELECT c.object_id, c.permitted - CASE WHEN :reveal = 1 THEN 0 ELSE c.concealed END,
         c.permitted_bytes - CASE WHEN :reveal_named = 1 THEN 0 ELSE c.concealed_bytes END,
         c.permitted_ms - CASE WHEN :reveal_named = 1 THEN 0 ELSE c.concealed_ms END
    FROM {{KEPT}} c
   WHERE c.user_id = :viewer AND c.kind = 'username'
)
SELECT ac.id, ac.name, ac.display_name, ac.url, ac.site_id,
       CASE WHEN (:reveal_named = 1 OR COALESCE(pst.hidden, 0) = 0) AND {{PERSON_SHOWN}}
            THEN ac.person_id END AS person_id,
       pl.name AS site_name,
       CASE WHEN (:reveal_named = 1 OR COALESCE(pst.hidden, 0) = 0) AND {{PERSON_SHOWN}}
            THEN pe.name END AS person_name,
       COALESCE(w.asset_count, 0) AS asset_count,
       COALESCE(w.size_bytes, 0) AS size_bytes,
       CASE WHEN :name_candidates = 1 AND :is_admin = 1 THEN (
              SELECT COUNT(*) FROM (
                SELECT id AS person_id FROM people WHERE name = ac.name COLLATE NOCASE
                UNION
                SELECT al.person_id FROM people_aliases al
                 WHERE al.alias = ac.name COLLATE NOCASE AND NOT {{HELD}}
              )
            ) ELSE 0 END AS name_candidates,
       COUNT(*) OVER () AS total_count
  FROM usernames ac
  LEFT JOIN counted   c  ON c.username_id = ac.id
  LEFT JOIN whole     w  ON w.username_id = ac.id
  LEFT JOIN sites pl ON pl.id = ac.site_id
  LEFT JOIN people    pe ON pe.id = ac.person_id
  LEFT JOIN person_user_state pst ON pst.person_id = ac.person_id AND pst.user_id = :viewer
 WHERE (:username_id IS NULL OR ac.id = :username_id)
   AND {{NOT_GOING}}
   AND (:site_id IS NULL OR ac.site_id = :site_id)
   AND (:person_id IS NULL OR ac.person_id = :person_id)
   AND (:unattached IS NULL
        OR ((ac.person_id IS NULL) = (:unattached = 1)
            AND (:unattached = 0 OR trim(ac.name) <> '')))
   AND (:unattached IS NULL OR :unattached = 0 OR COALESCE(c.asset_count, 0) > 0)
   AND (:prefix = '' OR (CASE WHEN {{SHOWN}} THEN (ac.name LIKE :like ESCAPE '\\'
        OR ac.display_name LIKE :like ESCAPE '\\') ELSE 0 END))
   AND (:reveal_named = 1 OR NOT {{SITE_CONCEALED_USERNAME}})
   AND (:list_empty = 1 OR COALESCE(c.asset_count, 0) > 0)
 -- The wall's chosen order, then most-seen first, then the username. No heart and no stars here.
 ORDER BY CASE :entity_sort WHEN 'name_az' THEN COALESCE(ac.name_sort, ac.name) END ASC,
          CASE :entity_sort WHEN 'name_za' THEN COALESCE(ac.name_sort, ac.name) END DESC,
          CASE :entity_sort WHEN 'newest' THEN ac.id END DESC,
          CASE :entity_sort WHEN 'edited' THEN ac.edited_at END DESC NULLS LAST,
          CASE :entity_sort WHEN 'edited' THEN ac.id END DESC,
          CASE :entity_sort WHEN 'oldest' THEN ac.id END ASC,
          CASE :entity_sort WHEN 'largest' THEN COALESCE(w.asset_count, 0) END DESC,
          CASE :entity_sort WHEN 'smallest' THEN COALESCE(w.asset_count, 0) END ASC,
          CASE :entity_sort WHEN 'largest_total' THEN COALESCE(w.size_bytes, 0) END DESC,
          CASE :entity_sort WHEN 'smallest_total' THEN COALESCE(w.size_bytes, 0) END ASC,
          CASE :entity_sort WHEN 'longest_total' THEN NULLIF(w.duration_ms, 0) END DESC NULLS LAST,
          CASE :entity_sort WHEN 'shortest_total' THEN NULLIF(w.duration_ms, 0) END ASC NULLS LAST,
          COALESCE(c.asset_count, 0) DESC, COALESCE(ac.name_sort, ac.name) ASC, ac.id ASC
 LIMIT :limit OFFSET :offset
""",
    HELD=alias_held("person", "al"),
    KEPT=kept_counts(CountsOf.THING, *FILES, *BYTES, *LENGTHS, reader=":viewer", kind="'username'"),
    SITE_CONCEALED_USERNAME=SITE_CONCEALED.format(site="ac.site_id"),
    SHOWN=shown("username", "ac"),
    PERSON_SHOWN=shown("person", "pe"),
    NOT_GOING=not_going("'username'", "ac.id"),
)
_USERNAMES_HEAD, _USERNAMES_ACCESS = _cut(_VISIBLE_USERNAMES, "_VISIBLE_USERNAMES")
_USERNAMES = _wall(_VISIBLE_USERNAMES, "_VISIBLE_USERNAMES")
USERNAMES_POSITION = _position(_USERNAMES)
_USERNAMES_STORED = _with_stored_counts(_VISIBLE_USERNAMES, "_VISIBLE_USERNAMES")
_USERNAMES_POSITION_STORED = _position(_wall(_USERNAMES_STORED, "_USERNAMES_STORED"))
_USERNAMES_PLAIN = ordered(
    plain_total(
        _USERNAMES_STORED,
        "_USERNAMES_STORED",
        "username",
        "usernames",
        "SELECT un.id FROM usernames un WHERE un.site_id IN (" + HIDDEN_SITES + ")",  # noqa: S608
        "site_user_state",
    ),
    "_USERNAMES_PLAIN",
)


def usernames_query(where: str, *, plain: str | None = None) -> str:
    if not _narrowed(where):
        return _USERNAMES_PLAIN[plain] if plain else _USERNAMES_STORED
    return _filtered(_USERNAMES_HEAD, _USERNAMES_ACCESS, where)


def usernames_position(where: str = _NOTHING) -> str:
    return _position_in(USERNAMES_POSITION, _USERNAMES_POSITION_STORED, where)
