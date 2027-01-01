# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import Final

WALLS: Final = (
    "library",
    "search",
    "favorites",
    "recent",
    "loops",
    "downloads",
    "start",
    "theater",
    "people",
    "tags",
    "sites",
    "collections",
    "photo_sets",
    "songs",
)

PAGES: Final = (
    "person",
    "tag",
    "site",
    "collection",
    "photo_set",
    "song",
    "folder",
    "settings",
    "organize",
    "insights",
)

OPENED_FROM = """
SELECT p.opened_from AS key, COUNT(*) AS whole,
       SUM(p.asset_id IN (SELECT value FROM json_each(:hidden)) OR p.opened_from = 'hidden')
         AS hidden
  FROM plays p
 WHERE p.id IN (SELECT value FROM json_each(:views)) AND p.user_id = :user
   AND p.started_at >= :start AND p.started_at < :end
   AND COALESCE(p.screen, '') <> 'theater' AND p.opened_from IS NOT NULL
 GROUP BY p.opened_from
"""

DEVICE_MS = """
WITH v AS (
  SELECT *, MAX(0, b - a) AS ms
    FROM (SELECT p.id, p.asset_id, COALESCE(p.kind, 'video') AS kind,
                 COALESCE(p.screen, '') = 'theater' AS in_theater, p.theater_session,
                 p.started_at, p.started_at >= :start AS began,
                 MAX(p.started_at * 1000, :start * 1000) AS a,
                 MIN(p.started_at * 1000
                     + MIN(p.duration_ms, CASE WHEN COALESCE(p.kind, 'video') = 'video'
                                               THEN MAX(900000, 3 * COALESCE(p.length_ms, 0))
                                               ELSE 900000 END),
                     :end * 1000) AS b,
                 p.asset_id IN (SELECT value FROM json_each(:hidden)) AS hid
            FROM plays p
           WHERE p.id IN (SELECT value FROM json_each(:views)) AND p.user_id = :user)
),
t AS (
  SELECT g.app_session_id AS session, g.front_ms AS ms
    FROM page_visits g
   WHERE g.user_id = :user AND g.opened_at_ms >= :start * 1000 AND g.opened_at_ms < :end * 1000
  UNION ALL
  SELECT (SELECT x.id FROM app_sessions x
           WHERE x.user_id = :user AND x.device_id = p.device_id
             AND x.started_at_ms <= v.started_at * 1000
             AND x.last_at_ms >= v.started_at * 1000 - 1800000
           ORDER BY x.started_at_ms DESC
           LIMIT 1) AS session, v.ms
    FROM v JOIN plays p ON p.id = v.id
   WHERE p.screen = 'panel'
)
SELECT x.client_kind AS key, SUM(t.ms) AS whole, 0 AS hidden
  FROM t
  JOIN app_sessions x ON x.id = t.session
 WHERE x.client_kind <> 'unknown'
 GROUP BY x.client_kind
"""

SCREEN_MS = """
SELECT CASE WHEN g.place = 'wall' THEN 'wall:' || g.ref ELSE g.place END AS key,
       SUM(g.front_ms) AS whole,
       SUM(CASE WHEN g.hidden THEN g.front_ms ELSE 0 END) AS hidden
  FROM page_visits g
 WHERE g.user_id = :user AND g.opened_at_ms >= :start * 1000 AND g.opened_at_ms < :end * 1000
   AND (g.place IN ('person', 'tag', 'site', 'collection', 'photo_set', 'song', 'folder',
                    'settings', 'organize', 'insights')
        OR (g.place = 'wall'
            AND g.ref IN ('library', 'search', 'favorites', 'recent', 'loops', 'downloads',
                          'start', 'theater', 'people', 'tags', 'sites', 'collections',
                          'photo_sets', 'songs')))
 GROUP BY 1
"""
