# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

DAY_WALLS = """
WITH c AS MATERIALIZED (
  SELECT COALESCE(q.theater_session, '') AS session, q.started_at,
         MAX(q.started_at * 1000, :start * 1000) AS a,
         MIN(q.started_at * 1000
             + MIN(q.duration_ms, CASE WHEN COALESCE(q.kind, 'video') = 'video'
                                       THEN MAX(900000, 3 * COALESCE(q.length_ms, 0))
                                       ELSE 900000 END),
             :end * 1000) AS b,
         q.asset_id IN (SELECT value FROM json_each(:hidden)) AS hid
    FROM plays q
   WHERE q.user_id = :user AND COALESCE(q.screen, '') = 'theater'
     AND q.started_at >= :start - 86400 AND q.started_at < :end
),
i AS (
  SELECT session, MIN(a) AS a, MAX(b) AS b
    FROM (SELECT session, a, b,
                 SUM(fresh) OVER (PARTITION BY session ORDER BY a, b
                                  ROWS UNBOUNDED PRECEDING) AS stretch
            FROM (SELECT session, a, b,
                         COALESCE(a > MAX(b) OVER (PARTITION BY session ORDER BY a, b
                                                   ROWS BETWEEN UNBOUNDED PRECEDING
                                                   AND 1 PRECEDING), 1) AS fresh
                    FROM c WHERE b > a))
   GROUP BY session, stretch
)
SELECT i.session, i.a, i.b, g.hid, g.first >= :start AS began,
       COALESCE(t.arrangement_id, '') AS wall
  FROM i
  JOIN (SELECT session, MIN(started_at) AS first, MIN(CASE WHEN b > a THEN hid END) AS hid
          FROM c GROUP BY session) g ON g.session = i.session
  LEFT JOIN theater_sessions t ON t.user_id = :user AND t.session = i.session
"""


VIEWED_MS = """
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
i AS (
  SELECT value ->> 0 AS session, value ->> 1 AS a, value ->> 2 AS b, value ->> 3 AS hid,
         value ->> 4 AS began, value ->> 5 AS wall
    FROM json_each(:walls)
),
w AS (
  SELECT session, SUM(b - a) AS ms, MIN(hid) AS hid, MIN(began) AS began, MIN(wall) AS wall
    FROM i GROUP BY session
),
s AS (
  SELECT kind, ms, hid, began, asset_id FROM v WHERE NOT in_theater
  UNION ALL
  SELECT 'theater', ms, hid, began, NULL FROM w
)
SELECT '' AS key, SUM(ms) AS whole, SUM(ms * hid) AS hidden FROM s HAVING COUNT(*) > 0
"""


VIEWED_MS_KIND = """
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
i AS (
  SELECT value ->> 0 AS session, value ->> 1 AS a, value ->> 2 AS b, value ->> 3 AS hid,
         value ->> 4 AS began, value ->> 5 AS wall
    FROM json_each(:walls)
),
w AS (
  SELECT session, SUM(b - a) AS ms, MIN(hid) AS hid, MIN(began) AS began, MIN(wall) AS wall
    FROM i GROUP BY session
),
s AS (
  SELECT kind, ms, hid, began, asset_id FROM v WHERE NOT in_theater
  UNION ALL
  SELECT 'theater', ms, hid, began, NULL FROM w
)
SELECT kind AS key, SUM(ms) AS whole, SUM(ms * hid) AS hidden FROM s GROUP BY kind
"""


SITTINGS = """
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
i AS (
  SELECT value ->> 0 AS session, value ->> 1 AS a, value ->> 2 AS b, value ->> 3 AS hid,
         value ->> 4 AS began, value ->> 5 AS wall
    FROM json_each(:walls)
),
w AS (
  SELECT session, SUM(b - a) AS ms, MIN(hid) AS hid, MIN(began) AS began, MIN(wall) AS wall
    FROM i GROUP BY session
),
s AS (
  SELECT kind, ms, hid, began, asset_id FROM v WHERE NOT in_theater
  UNION ALL
  SELECT 'theater', ms, hid, began, NULL FROM w
)
SELECT '' AS key, COUNT(*) AS whole, SUM(hid) AS hidden FROM s WHERE began HAVING COUNT(*) > 0
"""


SITTINGS_KIND = """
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
i AS (
  SELECT value ->> 0 AS session, value ->> 1 AS a, value ->> 2 AS b, value ->> 3 AS hid,
         value ->> 4 AS began, value ->> 5 AS wall
    FROM json_each(:walls)
),
w AS (
  SELECT session, SUM(b - a) AS ms, MIN(hid) AS hid, MIN(began) AS began, MIN(wall) AS wall
    FROM i GROUP BY session
),
s AS (
  SELECT kind, ms, hid, began, asset_id FROM v WHERE NOT in_theater
  UNION ALL
  SELECT 'theater', ms, hid, began, NULL FROM w
)
SELECT kind AS key, COUNT(*) AS whole, SUM(hid) AS hidden FROM s WHERE began GROUP BY kind
"""


VIEWED_MS_HOUR = """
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
i AS (
  SELECT value ->> 0 AS session, value ->> 1 AS a, value ->> 2 AS b, value ->> 3 AS hid,
         value ->> 4 AS began, value ->> 5 AS wall
    FROM json_each(:walls)
),
x AS (
  SELECT hid, a, b FROM v WHERE NOT in_theater AND b > a
  UNION ALL
  SELECT hid, a, b FROM i
),
y AS (
  SELECT hid, a, b,
         a / 1000
         - CAST(strftime('%M', a / 1000, 'unixepoch', 'localtime') AS INTEGER) * 60
         - CAST(strftime('%S', a / 1000, 'unixepoch', 'localtime') AS INTEGER) AS slot
    FROM x
  UNION ALL
  SELECT hid, a, b, slot + 3600 FROM y WHERE (slot + 3600) * 1000 < b
),
z AS (
  SELECT hid, slot, MIN(b, (slot + 3600) * 1000) - MAX(a, slot * 1000) AS ms FROM y
)
SELECT strftime('%H', slot, 'unixepoch', 'localtime') AS key,
       SUM(ms) AS whole, SUM(ms * hid) AS hidden
  FROM z GROUP BY key
"""


# quirk: SQLite's %w counts the days of the week from Sunday, where Python counts from Monday
VIEWED_MS_WEEKDAY = """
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
i AS (
  SELECT value ->> 0 AS session, value ->> 1 AS a, value ->> 2 AS b, value ->> 3 AS hid,
         value ->> 4 AS began, value ->> 5 AS wall
    FROM json_each(:walls)
),
w AS (
  SELECT session, SUM(b - a) AS ms, MIN(hid) AS hid, MIN(began) AS began, MIN(wall) AS wall
    FROM i GROUP BY session
),
s AS (
  SELECT kind, ms, hid, began, asset_id FROM v WHERE NOT in_theater
  UNION ALL
  SELECT 'theater', ms, hid, began, NULL FROM w
)
SELECT CAST((CAST(strftime('%w', :start, 'unixepoch', 'localtime') AS INTEGER) + 6) % 7
            AS TEXT) AS key,
       SUM(ms) AS whole, SUM(ms * hid) AS hidden
  FROM s HAVING COUNT(*) > 0
"""


THEATER_MS_WALL = """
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
i AS (
  SELECT value ->> 0 AS session, value ->> 1 AS a, value ->> 2 AS b, value ->> 3 AS hid,
         value ->> 4 AS began, value ->> 5 AS wall
    FROM json_each(:walls)
),
w AS (
  SELECT session, SUM(b - a) AS ms, MIN(hid) AS hid, MIN(began) AS began, MIN(wall) AS wall
    FROM i GROUP BY session
)
SELECT wall AS key, SUM(ms) AS whole, SUM(ms * hid) AS hidden FROM w GROUP BY wall
"""


THEATER_FILES = """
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
)
SELECT COALESCE(t.arrangement_id, '') AS key, COUNT(DISTINCT v.asset_id) AS whole,
       COUNT(DISTINCT CASE WHEN v.hid THEN v.asset_id END) AS hidden
  FROM v LEFT JOIN theater_sessions t ON t.user_id = :user AND t.session = v.theater_session
 WHERE v.in_theater AND v.began AND v.asset_id IS NOT NULL
 GROUP BY COALESCE(t.arrangement_id, '')
"""
