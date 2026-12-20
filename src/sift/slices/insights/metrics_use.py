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

# Time in Sift inside this day by the kind of device each visit was on, cut at both midnights as
# `session_ms:session` is. A visit whose device said no kind is left out.
DEVICE_MS = """
SELECT x.client_kind AS key,
       SUM(MIN(x.last_at_ms, :end * 1000) - MAX(x.started_at_ms, :start * 1000)) AS whole,
       0 AS hidden
  FROM app_sessions x
 WHERE x.user_id = :user AND x.started_at_ms < :end * 1000 AND x.last_at_ms > :start * 1000
   AND x.client_kind <> 'unknown'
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
