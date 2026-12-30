# SPDX-License-Identifier: AGPL-3.0-or-later
"""What was rated, decided, filed, arrived, removed and done by Sift on a day: the statements and
the readers, registered in `metrics.STATEMENTS`.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from sift.kernel.access.arrivals import ADDED_AND_HERE, ADDED_AND_HERE_BY_SITE, Fetch
from sift.kernel.access.history_events import NOTHING_HIDDEN
from sift.kernel.db import Row
from sift.kernel.sql_splice import splice

# Files rated and starred, each file once a day however often its rating moved; only files, or a
# month of rating people would read as files rated.
RATED = """
SELECT '' AS key, COUNT(*) AS whole, SUM(x.hid) AS hidden
  FROM (SELECT o.subject_id, MAX(o.subject_id IN (SELECT value FROM json_each(:hidden))) AS hid
          FROM opinions o
         WHERE o.user_id = :user AND o.at >= :start AND o.at < :end
           AND o.kind = 'rating' AND o.subject_kind = 'asset' AND o.after IS NOT NULL
         GROUP BY o.subject_id) x
HAVING COUNT(*) > 0
"""


STARRED = """
SELECT '' AS key, COUNT(*) AS whole, SUM(x.hid) AS hidden
  FROM (SELECT o.subject_id, MAX(o.subject_id IN (SELECT value FROM json_each(:hidden))) AS hid
          FROM opinions o
         WHERE o.user_id = :user AND o.at >= :start AND o.at < :end
           AND o.kind = 'favorite' AND o.subject_kind = 'asset' AND o.after = 1
         GROUP BY o.subject_id) x
HAVING COUNT(*) > 0
"""


# A press is an opinion that raised the count; taking one back lowers it and is not a press.
O_PRESSES = """
SELECT '' AS key, COUNT(*) AS whole,
       SUM(o.subject_id IN (SELECT value FROM json_each(:hidden))) AS hidden
  FROM opinions o
 WHERE o.user_id = :user AND o.at >= :start AND o.at < :end
   AND o.kind = 'o' AND o.subject_kind = 'asset' AND COALESCE(o.after, 0) > COALESCE(o.before, 0)
HAVING COUNT(*) > 0
"""


O_FILE = """
SELECT o.subject_id AS key, COUNT(*) AS whole,
       SUM(o.subject_id IN (SELECT value FROM json_each(:hidden))) AS hidden
  FROM opinions o
 WHERE o.user_id = :user AND o.at >= :start AND o.at < :end
   AND o.kind = 'o' AND o.subject_kind = 'asset' AND COALESCE(o.after, 0) > COALESCE(o.before, 0)
 GROUP BY o.subject_id
"""


# One row per file rated, so a period counts distinct files rather than days.
RATED_FILE = """
SELECT o.subject_id AS key, 1 AS whole,
       MAX(o.subject_id IN (SELECT value FROM json_each(:hidden))) AS hidden
  FROM opinions o
 WHERE o.user_id = :user AND o.at >= :start AND o.at < :end
   AND o.kind = 'rating' AND o.subject_kind = 'asset' AND o.after IS NOT NULL
 GROUP BY o.subject_id
"""


# One row per file starred that day; a star switched on, never one taken off.
STARRED_FILE = """
SELECT o.subject_id AS key, COUNT(*) AS whole,
       SUM(o.subject_id IN (SELECT value FROM json_each(:hidden))) AS hidden
  FROM opinions o
 WHERE o.user_id = :user AND o.at >= :start AND o.at < :end
   AND o.kind = 'favorite' AND o.subject_kind = 'asset' AND COALESCE(o.after, 0) = 1
 GROUP BY o.subject_id
"""


# A decision is a judgement on an Organize queue, undone ones left out, so a file renamed or moved is
# none. It is hidden where History keeps its line from the User while Hidden is locked, or where a
# file of it was in their Hidden as it was deleted.
_DECIDED_HERE = splice(
    """
SELECT s.value ->> 0 AS start, d.queue AS queue,
       CASE WHEN 1 = 1 {{NOTHING_HIDDEN}}
             AND NOT EXISTS (SELECT 1 FROM workbench_decision_subjects gone
                               JOIN file_departure_viewers v
                                 ON v.user_id = :viewer AND v.asset_id = gone.subject_id
                              WHERE gone.decision_id = d.id AND gone.kind = 'asset'
                                AND v.concealed = 1)
            THEN 0 ELSE 1 END AS hid
  FROM json_each(:days) s
 CROSS JOIN workbench_decisions d
 WHERE d.actor_id = :viewer AND d.actor_kind = 'user'
   AND d.decided_at >= s.value ->> 0 AND d.decided_at < s.value ->> 1
   AND d.queue NOT IN ('ledger', 'batch-rename', 'file-move') AND d.reversed_at IS NULL
""",
    NOTHING_HIDDEN=NOTHING_HIDDEN,
)

DECIDED = splice(
    "SELECT x.start AS start, '' AS key, COUNT(*) AS whole, SUM(x.hid) AS hidden"
    " FROM ({{HERE}}) x GROUP BY x.start",
    HERE=_DECIDED_HERE,
)

DECIDED_QUEUE = splice(
    "SELECT x.start AS start, x.queue AS key, COUNT(*) AS whole, SUM(x.hid) AS hidden"
    " FROM ({{HERE}}) x GROUP BY x.start, x.queue",
    HERE=_DECIDED_HERE,
)

_IS_ADMIN = "SELECT role = 'admin' AS admin FROM users WHERE id = :user"


def _one_day(params: Mapping[str, Any]) -> str:
    """The day asked about as the `:days` of a statement that counts any number of them."""
    return json.dumps([[params["start"], params["end"]]])


async def _as_history_reads(
    statement: str, fetch: Fetch, params: Mapping[str, Any]
) -> Sequence[Row]:
    """The statement with what History's rule binds: this User, with Hidden locked."""
    admin = any(row["admin"] for row in await fetch(_IS_ADMIN, {"user": params["user"]}))
    return await fetch(
        statement,
        {
            "viewer": params["user"],
            "days": _one_day(params),
            "reveal": 0,
            "admin": int(admin),
        },
    )


async def decided(fetch: Fetch, params: Mapping[str, Any]) -> Sequence[Row]:
    return await _as_history_reads(DECIDED, fetch, params)


async def decided_queue(fetch: Fetch, params: Mapping[str, Any]) -> Sequence[Row]:
    return await _as_history_reads(DECIDED_QUEUE, fetch, params)


def days_together(fetch: Fetch, days: Sequence[tuple[int, int]]) -> Fetch:
    """`fetch` for one User's figures of any of `days`, the decisions and the files that arrived on
    them all read at the first ask: a hide leaves every day to be asked again, and a year of them
    one at a time is a year of reads."""
    every = json.dumps(days)
    read: dict[str, Sequence[Row]] = {}
    together = (DECIDED, DECIDED_QUEUE, FILES_ADDED, FILES_ADDED_SITE)

    async def ask(statement: str, params: Any = ()) -> Sequence[Row]:
        if statement == _IS_ADMIN:
            if statement not in read:
                read[statement] = await fetch(statement, params)
            return read[statement]
        if statement not in together:
            return await fetch(statement, params)
        if statement not in read:
            read[statement] = await fetch(statement, {**params, "days": every})
        [[start, _]] = json.loads(params["days"])
        return [row for row in read[statement] if row["start"] == start]

    return ask


# Faces this User named, by face: the `track_ids` of the three naming acts' receipts
# (`FACE_NAMING_ACTS`), read only where the payload is JSON so one bad receipt stops nothing. A face
# is hidden with its file, found through the face a rescan found it again as, or with the person it
# was named as; one that is gone is hidden where any file of its press is, or was as it went.
FACES_NAMED = """
SELECT '' AS key, COUNT(*) AS whole,
       SUM(CASE
           WHEN EXISTS (SELECT 1 FROM workbench_decision_subjects s
                          JOIN person_user_state h
                            ON h.person_id = s.subject_id AND h.user_id = :user AND h.hidden = 1
                         WHERE s.decision_id = x.id AND s.kind = 'person') THEN 1
           WHEN x.file IS NOT NULL
           THEN NOT EXISTS (SELECT 1 FROM viewer_assets va
                             WHERE va.user_id = :user AND va.asset_id = x.file AND va.concealed = 0)
           ELSE EXISTS (SELECT 1 FROM workbench_decision_subjects s
                         WHERE s.decision_id = x.id AND s.kind = 'asset'
                           AND (EXISTS (SELECT 1 FROM viewer_assets va
                                         WHERE va.user_id = :user AND va.asset_id = s.subject_id
                                           AND va.concealed = 1)
                                OR EXISTS (SELECT 1 FROM file_departure_viewers v
                                            WHERE v.user_id = :user AND v.asset_id = s.subject_id
                                              AND v.concealed = 1)))
           END) AS hidden
  FROM (SELECT d.id,
               COALESCE((SELECT t.asset_id FROM face_tracks t WHERE t.id = f.value),
                        (SELECT n.asset_id FROM face_successors n WHERE n.track_id = f.value))
                 AS file
          FROM workbench_decisions d,
               json_each(CASE WHEN json_valid(d.payload)
                               AND json_type(d.payload, '$.track_ids') = 'array'
                              THEN d.payload ELSE '{}' END, '$.track_ids') f
         WHERE d.actor_id = :user AND d.actor_kind = 'user'
           AND d.decided_at >= :start AND d.decided_at < :end
           AND d.queue = 'identified' AND d.verb = 'decided' AND d.reversed_at IS NULL
           AND CASE WHEN json_valid(d.payload) THEN json_extract(d.payload, '$.act') END
               IN ('named-groups', 'agreed-with-matches', 'agreed-with-proposals')) x
HAVING COUNT(*) > 0
"""


# The files filed under a Username or a Site by this User: the ledger's `filed`, counted by file.
FILES_FILED = """
SELECT '' AS key, COUNT(DISTINCT x.subject_id) AS whole,
       COUNT(DISTINCT CASE WHEN NOT EXISTS (SELECT 1 FROM viewer_assets va
                                             WHERE va.user_id = :user
                                               AND va.asset_id = x.subject_id
                                               AND va.concealed = 0)
                           THEN x.subject_id END) AS hidden
  FROM workbench_decisions d
  JOIN workbench_decision_subjects x ON x.decision_id = d.id AND x.kind = 'asset'
 WHERE d.actor_id = :user AND d.actor_kind = 'user'
   AND d.decided_at >= :start AND d.decided_at < :end
   AND d.verb = 'filed' AND d.reversed_at IS NULL
HAVING COUNT(*) > 0
"""


# Files that arrived: those still on record as the access layer lists them, and those since gone from
# what was kept as each went, counted for a User as `FILES_REMOVED` counts them.
FILES_ADDED = splice(
    """
SELECT x.start AS start, '' AS key, COUNT(*) AS whole, SUM(x.concealed) AS hidden
  FROM ({{HERE}}
        UNION ALL
        SELECT s.value ->> 0, COALESCE(v.concealed, 0)
          FROM json_each(:days) s
          CROSS JOIN file_departures f
          LEFT JOIN file_departure_viewers v ON v.user_id = :user AND v.asset_id = f.asset_id
         WHERE f.arrived_at >= s.value ->> 0 AND f.arrived_at < s.value ->> 1
           AND (v.user_id IS NOT NULL
                OR (f.viewers_known = 0
                    AND EXISTS (SELECT 1 FROM users u WHERE u.id = :user AND u.role = 'admin')))) x
 GROUP BY x.start
""",
    HERE=ADDED_AND_HERE,
)


# The same by Site, a hidden Site hiding every file it reaches.
FILES_ADDED_SITE = splice(
    """
SELECT x.start AS start, x.site_id AS key, COUNT(*) AS whole,
       CASE WHEN EXISTS (SELECT 1 FROM site_user_state h
                          WHERE h.user_id = :user AND h.site_id = x.site_id AND h.hidden = 1)
            THEN COUNT(*) ELSE SUM(x.concealed) END AS hidden
  FROM ({{HERE}}
        UNION ALL
        SELECT s.value ->> 0, f.asset_id, j.value, COALESCE(v.concealed, 0)
          FROM json_each(:days) s
          CROSS JOIN file_departures f
          JOIN json_each(f.site_ids) j
          LEFT JOIN file_departure_viewers v ON v.user_id = :user AND v.asset_id = f.asset_id
         WHERE f.arrived_at >= s.value ->> 0 AND f.arrived_at < s.value ->> 1
           AND (v.user_id IS NOT NULL
                OR (f.viewers_known = 0
                    AND EXISTS (SELECT 1 FROM users w WHERE w.id = :user AND w.role = 'admin')))) x
 GROUP BY x.start, x.site_id
""",
    HERE=ADDED_AND_HERE_BY_SITE,
)


async def files_added(fetch: Fetch, params: Mapping[str, Any]) -> Sequence[Row]:
    return await fetch(FILES_ADDED, {"user": params["user"], "days": _one_day(params)})


async def files_added_site(fetch: Fetch, params: Mapping[str, Any]) -> Sequence[Row]:
    return await fetch(FILES_ADDED_SITE, {"user": params["user"], "days": _one_day(params)})


# Files that left, from what was kept as each went (`schema.file_departures`): counted for a User who
# could see the file then; one kept with nobody counts for an admin only. Not History's deleted
# lines, which miss the leftovers sweep and would count a guest's unshared files.
FILES_REMOVED = """
SELECT '' AS key, COUNT(*) AS whole, COALESCE(SUM(v.concealed), 0) AS hidden
  FROM file_departures f
  LEFT JOIN file_departure_viewers v ON v.user_id = :user AND v.asset_id = f.asset_id
 WHERE f.ended_at >= :start AND f.ended_at < :end
   AND (v.user_id IS NOT NULL
        OR (f.viewers_known = 0
            AND EXISTS (SELECT 1 FROM users u WHERE u.id = :user AND u.role = 'admin')))
HAVING COUNT(*) > 0
"""


# What Sift did (admins only): runs' time by family, under the day a run started (the index).
WORK_MS_FAMILY = """
SELECT r.family AS key, SUM(r.worker_ms) AS whole, 0 AS hidden
  FROM work_runs r
 WHERE r.started_at >= :start AND r.started_at < :end AND r.finished_at IS NOT NULL
 GROUP BY r.family
"""


# In milliseconds: the faces slice stamps a face with `now_ms()` and the day is bound in seconds.
FACES_FOUND = """
SELECT '' AS key, COUNT(*) AS whole,
       SUM(NOT EXISTS (SELECT 1 FROM viewer_assets va
                        WHERE va.user_id = :user AND va.asset_id = t.asset_id
                          AND va.concealed = 0)) AS hidden
  FROM face_tracks t
 WHERE t.created_at >= :start * 1000 AND t.created_at < :end * 1000
HAVING COUNT(*) > 0
"""


# `work_runs.files` is JSON by kind; summed as a column it is text read as 0, so the `n`s are
# added from the JSON, and a value that is not JSON counts nothing. For a User with any file in
# Hidden, or deleted while there, a run's files less those its History line (`FilesDone.kept`) says
# they were not shown, a file it lists as it is now; all of a run whose line does not say.
# A run that makes fingerprints beside other things (a pressed Fingerprints task, an import) is a
# Generate run, and says how many of each it made in `products`: a video's two are one file.
FINGERPRINTS_MADE = """
WITH h AS MATERIALIZED (
  SELECT EXISTS (SELECT 1 FROM viewer_assets va
                  WHERE va.user_id = :user AND va.concealed = 1)
      OR EXISTS (SELECT 1 FROM file_departure_viewers v
                  WHERE v.user_id = :user AND v.concealed = 1) AS hides
),
r AS MATERIALIZED (
  SELECT CASE WHEN w.family = 'fingerprint' THEN
           (SELECT SUM(COALESCE(json_extract(f.value, '$.n'), 0))
              FROM json_each(CASE WHEN json_valid(w.files) THEN w.files ELSE '{}' END) f)
         ELSE MAX(COALESCE(json_extract(w.products, '$.fingerprints.n'), 0),
                  COALESCE(json_extract(w.products, '$.music.n'), 0)) END AS n,
         CASE WHEN h.hides THEN
           (SELECT CASE WHEN json_valid(e.payload) THEN e.payload END
              FROM workbench_decision_subjects s
              JOIN workbench_decisions e ON e.id = s.decision_id AND e.verb = 'ran'
             WHERE s.kind = 'run' AND s.subject_id = w.id LIMIT 1) END AS line
    FROM h, work_runs w
   WHERE w.started_at >= :start AND w.started_at < :end AND w.finished_at IS NOT NULL
     AND (w.family = 'fingerprint'
          OR (json_valid(w.products)
              AND (json_extract(w.products, '$.fingerprints.n') > 0
                   OR json_extract(w.products, '$.music.n') > 0)))
)
SELECT '' AS key, SUM(r.n) AS whole,
       CASE WHEN h.hides THEN SUM(MIN(r.n, CASE
           WHEN json_type(r.line, '$.only') = 'array'
           THEN CASE WHEN EXISTS (SELECT 1 FROM viewer_assets va
                                   WHERE va.user_id = :user AND va.concealed = 0
                                     AND va.asset_id = json_extract(r.line, '$.only[0]')) THEN 0
                     WHEN json_type(r.line, '$.only[2]') = 'array'
                      AND NOT EXISTS (SELECT 1 FROM viewer_assets va
                                       WHERE va.user_id = :user
                                         AND va.asset_id = json_extract(r.line, '$.only[0]'))
                      AND NOT EXISTS (SELECT 1 FROM json_each(r.line, '$.only[2]') u
                                       WHERE u.value = :user) THEN 0
                     ELSE r.n END
           WHEN json_extract(r.line, '$.hidden.unnamed') = 0
           THEN COALESCE(json_extract(r.line, '$.hidden.users."' || :user || '"[0]'), 0)
                + (SELECT COALESCE(SUM(COALESCE(
                            json_extract(r.line, '$.hidden.again."' || k.id || '"[0]'), 1)), 0)
                     FROM (SELECT value AS id, key AS at FROM json_each(r.line, '$.each.new.ids')
                           UNION ALL
                           SELECT value, key + json_array_length(r.line, '$.each.new.ids')
                             FROM json_each(r.line, '$.each.files.ids')) k
                     LEFT JOIN viewer_assets va ON va.user_id = :user AND va.asset_id = k.id
                    WHERE va.concealed = 1
                       OR (va.asset_id IS NULL
                           AND k.at IN (SELECT value FROM json_each(
                                 r.line, '$.hidden.users."' || :user || '"[2]'))))
           ELSE r.n END)) ELSE 0 END AS hidden
  FROM h, r
HAVING SUM(r.n) > 0
"""
