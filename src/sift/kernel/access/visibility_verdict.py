# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.access.viewer import Viewer, reveals_existence
from sift.kernel.access.visibility_tables import _filled
from sift.kernel.sql_splice import splice

FOLDER_CHAIN_RESTRICT = """
EXISTS (SELECT 1 FROM folder_ancestry an
         CROSS JOIN acl_grants g ON g.object_type = 'folder' AND g.object_id = an.ancestor_id
                                AND g.subject_user_id = p.user_id AND g.effect = 'restrict'
        WHERE an.folder_id = l.folder_id)"""

NEAREST_FOLDER_SHARE = """
(SELECT MAX(g.effect = 'share')
   FROM folder_ancestry an
   CROSS JOIN acl_grants g ON g.object_type = 'folder' AND g.object_id = an.ancestor_id
                          AND g.subject_user_id = p.user_id
  WHERE an.folder_id = l.folder_id
  GROUP BY an.depth ORDER BY an.depth LIMIT 1)"""

ROOT_RESTRICT = """
(EXISTS (SELECT 1 FROM acl_grants g
          WHERE g.subject_user_id = p.user_id AND g.object_type = 'root' AND g.object_id = l.root_id
            AND g.effect = 'restrict')
 OR EXISTS (SELECT 1 FROM acl_grants g
             WHERE g.subject_user_id = p.user_id AND g.object_type = 'global'
               AND g.object_id IS NULL AND g.effect = 'restrict'))"""


ROOT_SHARE = """
COALESCE((SELECT MAX(g.effect = 'share') FROM acl_grants g
           WHERE g.subject_user_id = p.user_id AND g.object_type = 'root' AND g.object_id = l.root_id),
         (SELECT MAX(g.effect = 'share') FROM acl_grants g
           WHERE g.subject_user_id = p.user_id AND g.object_type = 'global' AND g.object_id IS NULL),
         0)"""

ROOT_HIDDEN = """
EXISTS (SELECT 1 FROM root_user_state h
         WHERE h.root_id = l.root_id AND h.user_id = p.user_id AND h.hidden = 1)"""

FOLDER_CHAIN_HIDDEN = """
EXISTS (SELECT 1 FROM folder_ancestry an
         CROSS JOIN folder_user_state h ON h.folder_id = an.ancestor_id
                                       AND h.user_id = p.user_id AND h.hidden = 1
        WHERE an.folder_id = l.folder_id)"""

PLACE_REACHED_JOIN = "\n  LEFT JOIN folder_ancestry fa ON fa.folder_id = l.folder_id AND fa.ancestor_id = l.folder_id"

PLACE_RESTRICTED = splice(
    """CASE WHEN l.folder_id IS NULL THEN CASE WHEN {{ROOT_RESTRICT}} THEN 1 ELSE 0 END
     WHEN fa.folder_id IS NULL THEN 1
     WHEN {{FOLDER_CHAIN_RESTRICT}} OR {{ROOT_RESTRICT}} THEN 1
     ELSE 0 END""",
    ROOT_RESTRICT=ROOT_RESTRICT,
    FOLDER_CHAIN_RESTRICT=FOLDER_CHAIN_RESTRICT,
)

PLACE_SHARED = splice(
    """CASE WHEN l.folder_id IS NULL THEN {{ROOT_SHARE}}
     WHEN fa.folder_id IS NULL THEN 0
     ELSE COALESCE({{NEAREST_FOLDER_SHARE}}, {{ROOT_SHARE}}) END""",
    ROOT_SHARE=ROOT_SHARE,
    NEAREST_FOLDER_SHARE=NEAREST_FOLDER_SHARE,
)

PLACE_VAULTED = splice(
    """CASE WHEN l.folder_id IS NULL THEN CASE WHEN {{ROOT_HIDDEN}} THEN 1 ELSE 0 END
     WHEN fa.folder_id IS NULL THEN 1
     ELSE CASE WHEN {{ROOT_HIDDEN}} OR {{FOLDER_CHAIN_HIDDEN}} THEN 1 ELSE 0 END END""",
    ROOT_HIDDEN=ROOT_HIDDEN,
    FOLDER_CHAIN_HIDDEN=FOLDER_CHAIN_HIDDEN,
)


PLACE_BITS_OF_COPIES = splice(
    """
(SELECT MAX(s.r) * 4 + MAX(CASE WHEN s.r = 0 AND s.s = 1 THEN 1 ELSE 0 END) * 2 + MAX(s.v)
   FROM (SELECT CASE WHEN r.id IS NULL THEN 1 ELSE {{PLACE_RESTRICTED}} END AS r,
                CASE WHEN r.id IS NULL THEN 0 ELSE {{PLACE_SHARED}} END AS s,
                CASE WHEN r.id IS NULL THEN 1 ELSE {{PLACE_VAULTED}} END AS v
           FROM asset_locations l
           LEFT JOIN library_roots r ON r.id = l.root_id{{PLACE_REACHED_JOIN}}
          WHERE l.asset_id = p.asset_id) s)""",
    PLACE_RESTRICTED=PLACE_RESTRICTED,
    PLACE_SHARED=PLACE_SHARED,
    PLACE_VAULTED=PLACE_VAULTED,
    PLACE_REACHED_JOIN=PLACE_REACHED_JOIN,
)

PHYSICAL_BITS = """
(SELECT MAX(pl.restricted) * 4
      + MAX(CASE WHEN pl.restricted = 0 AND pl.shared = 1 THEN 1 ELSE 0 END) * 2
      + MAX(pl.vaulted)
   FROM asset_locations l
   JOIN visibility_places pl ON pl.user_id = p.user_id AND pl.root_id = l.root_id
                            AND pl.place = COALESCE(l.folder_id, '')
  WHERE l.asset_id = p.asset_id)"""

PLACES = "<<PLACES>>"

_PLACE_ROWS = splice(
    """
INSERT INTO visibility_places (user_id, root_id, place, restricted, shared, vaulted)
SELECT l.user_id, l.root_id, COALESCE(l.folder_id, ''),
       CASE WHEN r.id IS NULL THEN 1 ELSE {{PLACE_RESTRICTED}} END,
       CASE WHEN r.id IS NULL THEN 0 ELSE {{PLACE_SHARED}} END,
       CASE WHEN r.id IS NULL THEN 1 ELSE {{PLACE_VAULTED}} END
  FROM (<<PLACES>>) l
  JOIN (SELECT id AS user_id FROM users) p ON p.user_id = l.user_id
  LEFT JOIN library_roots r ON r.id = l.root_id{{PLACE_REACHED_JOIN}}""",
    PLACE_RESTRICTED=PLACE_RESTRICTED,
    PLACE_SHARED=PLACE_SHARED,
    PLACE_VAULTED=PLACE_VAULTED,
    PLACE_REACHED_JOIN=PLACE_REACHED_JOIN,
)

ANY_COPY_MISSING = """CASE WHEN NOT EXISTS (SELECT 1 FROM asset_locations al
                              WHERE al.asset_id = a.id AND al.status = 'present')
            THEN 1 ELSE 0 END"""

FILE_SEEN_BY_VIEWER = """EXISTS (SELECT 1 FROM viewer_assets seen
                WHERE seen.asset_id = link.asset_id AND seen.user_id = :viewer
                  AND (:reveal = 1 OR seen.concealed = 0))"""


def seen_by(viewer: Viewer) -> dict[str, object]:
    return {"viewer": viewer.id, "reveal": 1 if reveals_existence(viewer) else 0}


CONCEALED_BY_THIS_FILE = """CASE WHEN EXISTS (SELECT 1 FROM asset_user_state h
                          WHERE h.asset_id = a.id AND h.user_id = :viewer AND h.hidden = 1)
            THEN 1 ELSE 0 END"""

_FILE_SITES = """WITH RECURSIVE up(site_id) AS (SELECT s0.id FROM asset_usernames aa
  JOIN usernames ac ON ac.id = aa.username_id JOIN sites s0 ON s0.id = ac.site_id
  WHERE aa.asset_id = p.asset_id
  UNION SELECT s.parent_id FROM up JOIN sites s ON s.id = up.site_id WHERE s.parent_id IS NOT NULL)
SELECT site_id FROM up"""

LOGICAL_BITS = _filled(
    """
(SELECT MAX(g.effect = 'restrict') * 2 + MAX(g.effect = 'share')
   FROM (SELECT 'tag' AS kind, tag_id AS object FROM asset_tags WHERE asset_id = p.asset_id
         UNION ALL
         SELECT 'person', person_id FROM asset_people WHERE asset_id = p.asset_id
         UNION ALL
         SELECT 'collection', collection_id FROM collection_items WHERE asset_id = p.asset_id
         UNION ALL
         SELECT 'site', up.site_id FROM (<<FILE_SITES>>) up
         UNION ALL
         SELECT 'photo_set', photo_set_id FROM photo_set_items WHERE asset_id = p.asset_id
         UNION ALL
         SELECT 'song', song_id FROM song_files WHERE asset_id = p.asset_id) m
   CROSS JOIN acl_grants g ON g.object_type = m.kind AND g.object_id = m.object
                          AND +g.subject_user_id = p.user_id)""",
    FILE_SITES=_FILE_SITES,
)

ITEM_BITS = """
(SELECT MAX(g.effect = 'restrict') * 2 + MAX(g.effect = 'share')
   FROM acl_grants g
  WHERE g.subject_user_id = p.user_id AND g.object_type = 'item' AND g.object_id = p.asset_id)"""

_HIDDEN_ITSELF = """
EXISTS (SELECT 1 FROM asset_user_state h
         WHERE h.asset_id = p.asset_id AND h.user_id = p.user_id AND h.hidden = 1)"""

_HIDDEN_BY_MEMBERSHIP = _filled(
    """
EXISTS (SELECT 1 FROM asset_people ap
         JOIN person_user_state hp ON hp.person_id = ap.person_id
        WHERE ap.asset_id = p.asset_id AND hp.user_id = p.user_id AND hp.hidden = 1)
OR EXISTS (SELECT 1 FROM collection_items ci
            JOIN collection_user_state hc ON hc.collection_id = ci.collection_id
           WHERE ci.asset_id = p.asset_id AND hc.user_id = p.user_id AND hc.hidden = 1)
OR EXISTS (SELECT 1 FROM asset_tags vt
            JOIN tag_user_state ht ON ht.tag_id = vt.tag_id
           WHERE vt.asset_id = p.asset_id AND ht.user_id = p.user_id AND ht.hidden = 1)
OR (EXISTS (SELECT 1 FROM site_user_state hz WHERE hz.user_id = p.user_id AND hz.hidden = 1)
    AND EXISTS (SELECT 1 FROM (<<FILE_SITES>>) up
                 CROSS JOIN site_user_state hl ON hl.site_id = up.site_id
                 WHERE hl.user_id = p.user_id AND hl.hidden = 1))
OR EXISTS (SELECT 1 FROM photo_set_items vp
            JOIN photo_set_user_state hs ON hs.photo_set_id = vp.photo_set_id
           WHERE vp.asset_id = p.asset_id AND hs.user_id = p.user_id AND hs.hidden = 1)
OR EXISTS (SELECT 1 FROM song_files vs
            JOIN song_user_state hg ON hg.song_id = vs.song_id
           WHERE vs.asset_id = p.asset_id AND hg.user_id = p.user_id AND hg.hidden = 1)""",
    FILE_SITES=_FILE_SITES,
)

LADDER_ADMITS = """CASE WHEN (<<S>>.lo & 2) = 2 THEN 0
            WHEN (<<S>>.it & 2) = 2 THEN 0
            WHEN (<<S>>.ph & 4) = 4 THEN 0
            WHEN (<<S>>.it & 1) = 1 THEN 1
            WHEN (<<S>>.ph & 2) = 2 OR (<<S>>.lo & 1) = 1 THEN 1
            ELSE 0 END"""


LADDER_RESTRICTS = """CASE WHEN (<<S>>.lo & 2) = 2 OR (<<S>>.it & 2) = 2 OR (<<S>>.ph & 4) = 4
            THEN 1 ELSE 0 END"""


def ladder_admits(alias: str) -> str:
    return _filled(LADDER_ADMITS, S=alias)


def ladder_restricts(alias: str) -> str:
    return _filled(LADDER_RESTRICTS, S=alias)


PAIRS = "<<PAIRS>>"

_VERDICT_ROWS = splice(
    """
SELECT x.user_id, x.asset_id,
       CASE WHEN x.hidden = 1 OR (x.ph & 1) = 1 OR x.lv = 1 THEN 1 ELSE 0 END AS concealed
  FROM (SELECT p.user_id, p.asset_id, u.role,
               COALESCE({{PHYSICAL_BITS}}, 0) AS ph,
               COALESCE({{LOGICAL_BITS}}, 0) AS lo,
               COALESCE({{ITEM_BITS}}, 0) AS it,
               CASE WHEN {{HIDDEN_ITSELF}} THEN 1 ELSE 0 END AS hidden,
               CASE WHEN {{HIDDEN_BY_MEMBERSHIP}} THEN 1 ELSE 0 END AS lv
          FROM (<<PAIRS>>) p
          JOIN users u ON u.id = p.user_id
         WHERE EXISTS (SELECT 1 FROM asset_locations al WHERE al.asset_id = p.asset_id)
         LIMIT -1) x
 WHERE x.role = 'admin'
    OR {{LADDER}} = 1""",
    LADDER=ladder_admits("x"),
    PHYSICAL_BITS=PHYSICAL_BITS,
    LOGICAL_BITS=LOGICAL_BITS,
    ITEM_BITS=ITEM_BITS,
    HIDDEN_ITSELF=_HIDDEN_ITSELF,
    HIDDEN_BY_MEMBERSHIP=_HIDDEN_BY_MEMBERSHIP,
)

if _VERDICT_ROWS.count(PAIRS) != 1:  # pragma: no cover
    raise RuntimeError("the verdict statement must take its pairs in exactly one place")
