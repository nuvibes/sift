# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import time
import weakref
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Final

from sift.kernel import foreground
from sift.kernel.access import tables_held, visibility_refill
from sift.kernel.access.history_held_by import (
    ASK_ONCE,
    ASKED_TABLE,
    HELD_BY,
    HELD_BY_ANOTHER,
    HELD_NOW,
    MANY_HELD,
    NEWLY,
    put,
)
from sift.kernel.access.history_held_things import (
    NAMING,
    OWN_ROWS_OUT,
    SPENT,
    THINGS_IN,
    THINGS_OUT,
    THINGS_TABLE,
    act_in,
    act_out,
    own_rows_in,
    stands,
    thing_in,
    thing_out,
    things_of,
    untold,
)
from sift.kernel.db import Connection, Database, after_boot, after_commit, before_commit
from sift.kernel.db_base import OperationalError
from sift.kernel.db_writer import PagePacer
from sift.kernel.log import get_logger
from sift.kernel.sql_splice import splice

log = get_logger(__name__)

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
    ASKED_TABLE,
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
  untold   INTEGER NOT NULL DEFAULT 0,
  standing INTEGER NOT NULL DEFAULT 0,
  objects  INTEGER NOT NULL DEFAULT 0,
  files    INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (press_id, user_id)
) WITHOUT ROWID""",
    THINGS_TABLE,
    "CREATE INDEX IF NOT EXISTS ix_workbench_held_presses_user"
    " ON workbench_held_presses(user_id, whole, under, verb, queue)",
    "CREATE INDEX IF NOT EXISTS ix_workbench_press_objects_thing"
    " ON workbench_press_objects(object_kind, object_id) WHERE object_kind <> 'asset'",
    "CREATE INDEX IF NOT EXISTS ix_workbench_press_subjects_thing"
    " ON workbench_press_subjects(kind, subject_id) WHERE kind <> 'asset'",
)


COUNTED: Final = splice(
    """(CASE WHEN d.touched IS NULL THEN {{BY_ANOTHER}}
     ELSE EXISTS (SELECT 1 FROM workbench_held_many m
                   WHERE m.user_id = :viewer AND m.act_id = d.id AND {{HELD}}) END)""",
    BY_ANOTHER=put(HELD_BY_ANOTHER, D="d", U=":viewer", BUT=""),
    HELD=put(MANY_HELD, R="m"),
)

KEPT_ANSWERS: Final = """(NOT EXISTS (SELECT 1 FROM workbench_held_owed WHERE user_id = :viewer)
     AND NOT EXISTS (SELECT 1 FROM workbench_held_again)
     AND NOT EXISTS (SELECT 1 FROM workbench_press_totals WHERE whole = 0)
     AND NOT EXISTS (SELECT 1 FROM visibility_filing WHERE user_id = :viewer))"""

# quirk: SQLite overrides an OR IGNORE inside a trigger with that of the statement that fired it
_ONCE = " ON CONFLICT DO NOTHING"
_AGAIN = (
    "INSERT INTO workbench_held_again (press_id) SELECT q.press_id"  # noqa: S608
    " FROM workbench_decisions q WHERE q.id = {{ACT}} AND q.press_id IS NOT NULL" + _ONCE
)
_WAS_IN_AGAIN = (
    "INSERT INTO workbench_held_again (press_id)"
    " SELECT OLD.press_id WHERE OLD.press_id IS NOT NULL" + _ONCE
)
FILES_NAMED = (
    "(SELECT COUNT(*) FROM workbench_decision_subjects n"
    " WHERE n.decision_id = {{ACT}} AND n.kind = 'asset')"
)
_SUMS = "(user_id, press_id, acts, untold, standing)"
_ONE_MORE = (
    " ON CONFLICT DO UPDATE SET acts = acts + excluded.acts, untold = untold + excluded.untold,"
    " standing = standing + excluded.standing"
)
_ONE_LESS = splice(
    "UPDATE workbench_held_presses SET acts = acts - 1,"
    " untold = untold - {{UNTOLD}}, standing = standing - {{STANDS}}",
    UNTOLD=untold("OLD"),
    STANDS=stands("OLD"),
)


_HOLDERS = """(SELECT h.user_id FROM workbench_decision_subjects s
          CROSS JOIN workbench_held_files h ON h.file_id = s.subject_id
         WHERE s.decision_id = NEW.id AND s.kind = 'asset'
        UNION
        SELECT h.user_id FROM workbench_held_files h
         WHERE NEW.object_kind = 'asset' AND h.file_id = NEW.object_id)"""
_PRESS_OF = "(SELECT q.press_id FROM workbench_decisions q WHERE q.id = {{ACT}})"
_FEW_HOLDERS = f"(SELECT user_id FROM {_HOLDERS} WHERE NEW.touched IS NULL)"  # noqa: S608
_LABELLED = splice(
    """{{THINGS_LEAVE}};
{{ONE_LESS}}
 WHERE press_id = OLD.press_id AND NEW.touched IS NULL AND user_id IN {{HOLDERS}};
INSERT INTO workbench_held_presses {{SUMS}}
SELECT user_id, NEW.press_id, 1, {{UNTOLD}}, {{STANDS}} FROM {{HOLDERS}}
 WHERE NEW.touched IS NULL AND NEW.press_id IS NOT NULL{{ONE_MORE}};
{{THINGS_ARRIVE}};
UPDATE workbench_held_many SET press_id = NEW.press_id WHERE act_id = NEW.id;
INSERT INTO workbench_held_many (user_id, act_id, press_id, files, named, by_object)
SELECT h.user_id, NEW.id, NEW.press_id, 0, 0, 1 FROM workbench_held_files h
 WHERE OLD.press_id IS NULL AND NEW.touched IS NOT NULL AND NEW.object_kind = 'asset'
   AND h.file_id = NEW.object_id;
INSERT INTO workbench_held_again (press_id)
SELECT NEW.press_id WHERE NEW.press_id IS NOT NULL
   AND OLD.press_id IN (SELECT press_id FROM workbench_held_again){{ONCE}}""",
    THINGS_LEAVE=act_out(_FEW_HOLDERS, "NEW.id", "OLD.press_id"),
    THINGS_ARRIVE=act_in(_FEW_HOLDERS, "NEW.id", "NEW.press_id"),
    ONE_LESS=_ONE_LESS,
    SUMS=_SUMS,
    UNTOLD=untold("NEW"),
    STANDS=stands("NEW"),
    ONCE=_ONCE,
    HOLDERS=_HOLDERS,
    ONE_MORE=_ONE_MORE,
)
_FILE_NAMED = splice(
    """{{ASK_ONCE}};
{{THING}};
UPDATE workbench_held_many
   SET named = named + 1,
       files = files + EXISTS (SELECT 1 FROM workbench_held_files h
                                WHERE h.user_id = workbench_held_many.user_id
                                  AND h.file_id = NEW.subject_id)
 WHERE act_id = NEW.decision_id;
INSERT INTO workbench_held_many (user_id, act_id, press_id, files, named)
SELECT h.user_id, d.id, d.press_id, 1, {{NAMED}}
  FROM workbench_held_files h CROSS JOIN workbench_decisions d ON d.id = NEW.decision_id
 WHERE h.file_id = NEW.subject_id AND d.touched IS NOT NULL
   AND NOT EXISTS (SELECT 1 FROM workbench_held_many m
                    WHERE m.act_id = d.id AND m.user_id = h.user_id);
{{THINGS}};
INSERT INTO workbench_held_presses {{SUMS}}
SELECT u.user_id, d.press_id, 1, {{UNTOLD}}, {{STANDS}}
  FROM {{NEWLY}} u CROSS JOIN workbench_decisions d ON d.id = NEW.decision_id
 WHERE 1{{ONE_MORE}};
{{HELD_NOW}}""",
    ASK_ONCE=ASK_ONCE,
    THING=thing_in(
        put(HELD_BY, ACT="NEW.decision_id"),
        put(_PRESS_OF, ACT="NEW.decision_id"),
        1,
        "NEW.kind",
        "NEW.subject_id",
    ),
    NAMED=put(FILES_NAMED, ACT="d.id"),
    SUMS=_SUMS,
    UNTOLD=untold("d"),
    STANDS=stands("d"),
    NEWLY=NEWLY,
    HELD_NOW=HELD_NOW,
    ONE_MORE=_ONE_MORE,
    THINGS=act_in(NEWLY, "NEW.decision_id", put(_PRESS_OF, ACT="NEW.decision_id")),
)

_WAS_HELD, _IS_HELD = put(MANY_HELD, R="OLD"), put(MANY_HELD, R="NEW")
_OF_MANY = (
    """COALESCE((SELECT {{WHAT}} FROM workbench_decisions d WHERE d.id = {{ROW}}.act_id), 0)"""
)


def _many_moves(row: str, held: str) -> tuple[str, str]:
    users = f"(SELECT {row}.user_id AS user_id WHERE {held})"
    sums = [put(_OF_MANY, WHAT=what("d"), ROW=row) for what in (untold, stands)]
    return users, f"{sums[0]} AS a, {sums[1]} AS b"


_WAS_THEIRS, _WAS_SUMS = _many_moves("OLD", _WAS_HELD)
_IS_THEIRS, _IS_SUMS = _many_moves("NEW", _IS_HELD)
_ONE_LESS_WAS = splice(
    """{{THINGS}};
UPDATE workbench_held_presses SET acts = acts - 1,
       (untold, standing) = (SELECT untold - was.a, standing - was.b FROM (SELECT {{SUMS}}) was)
 WHERE user_id = OLD.user_id AND press_id = OLD.press_id AND {{WAS_HELD}}""",
    THINGS=act_out(_WAS_THEIRS, "OLD.act_id", "OLD.press_id"),
    SUMS=_WAS_SUMS,
    WAS_HELD=_WAS_HELD,
)
_ONE_MORE_IS = (
    f"INSERT INTO workbench_held_presses {_SUMS}"
    f" SELECT NEW.user_id, NEW.press_id, 1, {_IS_SUMS} WHERE {_IS_HELD}{_ONE_MORE}; "
    + act_in(_IS_THEIRS, "NEW.act_id", "NEW.press_id")
)
_WHOLE = """EXISTS (SELECT 1 FROM workbench_press_totals w
                 WHERE w.press_id = workbench_held_presses.press_id AND w.whole = 1
                   AND workbench_held_presses.acts >= w.acts)"""

_SAME_PRESS = "OLD.press_id IS NEW.press_id AND NEW.press_id IS NOT NULL"
_STANDS_ELSE = splice(
    """UPDATE workbench_held_presses
   SET untold = untold - {{WAS_UNTOLD}} + {{UNTOLD}}, standing = standing - {{STOOD}} + {{STANDS}}
 WHERE press_id = NEW.press_id AND user_id IN {{HELD_BY}}""",
    WAS_UNTOLD=untold("OLD"),
    UNTOLD=untold("NEW"),
    STOOD=stands("OLD"),
    STANDS=stands("NEW"),
    HELD_BY=put(HELD_BY, ACT="NEW.id"),
)
_NO_FILE = "OLD.{{KIND}} IS NOT 'asset' AND NEW.{{KIND}} IS NOT 'asset'"


def _file_moves(thing: str, column: str) -> Callable[[str, str], str]:

    def moved(row: str, sign: str) -> str:
        if sign == "-":
            return (
                f"UPDATE workbench_held_presses SET {column} = {column} - 1"  # noqa: S608
                f" WHERE press_id = {row}.press_id AND user_id IN (SELECT h.user_id"
                f" FROM workbench_held_files h WHERE h.file_id = {row}.{thing})"
            )
        return (
            f"INSERT INTO workbench_held_presses (user_id, press_id, acts, {column})"  # noqa: S608
            f" SELECT h.user_id, {row}.press_id, 0, 1 FROM workbench_held_files h"
            f" WHERE h.file_id = {row}.{thing}"
            f" ON CONFLICT DO UPDATE SET {column} = {column} + 1"
        )

    return moved


_done_with_file = _file_moves("object_id", "objects")
_about_file = _file_moves("subject_id", "files")


_OWE_FILE = "INSERT INTO workbench_held_owed (user_id, file_id)"
_OWE_ROW = _OWE_FILE + " SELECT id, {{R}}.{{FILE}} FROM users WHERE id = {{R}}.user_id" + _ONCE  # noqa: S608
_OWE_GONE = (
    _OWE_FILE + " SELECT went.user_id, {{R}}.id FROM users u CROSS JOIN gone_from_hidden went"  # noqa: S608
    " ON went.user_id = u.id AND went.kind = 'asset' WHERE went.thing_id = {{R}}.id" + _ONCE
)

_THING_NAMED = thing_in(
    put(HELD_BY, ACT="NEW.decision_id"),
    put(_PRESS_OF, ACT="NEW.decision_id"),
    1,
    "NEW.kind",
    "NEW.subject_id",
)
_THING_UNNAMED = thing_out(
    put(HELD_BY, ACT="OLD.decision_id"),
    put(_PRESS_OF, ACT="OLD.decision_id"),
    1,
    "OLD.kind",
    "OLD.subject_id",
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
        (
            "workbench_held_thing_named",
            "AFTER INSERT ON workbench_decision_subjects WHEN NEW.kind <> 'asset'",
            _THING_NAMED,
        ),
        (
            "workbench_held_thing_unnamed",
            "AFTER DELETE ON workbench_decision_subjects WHEN OLD.kind <> 'asset'",
            _THING_UNNAMED,
        ),
        (
            "workbench_held_thing_moves",
            "AFTER UPDATE OF kind, subject_id ON workbench_decision_subjects"
            " WHEN OLD.kind <> 'asset' AND NEW.kind <> 'asset'",
            f"{_THING_UNNAMED}; {_THING_NAMED}",
        ),
        (
            "workbench_held_act_stands",
            "AFTER UPDATE OF queue, actor_id, reversed_at ON workbench_decisions"
            f" WHEN {_SAME_PRESS} AND ({untold('OLD')} <> {untold('NEW')}"
            f" OR {stands('OLD')} <> {stands('NEW')})",
            _STANDS_ELSE,
        ),
        (
            "workbench_held_object_moves",
            "AFTER UPDATE OF object_kind, object_id ON workbench_decisions"
            f" WHEN {_SAME_PRESS} AND {put(_NO_FILE, KIND='object_kind')}"
            " AND (OLD.object_kind IS NOT NEW.object_kind OR OLD.object_id IS NOT NEW.object_id)",
            thing_out(
                put(HELD_BY, ACT="NEW.id"), "NEW.press_id", 0, "OLD.object_kind", "OLD.object_id"
            )
            + "; "
            + thing_in(
                put(HELD_BY, ACT="NEW.id"), "NEW.press_id", 0, "NEW.object_kind", "NEW.object_id"
            ),
        ),
        (
            "workbench_held_press_with",
            "AFTER INSERT ON workbench_press_objects WHEN NEW.object_kind = 'asset'",
            _done_with_file("NEW", "+"),
        ),
        (
            "workbench_held_press_without",
            "AFTER DELETE ON workbench_press_objects WHEN OLD.object_kind = 'asset'",
            _done_with_file("OLD", "-"),
        ),
        (
            "workbench_held_press_about",
            "AFTER INSERT ON workbench_press_subjects WHEN NEW.kind = 'asset'",
            _about_file("NEW", "+"),
        ),
        (
            "workbench_held_press_not_about",
            "AFTER DELETE ON workbench_press_subjects WHEN OLD.kind = 'asset'",
            _about_file("OLD", "-"),
        ),
        SPENT,
        (
            "workbench_held_file_changes",
            "AFTER UPDATE ON workbench_decision_subjects"
            " WHEN OLD.kind = 'asset' OR NEW.kind = 'asset'",
            put(_AGAIN, ACT="OLD.decision_id") + "; " + put(_AGAIN, ACT="NEW.decision_id"),
        ),
        (
            "workbench_held_file_unnamed",
            "AFTER DELETE ON workbench_decision_subjects WHEN OLD.kind = 'asset'",
            put(_AGAIN, ACT="OLD.decision_id"),
        ),
        (
            "workbench_held_act_changes",
            "AFTER UPDATE OF touched, object_kind, object_id ON workbench_decisions"
            " WHEN (OLD.touched IS NULL) <> (NEW.touched IS NULL)"
            " OR ((OLD.object_kind = 'asset' OR NEW.object_kind = 'asset')"
            " AND (OLD.object_kind IS NOT NEW.object_kind OR OLD.object_id IS NOT NEW.object_id))",
            _WAS_IN_AGAIN + "; " + put(_AGAIN, ACT="NEW.id"),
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
            "AFTER UPDATE OF acts, objects, files ON workbench_held_presses",
            "DELETE FROM workbench_held_presses"  # noqa: S608
            " WHERE user_id = NEW.user_id AND press_id = NEW.press_id"
            " AND acts <= 0 AND objects <= 0 AND files <= 0;"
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
            put(_OWE_ROW, R="NEW", FILE="asset_id"),
        ),
        (
            "workbench_held_row_out",
            "AFTER DELETE ON viewer_assets WHEN OLD.concealed = 1",
            put(_OWE_ROW, R="OLD", FILE="asset_id"),
        ),
        (
            "workbench_held_row_turns",
            "AFTER UPDATE OF concealed ON viewer_assets WHEN OLD.concealed <> NEW.concealed",
            put(_OWE_ROW, R="NEW", FILE="asset_id"),
        ),
        (
            "workbench_held_gone_in",
            "AFTER INSERT ON gone_from_hidden WHEN NEW.kind = 'asset' AND NEW.held = 1",
            put(_OWE_ROW, R="NEW", FILE="thing_id"),
        ),
        (
            "workbench_held_gone_out",
            "AFTER DELETE ON gone_from_hidden WHEN OLD.kind = 'asset' AND OLD.held = 1",
            put(_OWE_ROW, R="OLD", FILE="thing_id"),
        ),
        (
            "workbench_held_gone_turns",
            "AFTER UPDATE OF held ON gone_from_hidden"
            " WHEN NEW.kind = 'asset' AND OLD.held <> NEW.held",
            put(_OWE_ROW, R="NEW", FILE="thing_id"),
        ),
        ("workbench_held_file_comes", "AFTER INSERT ON assets", put(_OWE_GONE, R="NEW")),
        ("workbench_held_file_goes", "AFTER DELETE ON assets", put(_OWE_GONE, R="OLD")),
    )
}


_PAGE = "SELECT user_id, file_id FROM workbench_held_owed ORDER BY user_id, file_id LIMIT ?"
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
_NAMED_BY = put(
    NAMING,
    WHAT=splice(
        """, d.id AS id, d.object_kind AS object_kind, d.object_id AS object_id,
       {{UNTOLD}} AS untold, {{STANDS}} AS standing,
       d.touched IS NOT NULL OR {{BY_ANOTHER}} AS others""",
        UNTOLD=untold("d"),
        STANDS=stands("d"),
        BY_ANOTHER=put(HELD_BY_ANOTHER, D="d", U=":user", BUT=""),
    ),
    AND="",
)
_PRESSES = splice(
    """INSERT INTO workbench_held_presses
       (user_id, press_id, acts, untold, standing, objects, files)
SELECT :user, json_extract(value, '$[0]'), json_extract(value, '$[1]'),
       json_extract(value, '$[2]'), json_extract(value, '$[3]'),
       json_extract(value, '$[4]'), json_extract(value, '$[5]')
  FROM json_each(:presses) WHERE 1{{ONE_MORE}},
       objects = objects + excluded.objects, files = files + excluded.files""",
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
    NAMED=put(FILES_NAMED, ACT="d.id"),
)
_MANY_WITH = splice(
    """INSERT INTO workbench_held_many (user_id, act_id, press_id, files, named, by_object)
SELECT :user, d.id, d.press_id, 0, {{NAMED}}, 1 FROM json_each(:files) f
 CROSS JOIN workbench_decisions d INDEXED BY ix_workbench_object
    ON d.object_kind = 'asset' AND d.object_id = f.value
 WHERE d.touched IS NOT NULL AND d.press_id IS NOT NULL
    ON CONFLICT DO UPDATE SET by_object = 1""",
    NAMED=put(FILES_NAMED, ACT="d.id"),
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
_OWN_ROWS_IN = own_rows_in(COUNTED.replace(":viewer", ":user"))
COMES_IN: Final = ((_PRESSES, _COUNT_IN, THINGS_IN), (OWN_ROWS_OUT, _MANY, _MANY_WITH))
GOES_OUT: Final = (
    (THINGS_OUT,),
    (_MANY_LESS, _MANY_WITHOUT, _MANY_NONE, _OWN_ROWS_IN),
    (_PRESSES,),
)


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
_AGAIN_FEW = splice(
    """SELECT h.user_id AS user_id, d.press_id AS press_id, d.id AS id {{ACTS}}{{FILES}}
   WHERE d.touched IS NULL
  UNION
  SELECT h.user_id, d.press_id, d.id {{ACTS}}{{OBJECT}} WHERE d.touched IS NULL""",
    ACTS=_AGAIN_ACTS,
    FILES=_AGAIN_FILES,
    OBJECT=_AGAIN_OBJECT,
)
SUMMED_AGAIN: Final = (
    "DELETE FROM workbench_held_things"
    " WHERE press_id IN (SELECT press_id FROM workbench_held_again)",
    "DELETE FROM workbench_held_many WHERE press_id IN (SELECT press_id FROM workbench_held_again)",
    "DELETE FROM workbench_held_presses"
    " WHERE press_id IN (SELECT press_id FROM workbench_held_again)",
    splice(
        """INSERT INTO workbench_held_presses
       (user_id, press_id, acts, untold, standing, objects, files)
SELECT user_id, press_id, SUM(acts), SUM(untold), SUM(standing), SUM(objects), SUM(files) FROM (
  SELECT f.user_id AS user_id, f.press_id AS press_id, 1 AS acts, {{UNTOLD}} AS untold,
         {{STANDS}} AS standing, 0 AS objects, 0 AS files
    FROM ({{FEW}}) f CROSS JOIN workbench_decisions d ON d.id = f.id
  UNION ALL
  SELECT h.user_id, p.press_id, 0, 0, 0, 1, 0
    FROM workbench_held_again p
   CROSS JOIN workbench_press_objects o ON o.press_id = p.press_id AND o.object_kind = 'asset'
   CROSS JOIN workbench_held_files h ON h.file_id = o.object_id
  UNION ALL
  SELECT h.user_id, p.press_id, 0, 0, 0, 0, 1
    FROM workbench_held_again p
   CROSS JOIN workbench_press_subjects s ON s.press_id = p.press_id AND s.kind = 'asset'
   CROSS JOIN workbench_held_files h ON h.file_id = s.subject_id)
 GROUP BY user_id, press_id""",
        UNTOLD=untold("d"),
        STANDS=stands("d"),
        FEW=_AGAIN_FEW,
    ),
    things_of(_AGAIN_FEW),
    splice(
        """INSERT INTO workbench_held_many (user_id, act_id, press_id, files, named)
SELECT h.user_id, d.id, d.press_id, COUNT(*), {{NAMED}} {{ACTS}}{{FILES}}
 WHERE d.touched IS NOT NULL
 GROUP BY h.user_id, d.id""",
        NAMED=put(FILES_NAMED, ACT="d.id"),
        ACTS=_AGAIN_ACTS,
        FILES=_AGAIN_FILES,
    ),
    splice(
        """INSERT INTO workbench_held_many (user_id, act_id, press_id, files, named, by_object)
SELECT h.user_id, d.id, d.press_id, 0, {{NAMED}}, 1 {{ACTS}}{{OBJECT}}
 WHERE d.touched IS NOT NULL
    ON CONFLICT DO UPDATE SET by_object = 1""",
        NAMED=put(FILES_NAMED, ACT="d.id"),
        ACTS=_AGAIN_ACTS,
        OBJECT=_AGAIN_OBJECT,
    ),
    "DELETE FROM workbench_held_again",
    "DELETE FROM workbench_held_asked",
)
ANY_AGAIN: Final = (
    "SELECT 1 FROM workbench_held_again UNION ALL SELECT 1 FROM workbench_held_asked LIMIT 1"
)


@dataclass(slots=True)
class _Moved:
    acts: dict[str, str] = field(default_factory=dict)
    objects: Counter[tuple[str, str, str]] = field(default_factory=Counter)
    sums: dict[str, list[int]] = field(default_factory=dict)
    others: bool = False

    def bound(self, user: str, files: list[str], sign: int) -> dict[str, str]:
        presses = [[press, *(sign * one for one in sums)] for press, sums in self.sums.items()]
        return {
            "user": user,
            "files": json.dumps(files),
            "acts": json.dumps(self.acts),
            "objects": json.dumps([[*thing, acts] for thing, acts in self.objects.items()]),
            "presses": json.dumps(presses),
        }


async def _moved_by(connection: Connection, user: str, files: list[str]) -> _Moved:
    moved = _Moved()
    named: set[tuple[str, int, str]] = set()
    bound = {"user": user, "files": json.dumps(files)}
    for row in await connection.execute_fetchall(_NAMED_BY, bound):
        press, about = str(row["press_id"]), int(row["about"])
        sums = moved.sums.setdefault(press, [0, 0, 0, 0, 0])
        if (press, about, str(row["file"])) not in named:
            named.add((press, about, str(row["file"])))
            sums[3 + about] += 1
        if row["others"]:
            moved.others = True
        elif str(row["id"]) not in moved.acts:
            moved.acts[str(row["id"])] = press
            for at, one in enumerate((1, int(row["untold"]), int(row["standing"]))):
                sums[at] += one
            if row["object_kind"] is not None and row["object_id"] is not None:
                moved.objects[press, str(row["object_kind"]), str(row["object_id"])] += 1
    return moved


async def _comes_in(connection: Connection, user: str, files: list[str]) -> None:
    moved = await _moved_by(connection, user, files)
    bound = moved.bound(user, files, 1)
    always, others = COMES_IN
    for statement in (*always, *(others if moved.others else ())):
        await connection.execute(statement, bound)


async def _goes_out(connection: Connection, user: str, files: list[str]) -> None:
    await connection.execute(_COUNT_OUT, {"user": user, "files": json.dumps(files)})
    moved = await _moved_by(connection, user, files)
    bound = moved.bound(user, files, -1)
    first, others, last = GOES_OUT
    for statement in (*first, *(others if moved.others else ()), *last):
        await connection.execute(statement, bound)


async def settle_page(connection: Connection, limit: int) -> int:
    rows = await connection.execute_fetchall(_PAGE, (limit,))
    owed: dict[str, list[str]] = {}
    for row in rows:
        owed.setdefault(str(row["user_id"]), []).append(str(row["file_id"]))
    for user, files in owed.items():
        bound = {"user": user, "files": json.dumps(files)}
        now = list(await connection.execute_fetchall(_NOW, bound))
        come = [str(one["file"]) for one in now if one["holds"] and not one["counted"]]
        went = [str(one["file"]) for one in now if one["counted"] and not one["holds"]]
        if come:
            await _comes_in(connection, user, come)
        if went:
            await _goes_out(connection, user, went)
        await connection.execute(_PAID, bound)
    return sum(len(files) for files in owed.values())


SETTLED_NOW = 50
_MORE_OWED = "SELECT 1 FROM workbench_held_owed LIMIT 1 OFFSET ?"
ANY_OWED: Final = "SELECT 1 FROM workbench_held_owed LIMIT 1"

RUN_PAGES = True
_RUNNING: weakref.WeakKeyDictionary[Database, asyncio.Task[None]] = weakref.WeakKeyDictionary()


async def settle(connection: Connection) -> None:
    if not await tables_held.holds(connection, "workbench_held_owed"):
        return
    try:
        if await connection.execute_fetchall(ANY_AGAIN, ()):
            for statement in SUMMED_AGAIN:
                await connection.execute(statement)
        if not await connection.execute_fetchall(ANY_OWED, ()):
            return
    except OperationalError:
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


ANY_WAITING: Final = "SELECT 1 WHERE EXISTS (" + ANY_AGAIN + ") OR EXISTS (" + ANY_OWED + ")"

before_commit(settle, waits=ANY_WAITING)


def _start(database: Database) -> None:
    task = asyncio.get_running_loop().create_task(_behind(database), name="history.held_pages")
    _RUNNING[database] = task
    database.stop_on_close(task)


async def _behind(database: Database) -> None:
    foreground.in_the_background()
    await fill_owed(database)


FILL_PAGE = 1_000
FIRST_FILL = 50


async def fill_owed(database: Database) -> None:
    await in_pages(database, ANY_OWED, settle_page)


async def in_pages(
    database: Database, any_owed: str, page: Callable[[Connection, int], Awaitable[object]]
) -> None:
    pacer = PagePacer(FIRST_FILL, most=FILL_PAGE)
    try:
        while await database.fetch_all(any_owed):
            async with visibility_refill.no_page_runs(database):
                with visibility_refill.as_the_press(database):
                    async with database.write() as connection:
                        began = time.monotonic()
                        await page(connection, pacer.size)
            pacer.held((time.monotonic() - began) * 1000)
            await asyncio.sleep(pacer.pause)
    except Exception as failure:
        log.warning("history.kept_presses_stopped", error=repr(failure))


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
    "DELETE FROM workbench_held_things",
    "DELETE FROM workbench_held_many",
    "DELETE FROM workbench_held_presses",
    "DELETE FROM workbench_held_files",
    "DELETE FROM workbench_held_again",
    "DELETE FROM workbench_held_asked",
)
_TRIGGERS_THERE = (
    "SELECT name, sql FROM sqlite_master WHERE type = 'trigger'"
    " AND name IN (SELECT value FROM json_each(?))"
)
_NO_TRIGGER = "DROP TRIGGER IF EXISTS {{NAME}}"
HELD_DROPS: Final = tuple(splice(_NO_TRIGGER, NAME=name) for name in TRIGGERS)


async def drop_older(connection: Connection) -> None:
    await connection.execute("DROP TABLE IF EXISTS workbench_held_presses")


async def keep_true(connection: Connection) -> None:
    for statement in TABLES:
        await connection.execute(statement)
    there = {
        str(row["name"]): str(row["sql"])
        for row in await connection.execute_fetchall(_TRIGGERS_THERE, (json.dumps(list(TRIGGERS)),))
    }
    if all(there.get(name) == ddl for name, ddl in TRIGGERS.items()):
        return
    for name in TRIGGERS:
        # nosemgrep: sift-no-string-built-sql
        await connection.execute(splice(_NO_TRIGGER, NAME=name))
    for statement in _EMPTIED:
        await connection.execute(statement)
    for ddl in TRIGGERS.values():
        await connection.execute(ddl)
    await connection.execute(_OWE_DIFFERENCES)


async def any_owed(database: Database) -> bool:
    there = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'workbench_held_owed'"
    return bool(await database.fetch_all(there)) and bool(await database.fetch_all(ANY_OWED))


after_boot(fill_owed, any_owed)
