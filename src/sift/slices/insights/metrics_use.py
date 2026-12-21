# SPDX-License-Identifier: AGPL-3.0-or-later
"""How a User uses Sift itself: where files were opened from, the time on each kind of device and
on each screen. Registered in `metrics.STATEMENTS`.

A screen is keyed by its kind and never by what it was about: a person's page counts towards People
and its id is never read, so no figure here names a thing.
"""

from __future__ import annotations

from typing import Final

#: The walls a visit names by the client's own word (`page_visits.ref` where `place = 'wall'`),
#: written out again in `SCREEN_MS` and held equal by `test_use_metrics`. Not Hidden: time there
#: would say the User has something hidden.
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

#: The pages about one thing or one place, keyed by their kind alone.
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

# The day's views outside Theater that began this day, by the screen the file was opened from. A
# sitting that did not record it is left out, never guessed. A hidden file's view, and any view
# opened from Hidden, is the hidden part.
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

# Time in Sift this day by the kind of device each visit was on: `session_ms:session`'s time,
# added up by the visit's kind. A visit whose device said no kind is left out.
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

# Time each kind of screen was in front, filed on the day its visit opened. A wall is keyed by its
# word; every other page by its kind, so `ref` is read for a wall only.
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
