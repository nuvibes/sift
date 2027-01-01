# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.access.merging import staying
from sift.kernel.access.sites import SITE_REACH
from sift.kernel.access.visibility_verdict import (
    ITEM_BITS,
    LOGICAL_BITS,
    PLACE_BITS_OF_COPIES,
    PLACE_REACHED_JOIN,
    PLACE_RESTRICTED,
    PLACE_SHARED,
    ladder_admits,
    ladder_restricts,
)
from sift.kernel.db import point_read
from sift.kernel.sql_splice import splice

_USER_BY_ID = point_read(
    "access.user_by_id",
    "SELECT id, role, cache_stamp FROM users WHERE id = ? AND disabled = 0",
)

_GRANTEE = point_read("access.grantee", "SELECT id, role FROM users WHERE id = ?")

_AN_ADMIN = "SELECT id FROM users WHERE role = 'admin' AND disabled = 0 ORDER BY id LIMIT 1"

_INSERT_GRANT = """
INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)
VALUES (?, ?, ?, ?, ?, ?)
ON CONFLICT(object_type, object_id, subject_user_id, effect) DO UPDATE SET id = id
ON CONFLICT(object_type, subject_user_id, effect) WHERE object_id IS NULL DO UPDATE SET id = id
RETURNING *
"""

_DELETE_OBJECT_GRANTS = (
    "DELETE FROM acl_grants WHERE object_type = ? AND object_id IS ? RETURNING subject_user_id"
)

_DELETE_ITEM_GRANTS = "DELETE FROM acl_grants WHERE object_type = 'item' AND object_id IN (?*)"

_ITEMS_GRANTED = """
SELECT object_id FROM acl_grants
 WHERE object_type = 'item' AND object_id IN (SELECT value FROM json_each(:files))
UNION
SELECT object_id FROM acl_group_grants
 WHERE object_type = 'item' AND object_id IN (SELECT value FROM json_each(:files))
"""

_GRANTS_ON_OBJECT = """
SELECT * FROM acl_grants
 WHERE object_type = ? AND object_id IS ?
 ORDER BY id
"""

_GRANTED_AMONG = """
SELECT DISTINCT asked.value AS id FROM json_each(:ids) asked
 WHERE EXISTS (SELECT 1 FROM acl_grants g
                WHERE g.object_type = :type AND g.object_id = asked.value)
    OR EXISTS (SELECT 1 FROM acl_group_grants gg
                WHERE gg.object_type = :type AND gg.object_id = asked.value)
"""

_GRANT_MARKS = """
SELECT g.object_id,
       MAX(g.effect = 'share')    AS shared,
       MAX(g.effect = 'restrict') AS restricted,
       MAX(g.effect = 'share' AND u.disabled = 0) AS signs_in
  FROM acl_grants g CROSS JOIN users u ON u.id = g.subject_user_id
 WHERE g.object_type = ? AND g.object_id IN (?*)
 GROUP BY g.object_id
"""

_ANY_GRANT_AT_ALL = point_read("access.any_grant", "SELECT 1 FROM acl_grants LIMIT 1")

_EFFECTIVE_ASSET_MARKS = splice(
    """
WITH
wanted(asset_id) AS (
  SELECT value FROM json_each(:asset_ids)
),
subjects(subject, signs_in) AS (
  SELECT u.id, u.disabled = 0 FROM users u
   WHERE EXISTS (SELECT 1 FROM acl_grants g WHERE g.subject_user_id = u.id)
),
standing(asset_id, user_id, signs_in, ph, lo, it) AS MATERIALIZED (
  SELECT p.asset_id, p.user_id, p.signs_in,
         COALESCE({{PHYSICAL_BITS}}, 0),
         COALESCE({{LOGICAL_BITS}}, 0),
         COALESCE({{ITEM_BITS}}, 0)
    FROM (SELECT s.subject AS user_id, s.signs_in, w.asset_id
            FROM subjects s CROSS JOIN wanted w) p
)
SELECT w.asset_id AS object_id,
       COALESCE(MAX({{LADDER_ADMITS}}), 0) AS shared,
       COALESCE(MAX({{LADDER_RESTRICTS}}), 0) AS restricted,
       COALESCE(MAX(st.it & 1), 0) AS shared_here,
       COALESCE(MAX((st.it & 2) / 2), 0) AS restricted_here,
       COALESCE(MAX(st.signs_in AND ({{LADDER_ADMITS}})), 0) AS signs_in
  FROM wanted w
  LEFT JOIN standing st ON st.asset_id = w.asset_id
 GROUP BY w.asset_id
""",
    PHYSICAL_BITS=PLACE_BITS_OF_COPIES,
    LOGICAL_BITS=LOGICAL_BITS,
    ITEM_BITS=ITEM_BITS,
    LADDER_ADMITS=ladder_admits("st"),
    LADDER_RESTRICTS=ladder_restricts("st"),
)

_EFFECTIVE_FOLDER_MARKS = splice(
    """
WITH
wanted(folder_id) AS (
  SELECT value FROM json_each(:folder_ids)
),
subjects(subject, signs_in) AS (
  SELECT u.id, u.disabled = 0 FROM users u
   WHERE EXISTS (SELECT 1 FROM acl_grants g WHERE g.subject_user_id = u.id)
),
standing(folder_id, signs_in, restricted, shared) AS (
  SELECT l.folder_id, p.signs_in, {{PLACE_RESTRICTED}}, {{PLACE_SHARED}}
    FROM (SELECT s.subject AS user_id, s.signs_in FROM subjects s) p
   CROSS JOIN (SELECT f.id AS folder_id, f.root_id FROM folders f
                WHERE f.id IN (SELECT folder_id FROM wanted)) l{{PLACE_REACHED_JOIN}}
)
SELECT w.folder_id AS object_id,
       COALESCE(MAX(CASE WHEN st.restricted = 0 AND st.shared = 1 THEN 1 ELSE 0 END), 0) AS shared,
       COALESCE(MAX(st.restricted), 0)  AS restricted,
       COALESCE(MAX(own.effect = 'share'), 0)    AS shared_here,
       COALESCE(MAX(own.effect = 'restrict'), 0) AS restricted_here,
       COALESCE(MAX(st.signs_in AND st.restricted = 0 AND st.shared = 1), 0) AS signs_in
  FROM wanted w
  LEFT JOIN standing st ON st.folder_id = w.folder_id
  LEFT JOIN acl_grants own
         ON own.object_type = 'folder' AND own.object_id = w.folder_id
 GROUP BY w.folder_id
""",
    PLACE_RESTRICTED=PLACE_RESTRICTED,
    PLACE_SHARED=PLACE_SHARED,
    PLACE_REACHED_JOIN=PLACE_REACHED_JOIN,
)

TOUCHING_ASSETS = splice(
    """
wanted(asset_id) AS (
  SELECT value FROM json_each(:asset_ids)
),
chain(asset_id, folder_id) AS (
  SELECT l.asset_id, l.folder_id FROM asset_locations l
    JOIN wanted w ON w.asset_id = l.asset_id
   WHERE l.folder_id IS NOT NULL
  UNION
  SELECT c.asset_id, f.parent_id FROM folders f JOIN chain c ON f.id = c.folder_id
   WHERE f.parent_id IS NOT NULL
),
touching(asset_id, object_type, object_id, name) AS (
  SELECT w.asset_id, 'item', w.asset_id, NULL FROM wanted w
  UNION ALL
  SELECT c.asset_id, 'folder', f.id, f.name FROM folders f JOIN chain c ON c.folder_id = f.id
  UNION ALL
  SELECT DISTINCT l.asset_id, 'root', r.id, r.name FROM asset_locations l
    JOIN wanted w ON w.asset_id = l.asset_id
    JOIN library_roots r ON r.id = l.root_id
  UNION ALL
  SELECT at2.asset_id, 'tag', t.id, t.name FROM tags t
    JOIN asset_tags at2 ON at2.tag_id = t.id
    JOIN wanted w ON w.asset_id = at2.asset_id
  UNION ALL
  SELECT ap.asset_id, 'person', p.id, p.name FROM people p
    JOIN asset_people ap ON ap.person_id = p.id
    JOIN wanted w ON w.asset_id = ap.asset_id
  UNION ALL
  SELECT ci.asset_id, 'collection', c.id, c.name FROM collections c
    JOIN collection_items ci ON ci.collection_id = c.id
    JOIN wanted w ON w.asset_id = ci.asset_id
   WHERE NOT EXISTS (SELECT 1 FROM users cu WHERE cu.id = c.owner_id AND cu.role <> 'admin')
  UNION ALL
  SELECT DISTINCT aa.asset_id, 'site', pl.id, pl.name
    FROM asset_usernames aa
    JOIN wanted w ON w.asset_id = aa.asset_id
    JOIN usernames ac ON ac.id = aa.username_id
    JOIN ({{SITE_REACH}}) reach ON reach.site_id = ac.site_id
    JOIN sites pl ON pl.id = reach.ancestor_id
  UNION ALL
  SELECT psi.asset_id, 'photo_set', ps.id, ps.name FROM photo_sets ps
    JOIN photo_set_items psi ON psi.photo_set_id = ps.id
    JOIN wanted w ON w.asset_id = psi.asset_id
  UNION ALL
  SELECT sf.asset_id, 'song', sg.id, sg.name FROM songs sg
    JOIN song_files sf ON sf.song_id = sg.id
    JOIN wanted w ON w.asset_id = sf.asset_id
  UNION ALL
  SELECT w.asset_id, 'global', NULL, NULL FROM wanted w
)
""",
    SITE_REACH=SITE_REACH,
)

_GRANT_SOURCES_FOR_ASSET = splice(
    """
WITH RECURSIVE
{{TOUCHING}}
SELECT g.subject_user_id, u.username, g.effect,
       t.object_type AS source_type, t.object_id AS source_id, t.name AS source_name
  FROM acl_grants g
  JOIN touching t ON t.object_type = g.object_type AND t.object_id IS g.object_id
  JOIN users u ON u.id = g.subject_user_id
 WHERE {{STAYS}}
 ORDER BY u.username, g.effect, t.object_type, t.name
""",
    STAYS=staying("t.object_type", "t.object_id"),
    TOUCHING=TOUCHING_ASSETS,
)

_GRANT_SOURCES_FOR_OBJECT = splice(
    """
SELECT g.subject_user_id, u.username, g.effect,
       g.object_type AS source_type, g.object_id AS source_id, NULL AS source_name
  FROM acl_grants g
  JOIN users u ON u.id = g.subject_user_id
 WHERE :object_type <> 'site'
   AND ((g.object_type = :object_type AND g.object_id IS :object_id)
     OR (g.object_type = 'global' AND g.object_id IS NULL))
UNION ALL
SELECT g.subject_user_id, u.username, g.effect,
       g.object_type, g.object_id, pl.name
  FROM ({{SITE_REACH}}) reach
  JOIN sites pl ON pl.id = reach.ancestor_id
  JOIN acl_grants g ON g.object_type = 'site' AND g.object_id = pl.id
  JOIN users u ON u.id = g.subject_user_id
 WHERE :object_type = 'site' AND reach.site_id = :object_id
UNION ALL
SELECT g.subject_user_id, u.username, g.effect, g.object_type, g.object_id, NULL
  FROM acl_grants g
  JOIN users u ON u.id = g.subject_user_id
 WHERE :object_type = 'site'
   AND g.object_type = 'global' AND g.object_id IS NULL
 ORDER BY username, effect, source_type, source_name
""",
    SITE_REACH=SITE_REACH,
)

_GRANT_SOURCES_FOR_FOLDER = """
WITH RECURSIVE
chain(folder_id) AS (
  SELECT :folder_id
  UNION
  SELECT f.parent_id FROM folders f JOIN chain c ON f.id = c.folder_id
   WHERE f.parent_id IS NOT NULL
),
touching(object_type, object_id, name) AS (
  SELECT 'folder', f.id, f.name FROM folders f JOIN chain c ON c.folder_id = f.id
  UNION ALL
  SELECT 'root', r.id, r.name FROM library_roots r
   WHERE r.id IN (SELECT root_id FROM folders WHERE id = :folder_id)
  UNION ALL
  SELECT 'global', NULL, NULL
)
SELECT g.subject_user_id, u.username, g.effect,
       t.object_type AS source_type, t.object_id AS source_id, t.name AS source_name
  FROM acl_grants g
  JOIN touching t ON t.object_type = g.object_type AND t.object_id IS g.object_id
  JOIN users u ON u.id = g.subject_user_id
 ORDER BY u.username, g.effect, t.object_type, t.name
"""

_VAULT_SOURCES_FOR_ASSET = splice(
    """
WITH RECURSIVE
chain(folder_id) AS (
  SELECT l.folder_id FROM asset_locations l
   WHERE l.asset_id = :asset_id AND l.folder_id IS NOT NULL
  UNION
  SELECT f.parent_id FROM folders f JOIN chain c ON f.id = c.folder_id
   WHERE f.parent_id IS NOT NULL
)
SELECT 'item' AS source_type, a.id AS source_id, NULL AS source_name, 1 AS here
  FROM assets a
  JOIN asset_user_state h ON h.asset_id = a.id
 WHERE a.id = :asset_id AND h.user_id = :viewer AND h.hidden = 1
UNION ALL
SELECT 'folder', f.id, f.name, 0
  FROM folders f
  JOIN chain c ON c.folder_id = f.id
  JOIN folder_user_state h ON h.folder_id = f.id
 WHERE h.user_id = :viewer AND h.hidden = 1
UNION ALL
SELECT 'root', r.id, r.name, 0
  FROM library_roots r
  JOIN root_user_state h ON h.root_id = r.id
 WHERE h.user_id = :viewer AND h.hidden = 1
   AND r.id IN (SELECT root_id FROM asset_locations WHERE asset_id = :asset_id)
UNION ALL
SELECT 'person', p.id, p.name, 0
  FROM people p
  JOIN asset_people ap ON ap.person_id = p.id AND ap.asset_id = :asset_id
  JOIN person_user_state h ON h.person_id = p.id
 WHERE h.user_id = :viewer AND h.hidden = 1 AND {{PERSON_STAYS}}
UNION ALL
SELECT 'collection', c.id, c.name, 0
  FROM collections c
  JOIN collection_items ci ON ci.collection_id = c.id AND ci.asset_id = :asset_id
  JOIN collection_user_state h ON h.collection_id = c.id
 WHERE h.user_id = :viewer AND h.hidden = 1
UNION ALL
SELECT 'tag', t.id, t.name, 0
  FROM tags t
  JOIN asset_tags at2 ON at2.tag_id = t.id AND at2.asset_id = :asset_id
  JOIN tag_user_state h ON h.tag_id = t.id
 WHERE h.user_id = :viewer AND h.hidden = 1
UNION ALL
SELECT DISTINCT 'site', pl.id, pl.name, 0
  FROM asset_usernames aa
  JOIN usernames ac ON ac.id = aa.username_id
  JOIN ({{SITE_REACH}}) reach ON reach.site_id = ac.site_id
  JOIN sites pl ON pl.id = reach.ancestor_id
  JOIN site_user_state h ON h.site_id = pl.id
 WHERE aa.asset_id = :asset_id AND h.user_id = :viewer AND h.hidden = 1 AND {{SITE_STAYS}}
UNION ALL
SELECT 'photo_set', ps.id, ps.name, 0
  FROM photo_sets ps
  JOIN photo_set_items psi ON psi.photo_set_id = ps.id AND psi.asset_id = :asset_id
  JOIN photo_set_user_state h ON h.photo_set_id = ps.id
 WHERE h.user_id = :viewer AND h.hidden = 1
UNION ALL
SELECT 'song', sg.id, sg.name, 0
  FROM songs sg
  JOIN song_files sf ON sf.song_id = sg.id AND sf.asset_id = :asset_id
  JOIN song_user_state h ON h.song_id = sg.id
 WHERE h.user_id = :viewer AND h.hidden = 1
 ORDER BY here DESC, source_type, source_name
""",
    SITE_REACH=SITE_REACH,
    PERSON_STAYS=staying("'person'", "p.id"),
    SITE_STAYS=staying("'site'", "pl.id"),
)

_VAULT_SOURCES_FOR_FOLDER = """
WITH RECURSIVE
chain(folder_id) AS (
  SELECT :folder_id
  UNION
  SELECT f.parent_id FROM folders f JOIN chain c ON f.id = c.folder_id
   WHERE f.parent_id IS NOT NULL
)
SELECT 'folder' AS source_type, f.id AS source_id, f.name AS source_name,
       CASE WHEN f.id = :folder_id THEN 1 ELSE 0 END AS here
  FROM folders f
  JOIN chain c ON c.folder_id = f.id
  JOIN folder_user_state h ON h.folder_id = f.id
 WHERE h.user_id = :viewer AND h.hidden = 1
UNION ALL
SELECT 'root', r.id, r.name, 0
  FROM library_roots r
  JOIN root_user_state h ON h.root_id = r.id
 WHERE h.user_id = :viewer AND h.hidden = 1
   AND r.id IN (SELECT root_id FROM folders WHERE id = :folder_id)
 ORDER BY here DESC, source_type, source_name
"""

_VAULT_SOURCES_FOR_OBJECT = splice(
    """
SELECT 'person' AS source_type, p.id AS source_id, p.name AS source_name, 1 AS here
  FROM people p JOIN person_user_state h ON h.person_id = p.id
 WHERE :object_type = 'person' AND p.id = :object_id
   AND h.user_id = :viewer AND h.hidden = 1
UNION ALL
SELECT 'collection', c.id, c.name, 1
  FROM collections c JOIN collection_user_state h ON h.collection_id = c.id
 WHERE :object_type = 'collection' AND c.id = :object_id
   AND h.user_id = :viewer AND h.hidden = 1
UNION ALL
SELECT 'root', r.id, r.name, 1
  FROM library_roots r JOIN root_user_state h ON h.root_id = r.id
 WHERE :object_type = 'root' AND r.id = :object_id
   AND h.user_id = :viewer AND h.hidden = 1
UNION ALL
SELECT 'tag', t.id, t.name, 1
  FROM tags t JOIN tag_user_state h ON h.tag_id = t.id
 WHERE :object_type = 'tag' AND t.id = :object_id
   AND h.user_id = :viewer AND h.hidden = 1
UNION ALL
SELECT 'site', pl.id, pl.name, CASE WHEN pl.id = :object_id THEN 1 ELSE 0 END
  FROM ({{SITE_REACH}}) reach
  JOIN sites pl ON pl.id = reach.ancestor_id
  JOIN site_user_state h ON h.site_id = pl.id
 WHERE :object_type = 'site' AND reach.site_id = :object_id
   AND h.user_id = :viewer AND h.hidden = 1
UNION ALL
SELECT 'song', sg.id, sg.name, 1
  FROM songs sg JOIN song_user_state h ON h.song_id = sg.id
 WHERE :object_type = 'song' AND sg.id = :object_id
   AND h.user_id = :viewer AND h.hidden = 1
""",
    SITE_REACH=SITE_REACH,
)
