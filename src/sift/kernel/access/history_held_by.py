# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who has an act held back by a file in their Hidden, as the triggers of `history_held_presses` ask
it for each file an act gains: told by what is kept of its press, never by reading its files again.
"""

from __future__ import annotations

from typing import Final

from sift.kernel.sql_splice import splice

#: For the length of one write: whether a User has an act held by a file (`_BY_ITS_PRESS`).
ASKED_TABLE: Final = """CREATE TABLE IF NOT EXISTS workbench_held_asked (
  act_id  TEXT NOT NULL,
  user_id TEXT NOT NULL,
  held    INTEGER NOT NULL,
  PRIMARY KEY (act_id, user_id)
) WITHOUT ROWID"""


def put(template: str, **parts: str) -> str:
    for name, part in parts.items():
        template = template.replace("{{" + name + "}}", part)
    return template


# Whether the User `{{U}}` has the act `{{D}}`, on one file or a few, held by a file but `{{BUT}}`.
HELD_BY_ANOTHER = """((({{D}}.object_kind = 'asset') AND EXISTS (
        SELECT 1 FROM workbench_held_files oh
         WHERE oh.user_id = {{U}} AND oh.file_id = {{D}}.object_id))
     OR EXISTS (SELECT 1 FROM workbench_decision_subjects os
                 CROSS JOIN workbench_held_files oh
                    ON oh.user_id = {{U}} AND oh.file_id = os.subject_id
                 WHERE os.decision_id = {{D}}.id AND os.kind = 'asset'{{BUT}}))"""
MANY_HELD = "({{R}}.by_object = 1 OR ({{R}}.named > 0 AND {{R}}.files >= {{R}}.named))"

# How many acts of its press on one file or a few, `q` among them, the User of `c` has held, and how
# many the press has: up to three, NULL past that.
_FEW_HELD = put(
    """(c.acts - (SELECT COUNT(*) FROM workbench_held_many m
                WHERE m.press_id = q.press_id AND m.user_id = c.user_id AND {{HELD}}))""",
    HELD=put(MANY_HELD, R="m"),
)
_FEW_THERE = """(SELECT CASE WHEN COUNT(*) < 4 THEN COUNT(*) END
             FROM (SELECT 1 FROM workbench_decisions f
                    WHERE f.press_id = q.press_id AND f.touched IS NULL LIMIT 4))"""
# Whether the User of `c` has the act `q`, which says nothing of how many files it is on, held by a
# file. A receipt is on as many as its press, so its files are not read for each file it gains: none
# or all of the press's held says it, and where some are, one write reads them once.
_BY_ITS_PRESS = put(
    """CASE {{FEW_HELD}} WHEN 0 THEN 0 WHEN {{FEW_THERE}} THEN 1
     ELSE COALESCE((SELECT a.held FROM workbench_held_asked a
                     WHERE a.act_id = q.id AND a.user_id = c.user_id), {{BY_ANOTHER}}) END""",
    FEW_HELD=_FEW_HELD,
    FEW_THERE=_FEW_THERE,
    BY_ANOTHER=put(HELD_BY_ANOTHER, D="q", U="c.user_id"),
)
_ITS_PRESS = """workbench_decisions q
          CROSS JOIN workbench_held_presses c ON c.press_id = q.press_id AND c.acts > 0"""
# Those who have the act `{{ACT}}` held by a file, however many it is on.
HELD_BY = put(
    """(SELECT c.user_id FROM {{ITS_PRESS}}
         WHERE q.id = {{ACT}} AND q.touched IS NULL AND {{HELD_THERE}}
        UNION
        SELECT m.user_id FROM workbench_held_many m WHERE m.act_id = {{ACT}} AND {{HELD}})""",
    ITS_PRESS=_ITS_PRESS,
    HELD_THERE=put(_BY_ITS_PRESS, BUT=""),
    HELD=put(MANY_HELD, R="m"),
)
_BUT_THIS = " AND os.subject_id <> NEW.subject_id"
# The Users an act on one file or a few comes to be held for by the file `NEW` it now names: read
# before its press's sums take it in, which are what says it was not held.
NEWLY = put(
    """(SELECT h.user_id
  FROM workbench_held_files h CROSS JOIN workbench_decisions d ON d.id = NEW.decision_id
 WHERE h.file_id = NEW.subject_id AND d.touched IS NULL AND NOT EXISTS (
       SELECT 1 FROM {{ITS_PRESS}}
        WHERE q.id = d.id AND c.user_id = h.user_id AND {{HELD_THERE}}))""",
    ITS_PRESS=_ITS_PRESS,
    HELD_THERE=put(_BY_ITS_PRESS, BUT=_BUT_THIS),
)
ASK_ONCE = splice(
    """INSERT INTO workbench_held_asked (act_id, user_id, held)
SELECT q.id, c.user_id, {{BY_ANOTHER}} FROM {{ITS_PRESS}}
 WHERE q.id = NEW.decision_id AND q.touched IS NULL
   AND {{FEW_HELD}} <> 0 AND {{FEW_HELD}} IS NOT {{FEW_THERE}}
   AND NOT EXISTS (SELECT 1 FROM workbench_held_asked a
                    WHERE a.act_id = q.id AND a.user_id = c.user_id)""",
    BY_ANOTHER=put(HELD_BY_ANOTHER, D="q", U="c.user_id", BUT=_BUT_THIS),
    ITS_PRESS=_ITS_PRESS,
    FEW_HELD=_FEW_HELD,
    FEW_THERE=_FEW_THERE,
)
HELD_NOW = """UPDATE workbench_held_asked SET held = 1
 WHERE act_id = NEW.decision_id AND held = 0
   AND user_id IN (SELECT h.user_id FROM workbench_held_files h WHERE h.file_id = NEW.subject_id)"""
