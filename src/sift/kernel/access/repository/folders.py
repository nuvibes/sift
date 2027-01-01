# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.access.kept_counts import BYTES, FILES, CountsOf, kept_counts
from sift.kernel.access.visibility_verdict import (
    PLACE_REACHED_JOIN,
    PLACE_RESTRICTED,
    PLACE_SHARED,
    PLACE_VAULTED,
)
from sift.kernel.sql_splice import splice

_FOLDERS = """
{{LEAD}}SELECT f.*,
       CASE WHEN EXISTS (SELECT 1 FROM folder_user_state h
                          WHERE h.folder_id = f.id AND h.user_id = :viewer AND h.hidden = 1)
            THEN 1 ELSE 0 END AS vault,
       {{PLACE_VAULTED}} AS concealed
  FROM {{FROM}}
  JOIN (SELECT :viewer AS user_id) p
  JOIN (SELECT id AS folder_id, root_id FROM folders) l ON l.folder_id = f.id{{PLACE_REACHED_JOIN}}
 WHERE (:folder_id IS NULL OR f.id = :folder_id)
   AND (:folder_ids IS NULL OR f.id IN (SELECT value FROM json_each(:folder_ids)))
   AND (:places IS NULL OR f.id IN (SELECT x.id FROM json_each(:places) j
                                     JOIN folders x ON x.root_id = json_extract(j.value, '$[0]')
                                                   AND x.rel_path = json_extract(j.value, '$[1]')))
   AND (:parent_id IS NULL OR f.parent_id = :parent_id)
   AND (:root_id   IS NULL OR f.root_id = :root_id)
   AND (:top_level = 0 OR f.parent_id IS NULL)
   AND (
     :is_admin = 1
     OR ({{PLACE_RESTRICTED}} = 0 AND {{PLACE_SHARED}} = 1)
   )
   AND (:reveal = 1 OR {{PLACE_VAULTED}} = 0)
 ORDER BY f.rel_path{{TIED}}
"""

_PLACE_RULES = {
    "PLACE_VAULTED": PLACE_VAULTED,
    "PLACE_REACHED_JOIN": PLACE_REACHED_JOIN,
    "PLACE_RESTRICTED": PLACE_RESTRICTED,
    "PLACE_SHARED": PLACE_SHARED,
}

_VISIBLE_FOLDERS = splice(_FOLDERS, LEAD="", FROM="folders f", TIED="", **_PLACE_RULES)

_THE_NAMED = """WITH theirs(id) AS (
  SELECT :folder_id WHERE :folder_id IS NOT NULL
  UNION SELECT value FROM json_each(:folder_ids)
  UNION SELECT x.id FROM json_each(:places) j
          JOIN folders x ON x.root_id = json_extract(j.value, '$[0]')
                        AND x.rel_path = json_extract(j.value, '$[1]')
)
"""

_THE_REACHED = splice(
    """WITH RECURSIVE
libraries(root_id) AS (
  SELECT g.object_id FROM acl_grants g
   WHERE g.subject_user_id = :viewer AND g.object_type = 'root' AND g.effect = 'share'
  UNION
  SELECT r.id FROM library_roots r
   WHERE EXISTS (SELECT 1 FROM acl_grants g WHERE g.subject_user_id = :viewer
                    AND g.object_type = 'global' AND g.effect = 'share')
),
tops(id) AS (
  SELECT t.id FROM libraries b CROSS JOIN folders t ON t.root_id = b.root_id AND t.rel_path = ''
  UNION ALL
  SELECT t.id FROM libraries b CROSS JOIN folders t ON t.root_id = b.root_id
   WHERE t.parent_id IS NULL
     AND NOT EXISTS (SELECT 1 FROM folders y WHERE y.root_id = b.root_id AND y.rel_path = '')
),
begun(id) AS (
  SELECT l.folder_id
    FROM (SELECT id FROM tops
          UNION
          SELECT g.object_id FROM acl_grants g
           WHERE g.subject_user_id = :viewer AND g.object_type = 'folder' AND g.effect = 'share') b
    CROSS JOIN (SELECT id AS folder_id, root_id FROM folders) l ON l.folder_id = b.id
    CROSS JOIN (SELECT :viewer AS user_id) p{{PLACE_REACHED_JOIN}}
   WHERE (:root_id IS NULL OR l.root_id = :root_id) AND {{PLACE_RESTRICTED}} = 0
),
theirs(id) AS (
  SELECT id FROM begun
  UNION
  SELECT c.id
    FROM (SELECT id AS folder_id, root_id FROM folders WHERE id = :parent_id) l
    CROSS JOIN (SELECT :viewer AS user_id) p{{PLACE_REACHED_JOIN}}
    CROSS JOIN folders c ON c.parent_id = l.folder_id
   WHERE {{PLACE_RESTRICTED}} = 0 AND {{PLACE_SHARED}} = 1
  UNION
  SELECT c.id FROM theirs r CROSS JOIN folders c ON c.parent_id = r.id
   WHERE :parent_id IS NULL AND :top_level = 0
     AND NOT EXISTS (SELECT 1 FROM acl_grants g
                      WHERE g.object_type = 'folder' AND g.object_id = c.id
                        AND g.subject_user_id = :viewer AND g.effect = 'restrict')
)
""",
    PLACE_REACHED_JOIN=PLACE_REACHED_JOIN,
    PLACE_RESTRICTED=PLACE_RESTRICTED,
    PLACE_SHARED=PLACE_SHARED,
)

_FROM_THEIRS = {"FROM": "theirs CROSS JOIN folders f ON f.id = theirs.id", "TIED": ", f.rowid"}
_NAMED_FOLDERS = splice(_FOLDERS, LEAD=_THE_NAMED, **_FROM_THEIRS, **_PLACE_RULES)
_REACHED_FOLDERS = splice(_FOLDERS, LEAD=_THE_REACHED, **_FROM_THEIRS, **_PLACE_RULES)


def visible_folders_query(*, admin: bool, named: bool) -> str:
    if admin:
        return _VISIBLE_FOLDERS
    return _NAMED_FOLDERS if named else _REACHED_FOLDERS


_FOLDER_FILES = "permitted - CASE WHEN :reveal = 1 THEN 0 ELSE concealed END"
_FOLDER_BYTES = "permitted_bytes - CASE WHEN :reveal = 1 THEN 0 ELSE concealed_bytes END"

_COUNT_FILES_UNDER = splice(
    """
SELECT {{FILES}} AS files, {{BYTES}} AS bytes
  FROM {{KEPT}}
 WHERE user_id = :viewer AND kind = 'folder' AND object_id = :folder_id
""",
    KEPT=kept_counts(
        CountsOf.THING, *FILES, *BYTES, reader=":viewer", kind="'folder'", object_id=":folder_id"
    ),
    FILES=_FOLDER_FILES,
    BYTES=_FOLDER_BYTES,
)

_COPIES_UNDER = """
SELECT COUNT(*) AS copies
  FROM folder_ancestry an
  CROSS JOIN asset_locations l ON l.folder_id = an.folder_id AND l.status = 'present'
  CROSS JOIN viewer_assets v ON v.asset_id = l.asset_id AND v.user_id = :viewer
 WHERE an.ancestor_id = :folder_id
   AND (:reveal = 1 OR v.concealed = 0)
"""

_FOLDER_FILE_COUNTS = splice(
    """
SELECT object_id AS folder_id, {{FILES}} AS files
  FROM {{KEPT}}
 WHERE user_id = :viewer AND kind = 'folder'
   AND object_id IN (SELECT value FROM json_each(:folder_ids))
   AND {{FILES}} > 0
""",
    KEPT=kept_counts(CountsOf.THING, *FILES, reader=":viewer", kind="'folder'"),
    FILES=_FOLDER_FILES,
)

_FOLDER_FACTS = splice(
    """
SELECT object_id AS folder_id, {{FILES}} AS files, {{BYTES}} AS bytes
  FROM {{KEPT}}
 WHERE user_id = :viewer AND kind = 'folder'
   AND object_id IN (SELECT value FROM json_each(:folder_ids))
""",
    KEPT=kept_counts(CountsOf.THING, *FILES, *BYTES, reader=":viewer", kind="'folder'"),
    FILES=_FOLDER_FILES,
    BYTES=_FOLDER_BYTES,
)

_KEPT_NEWEST = "CASE WHEN :reveal = 1 THEN c.newest ELSE c.newest_shown END"
_NEWEST_FILE = splice(
    """
SELECT f.value AS folder_id,
       CASE WHEN {{KEPT}} IS NULL THEN NULL
            WHEN EXISTS (SELECT 1 FROM viewer_assets k
                          WHERE k.user_id = :viewer AND k.asset_id = {{KEPT}}
                            AND (:reveal = 1 OR k.concealed = 0)) THEN {{KEPT}}
            ELSE (SELECT l.asset_id
                    FROM folder_ancestry an
                    CROSS JOIN asset_locations l ON l.folder_id = an.folder_id
                    CROSS JOIN viewer_assets v ON v.asset_id = l.asset_id AND v.user_id = :viewer
                    CROSS JOIN assets a ON a.id = l.asset_id
                   WHERE an.ancestor_id = f.value AND (:reveal = 1 OR v.concealed = 0)
                   ORDER BY a.added_at DESC, a.id DESC LIMIT 1) END AS cover
  FROM json_each(:folder_ids) f
  CROSS JOIN {{FOLDERS}} c
    ON c.user_id = :viewer AND c.kind = 'folder' AND c.object_id = f.value
""",
    FOLDERS=kept_counts(
        CountsOf.THING, "newest", "newest_shown", reader=":viewer", kind="'folder'"
    ),
    KEPT=_KEPT_NEWEST,
)

_NEWEST_UNDER = splice(
    "SELECT n.folder_id, a.added_at AS newest FROM ({{NEWEST}}) n CROSS JOIN assets a ON a.id = n.cover",
    NEWEST=_NEWEST_FILE,
)

FOLDERS_ABOVE = """
SELECT an.folder_id, an.ancestor_id
  FROM json_each(:folder_ids) w
  CROSS JOIN folder_ancestry an ON an.folder_id = w.value AND an.depth > 0
"""

FOLDER_FILES_KEPT = splice(
    """
SELECT object_id AS folder_id, {{FILES}} AS files
  FROM {{KEPT}}
 WHERE user_id = :viewer AND kind = 'folder'
   AND object_id IN (SELECT value FROM json_each(:folder_ids))
""",
    KEPT=kept_counts(CountsOf.THING, *FILES, reader=":viewer", kind="'folder'"),
    FILES=_FOLDER_FILES,
)

NAMES_KEPT = splice(
    """
SELECT n.value AS name, {{FILES}} AS files
  FROM json_each(:names) n
  CROSS JOIN {{KEPT}} c
    ON c.user_id = :viewer AND c.kind = 'place' AND c.object_id = n.value
""",
    KEPT=kept_counts(CountsOf.THING, *FILES, reader=":viewer", kind="'place'"),
    FILES=_FOLDER_FILES,
)

FOLDERS_PER_NAME = "SELECT name, COUNT(*) AS folders FROM folders GROUP BY name"

FOLDERS_HOLDING = splice(
    """
SELECT f.id AS folder_id, f.name AS name
  FROM {{KEPT}} c
  CROSS JOIN folders f ON f.id = c.object_id
 WHERE c.user_id = :viewer AND c.kind = 'folder' AND c.permitted > 0
""",
    KEPT=kept_counts(CountsOf.THING, "permitted", reader=":viewer", kind="'folder'"),
)

_FOLDER_COVERS = _NEWEST_FILE

_COUNT_FOLDERS_UNDER = """
SELECT COUNT(*) - 1 AS folders
  FROM folder_ancestry an
 WHERE an.ancestor_id = :folder_id
"""


_SET_FOLDER_VAULT = """
INSERT INTO folder_user_state (folder_id, user_id, hidden, hidden_at, updated_at)
VALUES (:folder_id, :viewer, :hidden, :hidden_at, :now)
ON CONFLICT(folder_id, user_id) DO UPDATE SET
  hidden = excluded.hidden, hidden_at = excluded.hidden_at, updated_at = excluded.updated_at
"""
