# SPDX-License-Identifier: AGPL-3.0-or-later
"""How many acts of each press each User's Hidden holds back by a file, kept as the record and
Hidden change, so App History's page reads a press's answer and never the acts of every hidden file.

`workbench_held_files` are the files counted in: every other table here is that list and the record
summed, and nothing else. A file whose verdict moved is owed (`workbench_held_owed`) and counted in
or out by the write that moved it, or, where that moved many, behind it a page per write. A reader
with a file owed reads the vault as if nothing were kept (`history_feed`), so these are never late.

What is held back by a person, a tag, a folder or a place is few, and read as it was.
"""

from __future__ import annotations

import asyncio
import json
import time
import weakref
from collections.abc import Awaitable, Callable, Sequence
from typing import Final

from sift.kernel import foreground
from sift.kernel.access import tables_held, visibility_refill
from sift.kernel.db import Connection, Database, after_boot, after_commit, before_commit
from sift.kernel.db_base import OperationalError
from sift.kernel.db_writer import PagePacer
from sift.kernel.log import get_logger
from sift.kernel.sql_splice import splice

log = get_logger(__name__)

# `named` and `files`: of an act on many files, how many it names and how many of those are counted
# in: held once all are. `by_object`: done with a file counted in, which holds it alone.
# A press's `verb`, `queue` and `under` are one act's, and say of every act of it what the feed
# narrows on: its key holds them, but for the queue of an act with no verb, which is a receipt's.
TABLES: Final = (
    """CREATE TABLE IF NOT EXISTS workbench_held_files (
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  file_id TEXT NOT NULL,
  PRIMARY KEY (user_id, file_id)
) WITHOUT ROWID""",
    "CREATE INDEX IF NOT EXISTS ix_workbench_held_files ON workbench_held_files(file_id)",
    """CREATE TABLE IF NOT EXISTS workbench_held_owed (
  user_id TEXT NOT NULL,
  file_id TEXT NOT NULL,
  PRIMARY KEY (user_id, file_id)
) WITHOUT ROWID""",
    "CREATE TABLE IF NOT EXISTS workbench_held_again (press_id TEXT PRIMARY KEY) WITHOUT ROWID",
    """CREATE TABLE IF NOT EXISTS workbench_held_many (
  user_id   TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  act_id    TEXT NOT NULL REFERENCES workbench_decisions(id) ON DELETE CASCADE,
  press_id  TEXT NOT NULL,
  files     INTEGER NOT NULL,
  named     INTEGER NOT NULL,
  by_object INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (act_id, user_id)
) WITHOUT ROWID""",
    "CREATE INDEX IF NOT EXISTS ix_workbench_held_many_press"
    " ON workbench_held_many(press_id, user_id)",
    """CREATE TABLE IF NOT EXISTS workbench_held_presses (
  user_id  TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  press_id TEXT NOT NULL,
  acts     INTEGER NOT NULL,
  whole    INTEGER NOT NULL DEFAULT 0,
  verb     TEXT,
  queue    TEXT,
  under    TEXT,
  PRIMARY KEY (press_id, user_id)
) WITHOUT ROWID""",
    "CREATE INDEX IF NOT EXISTS ix_workbench_held_presses_user"
    " ON workbench_held_presses(user_id, whole, under, verb, queue)",
    # The presses done with or about one thing, a file apart: those are counted above.
    "CREATE INDEX IF NOT EXISTS ix_workbench_press_objects_thing"
    " ON workbench_press_objects(object_kind, object_id) WHERE object_kind <> 'asset'",
    "CREATE INDEX IF NOT EXISTS ix_workbench_press_subjects_thing"
    " ON workbench_press_subjects(kind, subject_id) WHERE kind <> 'asset'",
)


def _put(template: str, **parts: str) -> str:
    for name, part in parts.items():
        template = template.replace("{{" + name + "}}", part)
    return template


# Whether the User `{{U}}` has the act `{{D}}`, on one file or a few, held by a file but `{{BUT}}`.
_BY_ANOTHER = """((({{D}}.object_kind = 'asset') AND EXISTS (
        SELECT 1 FROM workbench_held_files oh
         WHERE oh.user_id = {{U}} AND oh.file_id = {{D}}.object_id))
     OR EXISTS (SELECT 1 FROM workbench_decision_subjects os
                 CROSS JOIN workbench_held_files oh
                    ON oh.user_id = {{U}} AND oh.file_id = os.subject_id
                 WHERE os.decision_id = {{D}}.id AND os.kind = 'asset'{{BUT}}))"""
_MANY_HELD = "({{R}}.by_object = 1 OR ({{R}}.named > 0 AND {{R}}.files >= {{R}}.named))"

#: Whether the act `d` is counted among those the viewer's files hold back.
COUNTED: Final = splice(
    """(CASE WHEN d.touched IS NULL THEN {{BY_ANOTHER}}
     ELSE EXISTS (SELECT 1 FROM workbench_held_many m
                   WHERE m.user_id = :viewer AND m.act_id = d.id AND {{HELD}}) END)""",
    BY_ANOTHER=_put(_BY_ANOTHER, D="d", U=":viewer", BUT=""),
    HELD=_put(_MANY_HELD, R="m"),
)

# The acts of the presses `:presses` counted in for the viewer (`surely` 1), and those on many files
# that name one: by the acts of each press, or by the files counted in, whichever are fewer.
_ACTS_COUNTED = splice(
    """SELECT d.id AS id, {{COUNTED}} AS surely
  FROM json_each(:presses) p CROSS JOIN workbench_decisions d ON d.press_id = p.value
 WHERE {{COUNTED}}
    OR EXISTS (SELECT 1 FROM workbench_held_many m WHERE m.act_id = d.id AND m.user_id = :viewer)
""",
    COUNTED=COUNTED,
)
_ACTS_OF_FILES = splice(
    """SELECT d.id AS id, {{COUNTED}} AS surely
  FROM (SELECT s.decision_id AS id FROM json_each(:presses) p
         CROSS JOIN workbench_held_files h ON h.user_id = :viewer
         CROSS JOIN workbench_press_subjects t
            ON t.press_id = p.value AND t.kind = 'asset' AND t.subject_id = h.file_id
         CROSS JOIN workbench_decision_subjects s
            ON s.kind = 'asset' AND s.subject_id = h.file_id
        UNION
        SELECT o.id FROM json_each(:presses) p
         CROSS JOIN workbench_held_files h ON h.user_id = :viewer
         CROSS JOIN workbench_press_objects t
            ON t.press_id = p.value AND t.object_kind = 'asset' AND t.object_id = h.file_id
         CROSS JOIN workbench_decisions o INDEXED BY ix_workbench_object
            ON o.object_kind = 'asset' AND o.object_id = h.file_id) named
 CROSS JOIN workbench_decisions d ON d.id = named.id
 WHERE d.press_id IN (SELECT value FROM json_each(:presses))
""",
    COUNTED=COUNTED,
)
# The presses among `:presses` with an act counted in, each with how many acts it holds; and no
# more of the files counted in than those acts come to.
_PRESSES_COUNTED = """
SELECT w.press_id AS press_id, w.acts AS acts
  FROM json_each(:presses) p CROSS JOIN workbench_press_totals w ON w.press_id = p.value
 WHERE EXISTS (SELECT 1 FROM workbench_held_presses k
                WHERE k.press_id = w.press_id AND k.user_id = :viewer)
    OR EXISTS (SELECT 1 FROM workbench_held_many m
                WHERE m.press_id = w.press_id AND m.user_id = :viewer)
"""
_FEWER_FILES = (
    "SELECT COUNT(*) AS files FROM"
    " (SELECT 1 FROM workbench_held_files WHERE user_id = :viewer LIMIT :most)"
)


async def acts_counted(
    database: Database, viewer_id: str, presses: Sequence[str]
) -> dict[str, int]:
    """The acts of these presses their files hold back from the viewer (1), and those on many files
    that name one and are shown (0)."""
    bound = {"viewer": viewer_id, "presses": json.dumps(list(presses))}
    acts = {
        str(row["press_id"]): int(row["acts"])
        for row in await database.fetch_all(_PRESSES_COUNTED, bound)
    }
    if not acts:
        return {}
    (files,) = await database.fetch_all(
        _FEWER_FILES, {"viewer": viewer_id, "most": max(acts.values())}
    )
    found: dict[str, int] = {}
    for statement, few in ((_ACTS_COUNTED, True), (_ACTS_OF_FILES, False)):
        chosen = [one for one, n in acts.items() if (n <= int(files["files"])) is few]
        if chosen:
            bound = {"viewer": viewer_id, "presses": json.dumps(chosen)}
            found |= {
                str(row["id"]): int(row["surely"])
                for row in await database.fetch_all(statement, bound)
            }
    return found


#: Whether what is kept answers for the viewer: no file of theirs owed, every press summed, and no
#: filing that leaves a file of theirs without a row.
KEPT_ANSWERS: Final = """(NOT EXISTS (SELECT 1 FROM workbench_held_owed WHERE user_id = :viewer)
     AND NOT EXISTS (SELECT 1 FROM workbench_held_again)
     AND NOT EXISTS (SELECT 1 FROM workbench_press_totals WHERE whole = 0)
     AND NOT EXISTS (SELECT 1 FROM visibility_filing WHERE user_id = :viewer))"""

# Not OR IGNORE: inside a trigger that gives way to the statement that fired it.
_ONCE = " ON CONFLICT DO NOTHING"
# The press the act `{{ACT}}` is in summed again whole as the write ends.
_AGAIN = (
    "INSERT INTO workbench_held_again (press_id) SELECT q.press_id"  # noqa: S608
    " FROM workbench_decisions q WHERE q.id = {{ACT}} AND q.press_id IS NOT NULL" + _ONCE
)
_WAS_IN_AGAIN = (
    "INSERT INTO workbench_held_again (press_id)"
    " SELECT OLD.press_id WHERE OLD.press_id IS NOT NULL" + _ONCE
)
_NAMED = (
    "(SELECT COUNT(*) FROM workbench_decision_subjects n"
    " WHERE n.decision_id = {{ACT}} AND n.kind = 'asset')"
)
_ONE_MORE = " ON CONFLICT DO UPDATE SET acts = acts + excluded.acts"

# --- what an act does to them ---

# The Users who have the act `NEW`, on one file or a few, held by a file.
_HOLDERS = """(SELECT h.user_id FROM workbench_decision_subjects s
          CROSS JOIN workbench_held_files h ON h.file_id = s.subject_id
         WHERE s.decision_id = NEW.id AND s.kind = 'asset'
        UNION
        SELECT h.user_id FROM workbench_held_files h
         WHERE NEW.object_kind = 'asset' AND h.file_id = NEW.object_id)"""
_LABELLED = splice(
    """UPDATE workbench_held_presses SET acts = acts - 1
 WHERE press_id = OLD.press_id AND NEW.touched IS NULL AND user_id IN {{HOLDERS}};
INSERT INTO workbench_held_presses (user_id, press_id, acts)
SELECT user_id, NEW.press_id, 1 FROM {{HOLDERS}}
 WHERE NEW.touched IS NULL AND NEW.press_id IS NOT NULL{{ONE_MORE}};
UPDATE workbench_held_many SET press_id = NEW.press_id WHERE act_id = NEW.id;
INSERT INTO workbench_held_many (user_id, act_id, press_id, files, named, by_object)
SELECT h.user_id, NEW.id, NEW.press_id, 0, 0, 1 FROM workbench_held_files h
 WHERE OLD.press_id IS NULL AND NEW.touched IS NOT NULL AND NEW.object_kind = 'asset'
   AND h.file_id = NEW.object_id;
INSERT INTO workbench_held_again (press_id)
SELECT NEW.press_id WHERE NEW.press_id IS NOT NULL
   AND OLD.press_id IN (SELECT press_id FROM workbench_held_again){{ONCE}}""",
    ONCE=_ONCE,
    HOLDERS=_HOLDERS,
    ONE_MORE=_ONE_MORE,
)
_FILE_NAMED = splice(
    """UPDATE workbench_held_many SET named = named + 1 WHERE act_id = NEW.decision_id;
INSERT INTO workbench_held_many (user_id, act_id, press_id, files, named)
SELECT h.user_id, d.id, d.press_id, 1, {{NAMED}}
  FROM workbench_held_files h CROSS JOIN workbench_decisions d ON d.id = NEW.decision_id
 WHERE h.file_id = NEW.subject_id AND d.touched IS NOT NULL
    ON CONFLICT DO UPDATE SET files = files + 1;
INSERT INTO workbench_held_presses (user_id, press_id, acts)
SELECT h.user_id, d.press_id, 1
  FROM workbench_held_files h CROSS JOIN workbench_decisions d ON d.id = NEW.decision_id
 WHERE h.file_id = NEW.subject_id AND d.touched IS NULL AND NOT {{BY_ANOTHER}}{{ONE_MORE}}""",
    NAMED=_put(_NAMED, ACT="d.id"),
    BY_ANOTHER=_put(_BY_ANOTHER, D="d", U="h.user_id", BUT=" AND os.subject_id <> NEW.subject_id"),
    ONE_MORE=_ONE_MORE,
)

_WAS_HELD, _IS_HELD = _put(_MANY_HELD, R="OLD"), _put(_MANY_HELD, R="NEW")
_ONE_LESS_WAS = (
    "UPDATE workbench_held_presses SET acts = acts - 1"  # noqa: S608
    " WHERE user_id = OLD.user_id AND press_id = OLD.press_id AND " + _WAS_HELD
)
_ONE_MORE_IS = (
    "INSERT INTO workbench_held_presses (user_id, press_id, acts)"
    " SELECT NEW.user_id, NEW.press_id, 1 WHERE " + _IS_HELD + _ONE_MORE
)
_WHOLE = """EXISTS (SELECT 1 FROM workbench_press_totals w
                 WHERE w.press_id = workbench_held_presses.press_id AND w.whole = 1
                   AND workbench_held_presses.acts >= w.acts)"""

# --- what a file does to them ---

_OWE_FILE = "INSERT INTO workbench_held_owed (user_id, file_id)"
# Of a User still there: one being deleted takes their rows along, and is owed nothing.
_OWE_ROW = _OWE_FILE + " SELECT id, {{R}}.{{FILE}} FROM users WHERE id = {{R}}.user_id" + _ONCE  # noqa: S608
# A file that came or went with a row kept of an earlier going.
_OWE_GONE = (
    _OWE_FILE + " SELECT went.user_id, {{R}}.id FROM users u CROSS JOIN gone_from_hidden went"  # noqa: S608
    " ON went.user_id = u.id AND went.kind = 'asset' WHERE went.thing_id = {{R}}.id" + _ONCE
)

TRIGGERS: Final[dict[str, str]] = {
    name: f"CREATE TRIGGER {name} {when} BEGIN {body}; END"
    for name, when, body in (
        ("workbench_held_labelled", "AFTER UPDATE OF press_id ON workbench_decisions", _LABELLED),
        (
            "workbench_held_file_named",
            "AFTER INSERT ON workbench_decision_subjects WHEN NEW.kind = 'asset'",
            _FILE_NAMED,
        ),
        # What no writer does today: the press is summed again whole as the write ends.
        (
            "workbench_held_file_changes",
            "AFTER UPDATE ON workbench_decision_subjects"
            " WHEN OLD.kind = 'asset' OR NEW.kind = 'asset'",
            _put(_AGAIN, ACT="OLD.decision_id") + "; " + _put(_AGAIN, ACT="NEW.decision_id"),
        ),
        (
            "workbench_held_file_unnamed",
            "AFTER DELETE ON workbench_decision_subjects WHEN OLD.kind = 'asset'",
            _put(_AGAIN, ACT="OLD.decision_id"),
        ),
        (
            "workbench_held_act_changes",
            "AFTER UPDATE OF touched, object_kind, object_id ON workbench_decisions"
            " WHEN (OLD.touched IS NULL) <> (NEW.touched IS NULL)"
            " OR ((OLD.object_kind = 'asset' OR NEW.object_kind = 'asset')"
            " AND (OLD.object_kind IS NOT NEW.object_kind OR OLD.object_id IS NOT NEW.object_id))",
            _WAS_IN_AGAIN + "; " + _put(_AGAIN, ACT="NEW.id"),
        ),
        (
            "workbench_held_act_goes",
            "AFTER DELETE ON workbench_decisions",
            _WAS_IN_AGAIN,
        ),
        ("workbench_held_many_in", "AFTER INSERT ON workbench_held_many", _ONE_MORE_IS),
        ("workbench_held_many_out", "AFTER DELETE ON workbench_held_many", _ONE_LESS_WAS),
        (
            "workbench_held_many_changes",
            "AFTER UPDATE ON workbench_held_many"
            f" WHEN OLD.press_id <> NEW.press_id OR {_WAS_HELD} <> {_IS_HELD}",
            f"{_ONE_LESS_WAS}; {_ONE_MORE_IS}",
        ),
        (
            "workbench_held_press_in",
            "AFTER INSERT ON workbench_held_presses",
            "UPDATE workbench_held_presses SET whole = " + _WHOLE + ", (verb, queue, under) ="  # noqa: S608
            " (SELECT d.verb, d.queue, d.under FROM workbench_decisions d"
            " WHERE d.press_id = NEW.press_id LIMIT 1)"
            " WHERE user_id = NEW.user_id AND press_id = NEW.press_id",
        ),
        (
            "workbench_held_press_changes",
            "AFTER UPDATE OF acts ON workbench_held_presses",
            "DELETE FROM workbench_held_presses"  # noqa: S608
            " WHERE user_id = NEW.user_id AND press_id = NEW.press_id AND acts <= 0;"
            " UPDATE workbench_held_presses SET whole = " + _WHOLE + ""
            " WHERE user_id = NEW.user_id AND press_id = NEW.press_id",
        ),
        (
            "workbench_held_press_grows",
            "AFTER UPDATE OF acts ON workbench_press_totals",
            "UPDATE workbench_held_presses SET whole = " + _WHOLE + ""  # noqa: S608
            " WHERE press_id = NEW.press_id",
        ),
        (
            "workbench_held_row_in",
            "AFTER INSERT ON viewer_assets WHEN NEW.concealed = 1 OR EXISTS ("
            "SELECT 1 FROM workbench_held_files h"
            " WHERE h.user_id = NEW.user_id AND h.file_id = NEW.asset_id)",
            _put(_OWE_ROW, R="NEW", FILE="asset_id"),
        ),
        (
            "workbench_held_row_out",
            "AFTER DELETE ON viewer_assets WHEN OLD.concealed = 1",
            _put(_OWE_ROW, R="OLD", FILE="asset_id"),
        ),
        (
            "workbench_held_row_turns",
            "AFTER UPDATE OF concealed ON viewer_assets WHEN OLD.concealed <> NEW.concealed",
            _put(_OWE_ROW, R="NEW", FILE="asset_id"),
        ),
        (
            "workbench_held_gone_in",
            "AFTER INSERT ON gone_from_hidden WHEN NEW.kind = 'asset' AND NEW.held = 1",
            _put(_OWE_ROW, R="NEW", FILE="thing_id"),
        ),
        (
            "workbench_held_gone_out",
            "AFTER DELETE ON gone_from_hidden WHEN OLD.kind = 'asset' AND OLD.held = 1",
            _put(_OWE_ROW, R="OLD", FILE="thing_id"),
        ),
        (
            "workbench_held_gone_turns",
            "AFTER UPDATE OF held ON gone_from_hidden"
            " WHEN NEW.kind = 'asset' AND OLD.held <> NEW.held",
            _put(_OWE_ROW, R="NEW", FILE="thing_id"),
        ),
        ("workbench_held_file_comes", "AFTER INSERT ON assets", _put(_OWE_GONE, R="NEW")),
        ("workbench_held_file_goes", "AFTER DELETE ON assets", _put(_OWE_GONE, R="OLD")),
    )
}

# --- files counted in and out ---

_PAGE = "SELECT user_id, file_id FROM workbench_held_owed ORDER BY user_id, file_id LIMIT ?"
# Of the owed files `:files` of `:user`: whether Hidden holds each, there or gone, and whether it is
# counted in.
_NOW = """
SELECT f.value AS file,
       EXISTS (SELECT 1 FROM viewer_assets v
                WHERE v.user_id = :user AND v.asset_id = f.value AND v.concealed = 1)
       OR (EXISTS (SELECT 1 FROM gone_from_hidden went
                    WHERE went.user_id = :user AND went.kind = 'asset'
                      AND went.thing_id = f.value AND went.held = 1)
           AND NOT EXISTS (SELECT 1 FROM assets a WHERE a.id = f.value)) AS holds,
       EXISTS (SELECT 1 FROM workbench_held_files h
                WHERE h.user_id = :user AND h.file_id = f.value) AS counted
  FROM json_each(:files) f
"""
_COUNT_IN = (
    "INSERT INTO workbench_held_files (user_id, file_id) SELECT :user, value FROM json_each(:files)"
)
_COUNT_OUT = (
    "DELETE FROM workbench_held_files"
    " WHERE user_id = :user AND file_id IN (SELECT value FROM json_each(:files))"
)
_PAID = (
    "DELETE FROM workbench_held_owed"
    " WHERE user_id = :user AND file_id IN (SELECT value FROM json_each(:files))"
)
# The acts on one file or a few that these files alone hold, by press: asked while none of them is
# counted in.
_FEW = _put(
    """INSERT INTO workbench_held_presses (user_id, press_id, acts)
SELECT :user, d.press_id, {{SIGN}}COUNT(*)
  FROM (SELECT s.decision_id AS id FROM json_each(:files) f
         CROSS JOIN workbench_decision_subjects s ON s.kind = 'asset' AND s.subject_id = f.value
        UNION
        SELECT o.id FROM json_each(:files) f
         CROSS JOIN workbench_decisions o INDEXED BY ix_workbench_object
            ON o.object_kind = 'asset' AND o.object_id = f.value) named
 CROSS JOIN workbench_decisions d ON d.id = named.id
 WHERE d.touched IS NULL AND d.press_id IS NOT NULL AND NOT {{BY_ANOTHER}}
 GROUP BY d.press_id{{ONE_MORE}}""",
    BY_ANOTHER=_put(_BY_ANOTHER, D="d", U=":user", BUT=""),
    ONE_MORE=_ONE_MORE,
)
_MANY = splice(
    """INSERT INTO workbench_held_many (user_id, act_id, press_id, files, named)
SELECT :user, d.id, d.press_id, g.files, {{NAMED}}
  FROM (SELECT s.decision_id AS id, COUNT(*) AS files FROM json_each(:files) f
         CROSS JOIN workbench_decision_subjects s ON s.kind = 'asset' AND s.subject_id = f.value
         CROSS JOIN workbench_decisions t ON t.id = s.decision_id AND t.touched IS NOT NULL
         GROUP BY s.decision_id) g
 CROSS JOIN workbench_decisions d ON d.id = g.id
 WHERE d.press_id IS NOT NULL
    ON CONFLICT DO UPDATE SET files = files + excluded.files""",
    NAMED=_put(_NAMED, ACT="d.id"),
)
_MANY_WITH = splice(
    """INSERT INTO workbench_held_many (user_id, act_id, press_id, files, named, by_object)
SELECT :user, d.id, d.press_id, 0, {{NAMED}}, 1 FROM json_each(:files) f
 CROSS JOIN workbench_decisions d INDEXED BY ix_workbench_object
    ON d.object_kind = 'asset' AND d.object_id = f.value
 WHERE d.touched IS NOT NULL AND d.press_id IS NOT NULL
    ON CONFLICT DO UPDATE SET by_object = 1""",
    NAMED=_put(_NAMED, ACT="d.id"),
)
_MANY_LESS = """UPDATE workbench_held_many SET files = files - g.gone
  FROM (SELECT s.decision_id AS id, COUNT(*) AS gone FROM json_each(:files) f
         CROSS JOIN workbench_decision_subjects s ON s.kind = 'asset' AND s.subject_id = f.value
         CROSS JOIN workbench_decisions t ON t.id = s.decision_id AND t.touched IS NOT NULL
         GROUP BY s.decision_id) g
 WHERE user_id = :user AND act_id = g.id"""
_MANY_WITHOUT = """UPDATE workbench_held_many SET by_object = 0
 WHERE user_id = :user AND by_object = 1 AND act_id IN (
       SELECT d.id FROM json_each(:files) f
        CROSS JOIN workbench_decisions d INDEXED BY ix_workbench_object
           ON d.object_kind = 'asset' AND d.object_id = f.value)"""
_MANY_NONE = """DELETE FROM workbench_held_many
 WHERE user_id = :user AND files <= 0 AND by_object = 0 AND act_id IN (
       SELECT s.decision_id FROM json_each(:files) f
        CROSS JOIN workbench_decision_subjects s ON s.kind = 'asset' AND s.subject_id = f.value
       UNION ALL
       SELECT d.id FROM json_each(:files) f
        CROSS JOIN workbench_decisions d INDEXED BY ix_workbench_object
           ON d.object_kind = 'asset' AND d.object_id = f.value)"""
COMES_IN: Final = (_FEW.replace("{{SIGN}}", ""), _COUNT_IN, _MANY, _MANY_WITH)
GOES_OUT: Final = (_COUNT_OUT, _FEW.replace("{{SIGN}}", "-"), _MANY_LESS, _MANY_WITHOUT, _MANY_NONE)


# Presses summed again whole from the files counted in.
_AGAIN_ACTS = (
    "FROM workbench_held_again p CROSS JOIN workbench_decisions d ON d.press_id = p.press_id"
)
_AGAIN_FILES = (
    " CROSS JOIN workbench_decision_subjects s ON s.decision_id = d.id AND s.kind = 'asset'"
    " CROSS JOIN workbench_held_files h ON h.file_id = s.subject_id"
)
_AGAIN_OBJECT = (
    " CROSS JOIN workbench_held_files h ON d.object_kind = 'asset' AND h.file_id = d.object_id"
)
SUMMED_AGAIN: Final = (
    "DELETE FROM workbench_held_many WHERE press_id IN (SELECT press_id FROM workbench_held_again)",
    "DELETE FROM workbench_held_presses"
    " WHERE press_id IN (SELECT press_id FROM workbench_held_again)",
    splice(
        """INSERT INTO workbench_held_presses (user_id, press_id, acts)
SELECT user_id, press_id, COUNT(*) FROM (
  SELECT h.user_id AS user_id, d.press_id AS press_id, d.id AS id {{ACTS}}{{FILES}}
   WHERE d.touched IS NULL
  UNION
  SELECT h.user_id, d.press_id, d.id {{ACTS}}{{OBJECT}} WHERE d.touched IS NULL)
 GROUP BY user_id, press_id""",
        ACTS=_AGAIN_ACTS,
        FILES=_AGAIN_FILES,
        OBJECT=_AGAIN_OBJECT,
    ),
    splice(
        """INSERT INTO workbench_held_many (user_id, act_id, press_id, files, named)
SELECT h.user_id, d.id, d.press_id, COUNT(*), {{NAMED}} {{ACTS}}{{FILES}}
 WHERE d.touched IS NOT NULL
 GROUP BY h.user_id, d.id""",
        NAMED=_put(_NAMED, ACT="d.id"),
        ACTS=_AGAIN_ACTS,
        FILES=_AGAIN_FILES,
    ),
    splice(
        """INSERT INTO workbench_held_many (user_id, act_id, press_id, files, named, by_object)
SELECT h.user_id, d.id, d.press_id, 0, {{NAMED}}, 1 {{ACTS}}{{OBJECT}}
 WHERE d.touched IS NOT NULL
    ON CONFLICT DO UPDATE SET by_object = 1""",
        NAMED=_put(_NAMED, ACT="d.id"),
        ACTS=_AGAIN_ACTS,
        OBJECT=_AGAIN_OBJECT,
    ),
    "DELETE FROM workbench_held_again",
)
ANY_AGAIN: Final = "SELECT 1 FROM workbench_held_again LIMIT 1"


async def settle_page(connection: Connection, limit: int) -> int:
    """The next `limit` owed files counted in or out, in this write: how many there were."""
    rows = await connection.execute_fetchall(_PAGE, (limit,))
    owed: dict[str, list[str]] = {}
    for row in rows:
        owed.setdefault(str(row["user_id"]), []).append(str(row["file_id"]))
    for user, files in owed.items():
        bound = {"user": user, "files": json.dumps(files)}
        now = list(await connection.execute_fetchall(_NOW, bound))
        come = [str(one["file"]) for one in now if one["holds"] and not one["counted"]]
        went = [str(one["file"]) for one in now if one["counted"] and not one["holds"]]
        for moved, statements in ((come, COMES_IN), (went, GOES_OUT)):
            if moved:
                for statement in statements:
                    await connection.execute(statement, {"user": user, "files": json.dumps(moved)})
        await connection.execute(_PAID, bound)
    return sum(len(files) for files in owed.values())


#: The most files a write that moved them counts itself: more are left to the pages behind it.
SETTLED_NOW = 50
_MORE_OWED = "SELECT 1 FROM workbench_held_owed LIMIT 1 OFFSET ?"
ANY_OWED: Final = "SELECT 1 FROM workbench_held_owed LIMIT 1"

#: Off in a test that drives the pages itself.
RUN_PAGES = True
_RUNNING: weakref.WeakKeyDictionary[Database, asyncio.Task[None]] = weakref.WeakKeyDictionary()


async def settle(connection: Connection) -> None:
    """Before a write commits: the few files it owed counted, or the pages for many started."""
    if not await tables_held.holds(connection, "workbench_held_owed"):
        return
    try:
        if await connection.execute_fetchall(ANY_AGAIN, ()):
            for statement in SUMMED_AGAIN:
                await connection.execute(statement)
        if not await connection.execute_fetchall(ANY_OWED, ()):
            return
    except OperationalError:  # the table dropped since, as an older record's step does
        tables_held.forget(connection)
        return
    if not await connection.execute_fetchall(_MORE_OWED, (SETTLED_NOW,)):
        await settle_page(connection, SETTLED_NOW)
        return
    database = visibility_refill.database_of(connection)
    if database is None or not RUN_PAGES:
        return
    running = _RUNNING.get(database)
    if running is None or running.done():
        after_commit(lambda: _start(database))


before_commit(settle)


def _start(database: Database) -> None:
    task = asyncio.get_running_loop().create_task(_behind(database), name="history.held_pages")
    _RUNNING[database] = task
    database.stop_on_close(task)


async def _behind(database: Database) -> None:
    # Started by whichever write left files owed: a request's context would make every page its.
    foreground.in_the_background()
    await fill_owed(database)


#: The most files one page counts, and the first page of a run: grown by what each held.
FILL_PAGE = 1_000
FIRST_FILL = 50


async def fill_owed(database: Database) -> None:
    """Every owed file counted."""
    await in_pages(database, ANY_OWED, settle_page)


async def in_pages(
    database: Database, any_owed: str, page: Callable[[Connection, int], Awaitable[object]]
) -> None:
    """What `any_owed` finds, a `page` of it per write sized by what the last held the writer for. A
    press also leaves pages to Hidden's own run (`visibility_refill`): they take turns, so a
    request waits behind one page and never two."""
    pacer = PagePacer(FIRST_FILL, most=FILL_PAGE)
    try:
        while await database.fetch_all(any_owed):
            async with visibility_refill.no_page_runs(database), database.write() as connection:
                began = time.monotonic()
                await page(connection, pacer.size)
            pacer.held((time.monotonic() - began) * 1000)
            await asyncio.sleep(pacer.pause)
    except Exception as failure:
        # Taken up again by the next write that owes many, or the next start; a read meanwhile asks
        # the vault as before.
        log.warning("history.kept_presses_stopped", error=repr(failure))


# --- every start ---

# What Hidden holds and what is counted in, wherever they differ.
_OWE_DIFFERENCES = splice(
    """{{OWE}}
SELECT v.user_id, v.asset_id FROM viewer_assets v
 WHERE v.concealed = 1 AND NOT EXISTS (SELECT 1 FROM workbench_held_files h
                                        WHERE h.user_id = v.user_id AND h.file_id = v.asset_id)
UNION ALL
SELECT went.user_id, went.thing_id FROM gone_from_hidden went
 WHERE went.kind = 'asset' AND went.held = 1
   AND NOT EXISTS (SELECT 1 FROM workbench_held_files h
                    WHERE h.user_id = went.user_id AND h.file_id = went.thing_id)
   AND NOT EXISTS (SELECT 1 FROM assets a WHERE a.id = went.thing_id)
UNION ALL
SELECT h.user_id, h.file_id FROM workbench_held_files h
 WHERE NOT EXISTS (SELECT 1 FROM viewer_assets v WHERE v.user_id = h.user_id
                      AND v.asset_id = h.file_id AND v.concealed = 1)
   AND NOT (EXISTS (SELECT 1 FROM gone_from_hidden went WHERE went.user_id = h.user_id
                       AND went.kind = 'asset' AND went.thing_id = h.file_id AND went.held = 1)
            AND NOT EXISTS (SELECT 1 FROM assets a WHERE a.id = h.file_id)){{ONCE}}""",
    OWE=_OWE_FILE,
    ONCE=_ONCE,
)
_EMPTIED = (
    "DELETE FROM workbench_held_many",
    "DELETE FROM workbench_held_presses",
    "DELETE FROM workbench_held_files",
    "DELETE FROM workbench_held_again",
)
_TRIGGERS_THERE = (
    "SELECT name, sql FROM sqlite_master WHERE type = 'trigger'"
    " AND name IN (SELECT value FROM json_each(?))"
)
_NO_TRIGGER = "DROP TRIGGER IF EXISTS {{NAME}}"
#: The same triggers dropped, for a test that takes the record back to an older shape.
HELD_DROPS: Final = tuple(splice(_NO_TRIGGER, NAME=name) for name in TRIGGERS)


async def keep_true(connection: Connection) -> None:
    """The step and every start: the tables and triggers there. Where a trigger was missing or
    older everything is counted again, owed whatever Hidden holds; with every trigger in place
    the counts were kept by them, and a start reads nothing that grows with Hidden."""
    for statement in TABLES:
        await connection.execute(statement)
    there = {
        str(row["name"]): str(row["sql"])
        for row in await connection.execute_fetchall(_TRIGGERS_THERE, (json.dumps(list(TRIGGERS)),))
    }
    behind = [name for name, ddl in TRIGGERS.items() if there.get(name) != ddl]
    for name in behind:
        # nosemgrep: sift-no-string-built-sql (this module's own triggers)
        await connection.execute(splice(_NO_TRIGGER, NAME=name))
    if not behind:
        return
    for statement in _EMPTIED:
        await connection.execute(statement)
    for name in behind:
        await connection.execute(TRIGGERS[name])
    await connection.execute(_OWE_DIFFERENCES)


async def any_owed(database: Database) -> bool:
    """Asked by the start: whether a file is still to be counted."""
    there = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'workbench_held_owed'"
    return bool(await database.fetch_all(there)) and bool(await database.fetch_all(ANY_OWED))


after_boot(fill_owed, any_owed)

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
), presses AS (
  SELECT a.user_id, a.press_id, COUNT(*) AS acts,
         COUNT(*) >= (SELECT COUNT(*) FROM workbench_decisions d WHERE d.press_id = a.press_id)
           AND EXISTS (SELECT 1 FROM workbench_press_totals w
                        WHERE w.press_id = a.press_id AND w.whole = 1) AS whole,
         (SELECT d.verb FROM workbench_decisions d WHERE d.press_id = a.press_id AND d.closes = 1) AS verb,
         (SELECT d.queue = 'ledger' FROM workbench_decisions d
           WHERE d.press_id = a.press_id AND d.closes = 1) AS queue,
         (SELECT d.under FROM workbench_decisions d WHERE d.press_id = a.press_id AND d.closes = 1) AS under
    FROM acts a GROUP BY a.user_id, a.press_id
), kept AS (
  SELECT user_id, press_id, acts, whole, verb, queue = 'ledger', under FROM workbench_held_presses
), kept_many AS (
  SELECT user_id, act_id, press_id, files, named FROM workbench_held_many WHERE files > 0
)
SELECT 'press' AS part, press_id AS thing FROM (SELECT * FROM presses EXCEPT SELECT * FROM kept)
UNION ALL SELECT 'press', press_id FROM (SELECT * FROM kept EXCEPT SELECT * FROM presses)
UNION ALL SELECT 'act', act_id FROM (SELECT * FROM many EXCEPT SELECT * FROM kept_many)
UNION ALL SELECT 'act', act_id FROM (SELECT * FROM kept_many EXCEPT SELECT * FROM many)
UNION ALL SELECT 'owed', file_id FROM workbench_held_owed
""",
    NAMED=_put(_NAMED, ACT="d.id"),
    BY_ANOTHER=_put(_BY_ANOTHER, D="d", U="u.id", BUT=""),
)


async def held_differences(database: Database) -> list[tuple[str, str]]:
    """Every row kept here that the record summed again does not give, by part and thing. A walk of
    the whole record, for tests and checks."""
    return [(str(row["part"]), str(row["thing"])) for row in await database.fetch_all(DIFFERENCES)]
