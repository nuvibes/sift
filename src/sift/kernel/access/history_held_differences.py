# SPDX-License-Identifier: AGPL-3.0-or-later
"""What is kept of what Hidden's files hold back (`history_held_presses`, `history_held_things`)
against the record summed again, for tests and checks."""

from __future__ import annotations

from typing import Final

from sift.kernel.access.history_held_by import HELD_BY_ANOTHER
from sift.kernel.access.history_held_presses import FILES_NAMED
from sift.kernel.access.history_held_things import stands, untold
from sift.kernel.db import Database
from sift.kernel.sql_splice import splice

#: What is kept that is not the files counted in and the record summed again, either way round, and
#: a file counted in or not that Hidden says otherwise of. Empty is the only right answer.
DIFFERENCES: Final = splice(
    """
WITH many AS (
  SELECT h.user_id, d.id AS act_id, d.press_id, COUNT(*) AS files, {{NAMED}} AS named
    FROM workbench_held_files h
    JOIN workbench_decision_subjects s ON s.kind = 'asset' AND s.subject_id = h.file_id
    JOIN workbench_decisions d ON d.id = s.decision_id AND d.touched IS NOT NULL
   GROUP BY h.user_id, d.id
), acts AS (
  SELECT u.id AS user_id, d.press_id AS press_id, d.id AS id
    FROM users u CROSS JOIN workbench_decisions d
   WHERE d.press_id IS NOT NULL
     AND CASE WHEN d.touched IS NULL THEN {{BY_ANOTHER}}
         ELSE (d.object_kind = 'asset' AND EXISTS (SELECT 1 FROM workbench_held_files h
                 WHERE h.user_id = u.id AND h.file_id = d.object_id))
           OR EXISTS (SELECT 1 FROM many m
                       WHERE m.user_id = u.id AND m.act_id = d.id AND m.files = m.named) END
), about AS (
  SELECT h.user_id AS user_id, d.press_id AS press_id, h.file_id AS file, 1 AS about
    FROM workbench_held_files h
    JOIN workbench_decision_subjects s ON s.kind = 'asset' AND s.subject_id = h.file_id
    JOIN workbench_decisions d ON d.id = s.decision_id WHERE d.press_id IS NOT NULL
  UNION
  SELECT h.user_id, d.press_id, h.file_id, 0 FROM workbench_held_files h
    JOIN workbench_decisions d ON d.object_kind = 'asset' AND d.object_id = h.file_id
   WHERE d.press_id IS NOT NULL
), summed AS (
  SELECT a.user_id, a.press_id, 1 AS acts, {{UNTOLD}} AS untold, {{STANDS}} AS standing,
         0 AS objects, 0 AS files
    FROM acts a JOIN workbench_decisions d ON d.id = a.id
  UNION ALL SELECT user_id, press_id, 0, 0, 0, about = 0, about = 1 FROM about
), presses AS (
  SELECT a.user_id, a.press_id, SUM(a.acts) AS acts, SUM(a.untold) AS untold,
         SUM(a.standing) AS standing, SUM(a.objects) AS objects, SUM(a.files) AS files,
         SUM(a.acts) >= (SELECT COUNT(*) FROM workbench_decisions d WHERE d.press_id = a.press_id)
           AND EXISTS (SELECT 1 FROM workbench_press_totals w
                        WHERE w.press_id = a.press_id AND w.whole = 1) AS whole,
         (SELECT d.verb FROM workbench_decisions d WHERE d.press_id = a.press_id AND d.closes = 1) AS verb,
         (SELECT d.queue = 'ledger' FROM workbench_decisions d
           WHERE d.press_id = a.press_id AND d.closes = 1) AS queue,
         (SELECT d.under FROM workbench_decisions d WHERE d.press_id = a.press_id AND d.closes = 1) AS under
    FROM summed a GROUP BY a.user_id, a.press_id
), named AS (
  SELECT a.press_id AS press_id, a.user_id AS user_id, 0 AS about, d.object_kind AS kind,
         d.object_id AS thing
    FROM acts a JOIN workbench_decisions d ON d.id = a.id
   WHERE d.object_kind IS NOT NULL AND d.object_id IS NOT NULL
  UNION ALL
  SELECT a.press_id, a.user_id, 1, s.kind, s.subject_id
    FROM acts a JOIN workbench_decision_subjects s ON s.decision_id = a.id
), things AS (
  SELECT n.press_id, n.user_id, n.about, n.kind, n.thing, COUNT(*) AS acts FROM named n
   WHERE NOT (n.kind = 'asset' AND EXISTS (SELECT 1 FROM workbench_held_files h
                 WHERE h.user_id = n.user_id AND h.file_id = n.thing))
   GROUP BY n.press_id, n.user_id, n.about, n.kind, n.thing
), kept AS (
  SELECT user_id, press_id, acts, untold, standing, objects, files, whole, verb, queue = 'ledger',
         under FROM workbench_held_presses
), kept_many AS (
  SELECT user_id, act_id, press_id, files, named FROM workbench_held_many WHERE files > 0
)
SELECT 'press' AS part, press_id AS thing FROM (SELECT * FROM presses EXCEPT SELECT * FROM kept)
UNION ALL SELECT 'press', press_id FROM (SELECT * FROM kept EXCEPT SELECT * FROM presses)
UNION ALL SELECT 'thing', thing
            FROM (SELECT * FROM things EXCEPT SELECT * FROM workbench_held_things)
UNION ALL SELECT 'thing', thing
            FROM (SELECT * FROM workbench_held_things EXCEPT SELECT * FROM things)
UNION ALL SELECT 'act', act_id FROM (SELECT * FROM many EXCEPT SELECT * FROM kept_many)
UNION ALL SELECT 'act', act_id FROM (SELECT * FROM kept_many EXCEPT SELECT * FROM many)
UNION ALL SELECT 'owed', file_id FROM workbench_held_owed
""",
    NAMED=splice(FILES_NAMED, ACT="d.id"),
    BY_ANOTHER=splice(HELD_BY_ANOTHER, D="d", U="u.id", BUT=""),
    UNTOLD=untold("d"),
    STANDS=stands("d"),
)


async def held_differences(database: Database) -> list[tuple[str, str]]:
    """Every row kept here that the record summed again does not give, by part and thing. A walk of
    the whole record, for tests and checks."""
    return [(str(row["part"]), str(row["thing"])) for row in await database.fetch_all(DIFFERENCES)]
