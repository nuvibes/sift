# SPDX-License-Identifier: AGPL-3.0-or-later
"""What each press holds, kept as the record changes: per thing it was done with, its acts, those
that recorded no task and those still standing; per thing it was about, its acts and the newest.

Raw, with no vault and no narrowing, so it is a folded line's things exactly when the vault is open.
An act takes its share with it wherever its label moves (an arrival labelled, the smaller press of a
join relabelled), so a join adds two presses' rows. What it leaves behind may have lost its newest
act, so that is owed, and summed again once as the write ends (`sum_what_is_owed`).
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Final

from sift.kernel.access import tables_held
from sift.kernel.db import Connection, Database, after_boot, before_commit
from sift.kernel.db_base import OperationalError
from sift.kernel.db_writer import PagePacer
from sift.kernel.log import get_logger
from sift.kernel.sql_splice import splice
from sift.kernel.vocabulary import LEDGER_QUEUE

log = get_logger(__name__)

# `object_kind` and `object_id` may be NULL (a setting's act), so the objects' key is matched with
# IS and has no unique index: NULLs are distinct to one.
TOTALS_TABLES: Final = (
    """CREATE TABLE IF NOT EXISTS workbench_totals_owed (
  press_id TEXT NOT NULL,
  part     INTEGER NOT NULL,
  kind     TEXT,
  thing    TEXT
)""",
    """CREATE TABLE IF NOT EXISTS workbench_press_objects (
  press_id    TEXT NOT NULL,
  object_kind TEXT,
  object_id   TEXT,
  name        TEXT,
  acts        INTEGER NOT NULL,
  untold      INTEGER NOT NULL,
  standing    INTEGER NOT NULL
)""",
    "CREATE INDEX IF NOT EXISTS ix_workbench_press_objects"
    " ON workbench_press_objects(press_id, object_kind, object_id)",
    """CREATE TABLE IF NOT EXISTS workbench_press_subjects (
  press_id   TEXT NOT NULL,
  kind       TEXT NOT NULL,
  subject_id TEXT NOT NULL,
  name       TEXT,
  acts       INTEGER NOT NULL,
  at         INTEGER NOT NULL,
  latest     TEXT NOT NULL,
  PRIMARY KEY (press_id, kind, subject_id)
) WITHOUT ROWID""",
    # A press's own totals, summed from the two tables above, so a folded line reads one row and
    # a page of each kind of thing, never every thing it names. `kinds` is a JSON object of how
    # many things of each kind the press was about. `whole` 0: not summed yet (`fill_owed`).
    """CREATE TABLE IF NOT EXISTS workbench_press_totals (
  press_id TEXT PRIMARY KEY,
  acts     INTEGER NOT NULL DEFAULT 0,
  untold   INTEGER NOT NULL DEFAULT 0,
  standing INTEGER NOT NULL DEFAULT 0,
  objects  INTEGER NOT NULL DEFAULT 0,
  kinds    TEXT NOT NULL DEFAULT '{}',
  whole    INTEGER NOT NULL
) WITHOUT ROWID""",
    "CREATE INDEX IF NOT EXISTS ix_workbench_press_totals_owed"
    " ON workbench_press_totals(press_id) WHERE whole = 0",
    "CREATE INDEX IF NOT EXISTS ix_workbench_press_objects_most"
    " ON workbench_press_objects(press_id, acts DESC, object_kind, object_id)",
    "CREATE INDEX IF NOT EXISTS ix_workbench_press_subjects_newest"
    " ON workbench_press_subjects(press_id, kind, at, latest, subject_id)",
)

#: Whether the act `{{R}}` still stands: a press's own act not undone.
_STANDS = "({{R}}.queue <> {{LEDGER}} AND {{R}}.reversed_at IS NULL)"
_LEDGER = f"'{LEDGER_QUEUE}'"


def _put(template: str, **parts: str) -> str:
    """`template` with the parts named, leaving any other marker for the statement that uses it."""
    for name, part in parts.items():
        template = template.replace("{{" + name + "}}", part)
    return template


def _of(row: str) -> str:
    return _put(_STANDS, R=row, LEDGER=_LEDGER)


# The larger of two names where either may be NULL, as MAX over rows reads them.
_LARGER_NAME = "COALESCE(MAX({{A}}, {{B}}), {{A}}, {{B}})"

# A press's things summed from its acts, under `{{WHERE}}`.
_SUM_OBJECTS = _put(
    """INSERT INTO workbench_press_objects
       (press_id, object_kind, object_id, name, acts, untold, standing)
SELECT press_id, object_kind, object_id, MAX(object_name), COUNT(*),
       SUM(actor_id IS NULL), SUM({{STANDS}})
  FROM workbench_decisions WHERE {{WHERE}}
 GROUP BY press_id, object_kind, object_id""",
    STANDS=_of("workbench_decisions"),
)
_SUM_SUBJECTS = """INSERT INTO workbench_press_subjects
       (press_id, kind, subject_id, name, acts, at, latest)
SELECT d.press_id, s.kind, s.subject_id, MAX(s.name), COUNT(*), MAX(d.decided_at), MAX(d.id)
  FROM workbench_decisions d CROSS JOIN workbench_decision_subjects s ON s.decision_id = d.id
 WHERE {{WHERE}}
 GROUP BY d.press_id, s.kind, s.subject_id"""

#: The press `{{L}}` summed again from its acts: the one a deleted act was in.
RESUM = _put(
    """DELETE FROM workbench_press_objects WHERE press_id = {{L}};
{{OBJECTS}};
DELETE FROM workbench_press_subjects WHERE press_id = {{L}};
{{SUBJECTS}}""",
    OBJECTS=_put(_SUM_OBJECTS, WHERE="press_id = {{L}}"),
    SUBJECTS=_put(_SUM_SUBJECTS, WHERE="d.press_id = {{L}}"),
)

#: Every press's own totals owed, read off its closing: summed by `fill_owed`, a page per write.
OWE_EVERY_PRESS: Final = (
    "INSERT OR IGNORE INTO workbench_press_totals (press_id, whole)"
    " SELECT press_id, 0 FROM workbench_decisions WHERE closes = 1 AND press_id IS NOT NULL"
)

#: Every press summed from the record, for a record whose totals are missing or were not kept.
TOTAL_ALL: Final = (
    "DELETE FROM workbench_press_totals",
    "DELETE FROM workbench_totals_owed",
    "DELETE FROM workbench_press_objects",
    splice(_SUM_OBJECTS, WHERE="press_id IS NOT NULL"),
    "DELETE FROM workbench_press_subjects",
    splice(_SUM_SUBJECTS, WHERE="d.press_id IS NOT NULL"),
    OWE_EVERY_PRESS,
)

# A thing of a press whose newest act or largest name may have left it: kept here as the write runs
# and summed again once, when it ends (`sum_what_is_owed`), so a merge costs each thing once.
_OWE = (
    "INSERT INTO workbench_totals_owed (press_id, part, kind, thing)"
    " SELECT {{L}}, {{PART}}, {{K}}, {{I}} WHERE {{L}} IS NOT NULL"
)

# Parts 2 and 3: a thing whose counts the triggers moved exactly, and only its newest act (2, what a
# press was about) or its name (3, what it was done with) may have left. A few seeks tell that they
# stand, so a page of a merge never walks the press; the rest become parts 1 and 0, summed again.
_NAME_STANDS = """EXISTS (SELECT 1 FROM workbench_decisions d
        WHERE d.object_kind = p.object_kind AND d.object_id = p.object_id
          AND d.decided_at BETWEEN
              (SELECT MIN(b.decided_at) FROM workbench_decisions b WHERE b.press_id = p.press_id)
              AND (SELECT MAX(b.decided_at) FROM workbench_decisions b WHERE b.press_id = p.press_id)
          AND d.press_id = p.press_id AND d.object_name = p.name)"""
# The newest id and the newest time may be two acts'.
_ABOUT_IT = """EXISTS (SELECT 1 FROM workbench_decisions d CROSS JOIN workbench_decision_subjects s
        WHERE {{WHICH}}
          AND s.decision_id = d.id AND s.kind = p.kind AND s.subject_id = p.subject_id)"""
_NEWEST_STANDS = (
    "("
    + _put(_ABOUT_IT, WHICH="+d.press_id = p.press_id AND d.id = p.latest AND s.name IS p.name")
    + " AND "
    + _put(_ABOUT_IT, WHICH="d.press_id = p.press_id AND d.decided_at = p.at")
    + ")"
)
SETTLE_DOUBTS: Final = (
    splice(
        """DELETE FROM workbench_totals_owed WHERE part = 2 AND NOT EXISTS (
SELECT 1 FROM workbench_press_subjects p
 WHERE p.press_id = workbench_totals_owed.press_id AND p.kind = workbench_totals_owed.kind
   AND p.subject_id = workbench_totals_owed.thing AND NOT {{STANDS}})""",
        STANDS=_NEWEST_STANDS,
    ),
    splice(
        """DELETE FROM workbench_totals_owed WHERE part = 3 AND NOT EXISTS (
SELECT 1 FROM workbench_press_objects p
 WHERE p.press_id = workbench_totals_owed.press_id AND p.object_kind IS workbench_totals_owed.kind
   AND p.object_id IS workbench_totals_owed.thing AND p.name IS NOT NULL AND NOT {{STANDS}})""",
        STANDS=_NAME_STANDS,
    ),
    "UPDATE workbench_totals_owed SET part = 3 - part WHERE part > 1",
)
#: A page moves many acts of one thing: its doubt is settled once.
ONE_DOUBT_EACH: Final = (
    "DELETE FROM workbench_totals_owed WHERE part > 1 AND rowid NOT IN (SELECT MIN(rowid)"
    " FROM workbench_totals_owed WHERE part > 1 GROUP BY press_id, part, kind, thing)"
)
_ANY_DOUBT = "SELECT 1 FROM workbench_totals_owed WHERE part > 1 LIMIT 1"

# The presses owed anything: each is walked once, by a seek on its label, however many of its things
# are owed and however many other presses those are in.
_OWED = "SELECT DISTINCT press_id FROM workbench_totals_owed WHERE part = {{PART}}"
# The rows summed again are found from the owed rows, never by a walk of the totals. `quote`: a
# setting's act has no object, and NULL is in no list. The `+`: an act's few subjects are read and
# looked up, never each owed thing sought under each act.
SUM_OWED: Final = (
    "DELETE FROM workbench_press_objects WHERE rowid IN (SELECT p.rowid"
    " FROM workbench_totals_owed o JOIN workbench_press_objects p ON p.press_id = o.press_id"
    " AND p.object_kind IS o.kind AND p.object_id IS o.thing WHERE o.part = 0)",
    splice(
        """INSERT INTO workbench_press_objects
       (press_id, object_kind, object_id, name, acts, untold, standing)
SELECT d.press_id, d.object_kind, d.object_id, MAX(d.object_name), COUNT(*),
       SUM(d.actor_id IS NULL), SUM({{STANDS}})
  FROM ({{OWED}}) o CROSS JOIN workbench_decisions d ON d.press_id = o.press_id
 WHERE (d.press_id, quote(d.object_kind), quote(d.object_id)) IN
       (SELECT press_id, quote(kind), quote(thing) FROM workbench_totals_owed WHERE part = 0)
 GROUP BY d.press_id, d.object_kind, d.object_id""",
        STANDS=_of("d"),
        OWED=splice(_OWED, PART="0"),
    ),
    "DELETE FROM workbench_press_subjects WHERE (press_id, kind, subject_id) IN"
    " (SELECT press_id, kind, thing FROM workbench_totals_owed WHERE part = 1)",
    splice(
        """INSERT INTO workbench_press_subjects
       (press_id, kind, subject_id, name, acts, at, latest)
SELECT d.press_id, s.kind, s.subject_id, MAX(s.name), COUNT(*), MAX(d.decided_at), MAX(d.id)
  FROM ({{OWED}}) o
 CROSS JOIN workbench_decisions d ON d.press_id = o.press_id
 CROSS JOIN workbench_decision_subjects s ON s.decision_id = d.id
 WHERE (d.press_id, +s.kind, +s.subject_id) IN
       (SELECT press_id, kind, thing FROM workbench_totals_owed WHERE part = 1)
 GROUP BY d.press_id, s.kind, s.subject_id""",
        OWED=splice(_OWED, PART="1"),
    ),
    "DELETE FROM workbench_totals_owed",
)
ANY_OWED: Final = "SELECT 1 FROM workbench_totals_owed LIMIT 1"


async def sum_what_is_owed(connection: Connection) -> None:
    """Before a write commits: every thing it left owed summed again once. One read when none."""
    if not await tables_held.holds(connection, "workbench_totals_owed"):
        return
    try:
        owed = await connection.execute_fetchall(ANY_OWED, ())
    except OperationalError:  # the table dropped since, as an older record's step does
        tables_held.forget(connection)
        return
    if owed and await connection.execute_fetchall(_ANY_DOUBT, ()):
        for statement in ONE_DOUBT_EACH, *SETTLE_DOUBTS:
            await connection.execute(statement)
        owed = await connection.execute_fetchall(ANY_OWED, ())
    if owed:
        for statement in SUM_OWED:
            await connection.execute(statement)


before_commit(sum_what_is_owed)


# An act that changes in place, its press and its place kept: what a move does not cover.
_STAYS = (
    "NEW.press_id IS NOT NULL AND OLD.press_id IS NEW.press_id AND OLD.fold_key IS NEW.fold_key"
    " AND OLD.decided_at IS NEW.decided_at AND OLD.id IS NEW.id"
)
_SAME_THING = (
    "OLD.object_kind IS NEW.object_kind AND OLD.object_id IS NEW.object_id"
    " AND OLD.object_name IS NEW.object_name"
)
_LABEL_OF = "(SELECT q.press_id FROM workbench_decisions q WHERE q.id = {{ACT}})"

# The act's share leaving its old press: a row emptied goes.
_LEAVES = splice(
    """UPDATE workbench_press_objects
   SET acts = acts - 1, untold = untold - (OLD.actor_id IS NULL), standing = standing - {{STANDS}}
 WHERE press_id = OLD.press_id AND object_kind IS OLD.object_kind AND object_id IS OLD.object_id;
DELETE FROM workbench_press_objects
 WHERE press_id = OLD.press_id AND object_kind IS OLD.object_kind AND object_id IS OLD.object_id
   AND acts <= 0;
UPDATE workbench_press_subjects SET acts = acts - 1
 WHERE press_id = OLD.press_id AND (kind, subject_id) IN {{ITS}};
DELETE FROM workbench_press_subjects
 WHERE press_id = OLD.press_id AND (kind, subject_id) IN {{ITS}} AND acts <= 0""",
    STANDS=_of("OLD"),
    ITS="(SELECT s.kind, s.subject_id FROM workbench_decision_subjects s WHERE s.decision_id = NEW.id)",
)

# ...and arriving in its new one.
_ARRIVES = splice(
    """UPDATE workbench_press_objects
   SET acts = acts + 1, untold = untold + (NEW.actor_id IS NULL), standing = standing + {{STANDS}},
       name = {{NAME}}
 WHERE press_id = NEW.press_id AND object_kind IS NEW.object_kind AND object_id IS NEW.object_id;
INSERT INTO workbench_press_objects
       (press_id, object_kind, object_id, name, acts, untold, standing)
SELECT NEW.press_id, NEW.object_kind, NEW.object_id, NEW.object_name, 1, NEW.actor_id IS NULL,
       {{STANDS}}
 WHERE NEW.press_id IS NOT NULL AND NOT EXISTS (
       SELECT 1 FROM workbench_press_objects WHERE press_id = NEW.press_id
          AND object_kind IS NEW.object_kind AND object_id IS NEW.object_id);
INSERT INTO workbench_press_subjects (press_id, kind, subject_id, name, acts, at, latest)
SELECT NEW.press_id, s.kind, s.subject_id, s.name, 1, NEW.decided_at, NEW.id
  FROM workbench_decision_subjects s WHERE s.decision_id = NEW.id AND NEW.press_id IS NOT NULL
    ON CONFLICT DO UPDATE SET acts = acts + 1, name = {{SUBJECT_NAME}},
       at = MAX(at, excluded.at), latest = MAX(latest, excluded.latest)""",
    STANDS=_of("NEW"),
    NAME=_put(_LARGER_NAME, A="name", B="NEW.object_name"),
    SUBJECT_NAME=_put(_LARGER_NAME, A="name", B="excluded.name"),
)

# What is left in the old press of the things the act was with, which it may have been the newest of.
_LEFT_BEHIND = """INSERT INTO workbench_totals_owed (press_id, part, kind, thing)
SELECT press_id, 0, object_kind, object_id FROM workbench_press_objects
 WHERE press_id = OLD.press_id AND object_kind IS OLD.object_kind AND object_id IS OLD.object_id;
INSERT INTO workbench_totals_owed (press_id, part, kind, thing)
SELECT o.press_id, 1, o.kind, o.subject_id
  FROM workbench_decision_subjects s CROSS JOIN workbench_press_subjects o
    ON o.press_id = OLD.press_id AND o.kind = s.kind AND o.subject_id = s.subject_id
 WHERE s.decision_id = NEW.id"""

#: What an act whose key, time or id changed owes the press it was in: its thing then and now, since
#: its label moves with the new one, and what it is about where a new time may be the newest.
OWE_WHERE_IT_WAS: Final = "; ".join(
    (
        splice(_OWE, L="OLD.press_id", PART="0", K="OLD.object_kind", I="OLD.object_id"),
        splice(_OWE, L="OLD.press_id", PART="0", K="NEW.object_kind", I="NEW.object_id"),
        """INSERT INTO workbench_totals_owed (press_id, part, kind, thing)
SELECT OLD.press_id, 1, s.kind, s.subject_id FROM workbench_decision_subjects s
 WHERE s.decision_id = NEW.id AND OLD.press_id IS NOT NULL
   AND (OLD.decided_at IS NOT NEW.decided_at OR OLD.id IS NOT NEW.id)""",
    )
)

# An act's first label: its object only, since its subjects are written after it.
_ARRIVES_ALONE = _ARRIVES.split(";\nINSERT INTO workbench_press_subjects")[0]
_OBJECT_LEAVES = _LEAVES.split(";\nUPDATE workbench_press_subjects")[0]

# One thing an act was about leaving its press's rows, and one arriving.
_SUBJECT_LEAVES = _put(
    """UPDATE workbench_press_subjects SET acts = acts - 1
 WHERE press_id = {{L}} AND kind = OLD.kind AND subject_id = OLD.subject_id;
DELETE FROM workbench_press_subjects
 WHERE press_id = {{L}} AND kind = OLD.kind AND subject_id = OLD.subject_id AND acts <= 0;
{{DOUBT}}""",
    DOUBT=_put(_OWE, PART="2", K="OLD.kind", I="OLD.subject_id"),
).replace("{{L}}", _put(_LABEL_OF, ACT="OLD.decision_id"))
_SUBJECT_ARRIVES = splice(
    """INSERT INTO workbench_press_subjects (press_id, kind, subject_id, name, acts, at, latest)
SELECT d.press_id, NEW.kind, NEW.subject_id, NEW.name, 1, d.decided_at, d.id
  FROM workbench_decisions d WHERE d.id = NEW.decision_id AND d.press_id IS NOT NULL
    ON CONFLICT DO UPDATE SET acts = acts + 1, name = {{NAME}},
       at = MAX(at, excluded.at), latest = MAX(latest, excluded.latest)""",
    NAME=_put(_LARGER_NAME, A="name", B="excluded.name"),
)

# A press's own totals row is made whole by the first act of a label no other act carries (a new
# press: an arrival, a parting's later part) and let go once no act carries it (merged away, gone).
# Every other label keeps its row, so a press still owed stays owed and is never made up in part.
_BORN = (
    "INSERT INTO workbench_press_totals (press_id, whole) SELECT NEW.press_id, 1"
    " WHERE NOT EXISTS (SELECT 1 FROM workbench_press_totals WHERE press_id = NEW.press_id)"
    " AND (SELECT COUNT(*) FROM (SELECT 1 FROM workbench_decisions o"
    " WHERE o.press_id = NEW.press_id LIMIT 2)) = 1"
)
_GONE = (
    "DELETE FROM workbench_press_totals WHERE press_id = OLD.press_id"
    " AND NOT EXISTS (SELECT 1 FROM workbench_decisions o WHERE o.press_id = OLD.press_id)"
)


def _object_moved(row: str, sign: str) -> str:
    """A thing's row of a press, `row`, added to (`sign` +) or taken from its press's totals."""
    return _put(
        "UPDATE workbench_press_totals SET acts = acts {{S}} {{R}}.acts,"
        " untold = untold {{S}} {{R}}.untold, standing = standing {{S}} {{R}}.standing,"
        " objects = objects {{S}} ({{R}}.object_kind IS NOT NULL AND {{R}}.object_id IS NOT NULL)"
        " WHERE press_id = {{R}}.press_id AND whole = 1",
        R=row,
        S=sign,
    )


def _kind_moved(row: str, sign: str) -> str:
    """A thing a press was about, `row`, counted in (+) or out of its press's kinds."""
    kinds = (
        "json_set(kinds, {{PATH}}, {{COUNT}} + 1)"
        if sign == "+"
        else "CASE WHEN {{COUNT}} <= 1 THEN json_remove(kinds, {{PATH}})"
        " ELSE json_set(kinds, {{PATH}}, {{COUNT}} - 1) END"
    )
    return _put(
        _put(
            "UPDATE workbench_press_totals SET kinds = {{KINDS}}"
            " WHERE press_id = {{R}}.press_id AND whole = 1",
            KINDS=kinds,
        ),
        COUNT="COALESCE(json_extract(kinds, {{PATH}}), 0)",
        PATH="""'$."' || {{R}}.kind || '"'""",
        R=row,
    )


#: The totals' own triggers: an act's label moving, a subject arriving, changing or going, and an
#: act undone, redone or renamed where it stands.
TOTALS_TRIGGERS: Final = (
    (
        "workbench_totals_act_labelled",
        "CREATE TRIGGER IF NOT EXISTS workbench_totals_act_labelled"
        " AFTER UPDATE OF press_id ON workbench_decisions"
        f" WHEN OLD.press_id IS NULL AND NEW.press_id IS NOT NULL BEGIN {_ARRIVES_ALONE}; END",
    ),
    (
        "workbench_totals_act_moves",
        "CREATE TRIGGER IF NOT EXISTS workbench_totals_act_moves"
        " AFTER UPDATE OF press_id ON workbench_decisions"
        " WHEN OLD.press_id IS NOT NULL AND OLD.press_id IS NOT NEW.press_id"
        f" BEGIN {_LEAVES}; {_ARRIVES}; {_LEFT_BEHIND}; END",
    ),
    (
        "workbench_totals_subject_arrives",
        "CREATE TRIGGER IF NOT EXISTS workbench_totals_subject_arrives"
        f" AFTER INSERT ON workbench_decision_subjects BEGIN {_SUBJECT_ARRIVES}; END",
    ),
    (
        "workbench_totals_subject_changes",
        "CREATE TRIGGER IF NOT EXISTS workbench_totals_subject_changes"
        f" AFTER UPDATE ON workbench_decision_subjects BEGIN {_SUBJECT_LEAVES};"
        f" {_SUBJECT_ARRIVES}; END",
    ),
    (
        "workbench_totals_subject_goes",
        "CREATE TRIGGER IF NOT EXISTS workbench_totals_subject_goes"
        f" AFTER DELETE ON workbench_decision_subjects BEGIN {_SUBJECT_LEAVES}; END",
    ),
    (
        "workbench_totals_act_stands",
        splice(
            "CREATE TRIGGER IF NOT EXISTS workbench_totals_act_stands"
            " AFTER UPDATE OF queue, actor_id, reversed_at ON workbench_decisions"
            " WHEN {{STAYS}} AND {{SAME_THING}} BEGIN"
            " UPDATE workbench_press_objects"
            " SET untold = untold - (OLD.actor_id IS NULL) + (NEW.actor_id IS NULL),"
            " standing = standing - {{WAS}} + {{IS}}"
            " WHERE press_id = NEW.press_id AND object_kind IS NEW.object_kind"
            " AND object_id IS NEW.object_id; END",
            STAYS=_STAYS,
            SAME_THING=_SAME_THING,
            WAS=_of("OLD"),
            IS=_of("NEW"),
        ),
    ),
    (
        "workbench_totals_act_renamed",
        "CREATE TRIGGER IF NOT EXISTS workbench_totals_act_renamed"
        " AFTER UPDATE OF object_kind, object_id, object_name ON workbench_decisions"
        f" WHEN {_STAYS} AND NOT ({_SAME_THING}) BEGIN {_OBJECT_LEAVES}; {_ARRIVES_ALONE}; "
        + splice(_OWE, L="NEW.press_id", PART="3", K="OLD.object_kind", I="OLD.object_id")
        + "; END",
    ),
)

#: Each press's own totals kept from its two tables: a thing's row in or out, a thing's row
#: changed, a thing it was about in or out (that row is never moved: it goes and comes again).
#: Kept apart from the triggers above, so making these again owes the presses their own totals
#: and never sums the record whole in one write.
ROLLUP_TRIGGERS: Final = tuple(
    (name, f"CREATE TRIGGER IF NOT EXISTS {name} {when} BEGIN {body}; END")
    for name, when, body in (
        (
            "workbench_press_totals_object_in",
            "AFTER INSERT ON workbench_press_objects",
            _BORN + "; " + _object_moved("NEW", "+"),
        ),
        (
            "workbench_press_totals_object_out",
            "AFTER DELETE ON workbench_press_objects",
            _object_moved("OLD", "-") + "; " + _GONE,
        ),
        (
            "workbench_press_totals_object_changes",
            "AFTER UPDATE ON workbench_press_objects",
            _object_moved("OLD", "-") + "; " + _object_moved("NEW", "+"),
        ),
        (
            "workbench_press_totals_subject_in",
            "AFTER INSERT ON workbench_press_subjects",
            _kind_moved("NEW", "+"),
        ),
        (
            "workbench_press_totals_subject_out",
            "AFTER DELETE ON workbench_press_subjects",
            _kind_moved("OLD", "-"),
        ),
    )
)

#: The same triggers dropped, for a test that rebuilds them.
TOTALS_DROPS: Final = tuple(
    f"DROP TRIGGER {name}" for name, _ddl in (*TOTALS_TRIGGERS, *ROLLUP_TRIGGERS)
)

#: Totals that differ from the record summed again, either way round. Empty is the only right answer.
TOTALS_DIFFERENCES = splice(
    """
WITH objects AS (
  SELECT press_id, object_kind, object_id, MAX(object_name) AS name, COUNT(*) AS acts,
         SUM(actor_id IS NULL) AS untold, SUM({{STANDS}}) AS standing
    FROM workbench_decisions WHERE press_id IS NOT NULL
   GROUP BY press_id, object_kind, object_id
), subjects AS (
  SELECT d.press_id, s.kind, s.subject_id, MAX(s.name) AS name, COUNT(*) AS acts,
         MAX(d.decided_at) AS at, MAX(d.id) AS latest
    FROM workbench_decisions d CROSS JOIN workbench_decision_subjects s ON s.decision_id = d.id
   WHERE d.press_id IS NOT NULL
   GROUP BY d.press_id, s.kind, s.subject_id
), kept_objects AS (
  SELECT press_id, object_kind, object_id, name, acts, untold, standing FROM workbench_press_objects
), kept_subjects AS (
  SELECT press_id, kind, subject_id, name, acts, at, latest FROM workbench_press_subjects
)
SELECT 'object' AS part, press_id FROM (SELECT * FROM objects EXCEPT SELECT * FROM kept_objects)
UNION ALL
SELECT 'object', press_id FROM (SELECT * FROM kept_objects EXCEPT SELECT * FROM objects)
UNION ALL
SELECT 'subject', press_id FROM (SELECT * FROM subjects EXCEPT SELECT * FROM kept_subjects)
UNION ALL
SELECT 'subject', press_id FROM (SELECT * FROM kept_subjects EXCEPT SELECT * FROM subjects)
""",
    STANDS=_of("workbench_decisions"),
)

#: A press's own totals that differ from its two tables summed again, either way round, and a label
#: with no totals row or a row with no label. A press still owed is checked for its row only.
PRESS_TOTALS_DIFFERENCES = """
WITH whole AS (
  SELECT press_id, acts, untold, standing, objects FROM workbench_press_totals WHERE whole = 1
), summed AS (
  SELECT press_id, SUM(acts) AS acts, SUM(untold) AS untold, SUM(standing) AS standing,
         SUM(object_kind IS NOT NULL AND object_id IS NOT NULL) AS objects
    FROM workbench_press_objects WHERE press_id IN (SELECT press_id FROM whole)
   GROUP BY press_id
), kept_kinds AS (
  SELECT t.press_id, k.key AS kind, k.value AS things
    FROM workbench_press_totals t, json_each(t.kinds) k WHERE t.whole = 1
), kinds AS (
  SELECT press_id, kind, COUNT(*) AS things FROM workbench_press_subjects
   WHERE press_id IN (SELECT press_id FROM whole) GROUP BY press_id, kind
), labels AS (
  SELECT DISTINCT press_id FROM workbench_decisions WHERE press_id IS NOT NULL
)
SELECT 'totals' AS part, press_id FROM (SELECT * FROM whole EXCEPT SELECT * FROM summed)
UNION ALL
SELECT 'totals', press_id FROM (SELECT * FROM summed EXCEPT SELECT * FROM whole)
UNION ALL
SELECT 'kinds', press_id FROM (SELECT * FROM kept_kinds EXCEPT SELECT * FROM kinds)
UNION ALL
SELECT 'kinds', press_id FROM (SELECT * FROM kinds EXCEPT SELECT * FROM kept_kinds)
UNION ALL
SELECT 'unlabelled', press_id FROM workbench_press_totals
 WHERE press_id NOT IN (SELECT press_id FROM labels)
UNION ALL
SELECT 'untotalled', press_id FROM labels
 WHERE press_id NOT IN (SELECT press_id FROM workbench_press_totals)
"""


async def totals_differences(database: Database) -> list[tuple[str, str]]:
    """Every stored total that is not the record summed again, by part and press: empty when the
    totals are right. A whole-record walk, for tests and checks, never for a press."""
    found: list[tuple[str, str]] = []
    for statement in (TOTALS_DIFFERENCES, PRESS_TOTALS_DIFFERENCES):
        found += [
            (str(row["part"]), str(row["press_id"])) for row in await database.fetch_all(statement)
        ]
    return found


# --- the presses owed their own totals, summed a page per write behind the start ---

_OWED_PAGE = "SELECT press_id FROM workbench_press_totals WHERE whole = 0 ORDER BY press_id LIMIT ?"
_PAGE_OBJECTS = """
SELECT o.press_id AS press_id, SUM(o.acts) AS acts, SUM(o.untold) AS untold,
       SUM(o.standing) AS standing, SUM(o.object_kind IS NOT NULL AND o.object_id IS NOT NULL) AS objects
  FROM json_each(?) j CROSS JOIN workbench_press_objects o ON o.press_id = j.value
 GROUP BY o.press_id
"""
_PAGE_KINDS = """
SELECT s.press_id AS press_id, s.kind AS kind, COUNT(*) AS things
  FROM json_each(?) j CROSS JOIN workbench_press_subjects s ON s.press_id = j.value
 GROUP BY s.press_id, s.kind
"""
_FILLED = (
    "UPDATE workbench_press_totals SET acts = ?, untold = ?, standing = ?, objects = ?, kinds = ?,"
    " whole = 1 WHERE press_id = ? AND whole = 0"
)
_ANY_OWED = "SELECT 1 FROM workbench_press_totals WHERE whole = 0 LIMIT 1"
_KEPT = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'workbench_press_totals'"

#: The most presses one page sums, and the first page of a run: grown from there by what it held.
FILL_PAGE = 500
FIRST_FILL = 20


async def fill_page(connection: Connection, limit: int) -> int:
    """The next `limit` owed presses summed from their two tables, in this write: how many."""
    presses = [
        str(row["press_id"]) for row in await connection.execute_fetchall(_OWED_PAGE, (limit,))
    ]
    if not presses:
        return 0
    named = json.dumps(presses)
    sums = {
        str(row["press_id"]): (row["acts"], row["untold"], row["standing"], row["objects"])
        for row in await connection.execute_fetchall(_PAGE_OBJECTS, (named,))
    }
    kinds: dict[str, dict[str, int]] = {}
    for row in await connection.execute_fetchall(_PAGE_KINDS, (named,)):
        kinds.setdefault(str(row["press_id"]), {})[str(row["kind"])] = int(row["things"])
    for press in presses:
        counted = sums.get(press, (0, 0, 0, 0))
        await connection.execute(_FILLED, (*counted, json.dumps(kinds.get(press, {})), press))
    return len(presses)


async def presses_owed(database: Database) -> bool:
    """Asked by the start: whether any press is owed its own totals."""
    if not await database.fetch_all(_KEPT):
        return False
    return bool(await database.fetch_all(_ANY_OWED))


async def fill_owed(database: Database) -> None:
    """Behind the start: every owed press summed, a page per write sized by what the last held."""
    pacer = PagePacer(FIRST_FILL, most=FILL_PAGE)
    try:
        while True:
            async with database.write() as connection:
                began = time.monotonic()
                filled = await fill_page(connection, pacer.size)
            asked = pacer.size
            pacer.held((time.monotonic() - began) * 1000)
            if filled < asked:
                return
            await asyncio.sleep(pacer.pause)
    except Exception as failure:
        # Taken up again at the next start; a read meanwhile walks an owed press's acts.
        log.warning("history.press_totals_stopped", error=repr(failure))


after_boot(fill_owed, presses_owed)
