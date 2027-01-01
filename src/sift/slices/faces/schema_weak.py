# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.db import Connection
from sift.kernel.sql_splice import splice
from sift.slices.faces.schema_waiting import SEEN_60

RECOGNIZER, WEAK_BELOW = "w600k-r50", 14.0
LEAST_FACES = 10

WEIGHED = splice(
    """
SELECT p.id AS id,
       COALESCE(p.recognizer = '{{RECOGNIZER}}', 0) AND COUNT(t.id) >= {{LEAST}}
       AND 2 * SUM(COALESCE((
             SELECT d.strength > 0 AND d.strength < {{WEAK}} FROM face_detections d
              WHERE d.track_id = t.id ORDER BY d.quality DESC, d.id LIMIT 1), 0)
           ) > COUNT(t.id) AS weak
  FROM face_piles p LEFT JOIN face_tracks t ON t.pile_id = p.id AND t.person_id IS NULL
 WHERE (p.size >= {{LEAST}} OR p.mostly_weak = 1)
   AND (:every = 1 OR p.id IN (SELECT value FROM json_each(:piles)))
 GROUP BY p.id HAVING weak <> p.mostly_weak
""",
    LEAST=str(LEAST_FACES),
    RECOGNIZER=RECOGNIZER,
    WEAK=str(WEAK_BELOW),
)
MARK = "UPDATE face_piles SET mostly_weak = ? WHERE id = ?"


async def to_version_60(connection: Connection) -> None:
    rows = await connection.execute_fetchall(WEIGHED, {"every": 1, "piles": "[]"})
    await connection.executemany(MARK, [(int(row["weak"]), str(row["id"])) for row in rows])
    for statement in SEEN_60:
        await connection.execute(statement)
