# SPDX-License-Identifier: AGPL-3.0-or-later
"""How many acts naming each thing of a press a User's Hidden holds back by a file, kept beside the
press's own sums (`history_held_presses`), so a line is told apart by its things, never its acts.

A file in that Hidden has no row here: it is off every line whatever its acts, and the press's row
counts it. No name and no moment is kept: those of the things a line shows are sought when it is
read (`history_held_lines`).
"""

from __future__ import annotations

from typing import Final

from sift.kernel.sql_splice import splice
from sift.kernel.vocabulary import LEDGER_QUEUE

# `about`: 1 for a thing the acts were about, 0 for one they were done with.
THINGS_TABLE: Final = """CREATE TABLE IF NOT EXISTS workbench_held_things (
  press_id TEXT NOT NULL,
  user_id  TEXT NOT NULL,
  about    INTEGER NOT NULL,
  kind     TEXT NOT NULL,
  thing    TEXT NOT NULL,
  acts     INTEGER NOT NULL,
  PRIMARY KEY (press_id, user_id, about, kind, thing),
  FOREIGN KEY (press_id, user_id)
    REFERENCES workbench_held_presses(press_id, user_id) ON DELETE CASCADE
) WITHOUT ROWID"""


def _put(template: str, **parts: str) -> str:
    for name, part in parts.items():
        template = template.replace("{{" + name + "}}", part)
    return template


def untold(row: str) -> str:
    """Whether the act `row` was no User's nor any task's."""
    return f"({row}.actor_id IS NULL)"


def stands(row: str) -> str:
    """Whether the act `row` is a receipt nobody has taken back."""
    return f"({row}.queue <> '{LEDGER_QUEUE}' AND {row}.reversed_at IS NULL)"


# Whether the thing is anything but a file in the Hidden of the User `{{U}}`.
_KEPT = """NOT ({{KIND}} = 'asset' AND EXISTS (SELECT 1 FROM workbench_held_files hf
                 WHERE hf.user_id = {{U}} AND hf.file_id = {{THING}}))"""
_INTO = "INSERT INTO workbench_held_things (press_id, user_id, about, kind, thing, acts)"
_ADDED = " ON CONFLICT DO UPDATE SET acts = acts + excluded.acts"
_THERE = """EXISTS (SELECT 1 FROM workbench_held_things t
                WHERE t.press_id = g.press_id AND t.user_id = {{U}} AND t.about = g.about
                  AND t.kind = g.kind AND t.thing = g.thing)"""

# A row for each thing of the act `{{ACT}}` and each User `{{USERS}}` selects, under `{{PRESS}}`.
_OF_ACT = _put(
    """SELECT {{PRESS}} AS press_id, u.user_id AS user_id, 0 AS about, d.object_kind AS kind,
       d.object_id AS thing
  FROM {{USERS}} u CROSS JOIN workbench_decisions d ON d.id = {{ACT}}
 WHERE {{PRESS}} IS NOT NULL AND d.object_kind IS NOT NULL AND d.object_id IS NOT NULL
   AND {{OBJECT}}
UNION ALL
SELECT {{PRESS}}, u.user_id, 1, s.kind, s.subject_id
  FROM {{USERS}} u CROSS JOIN workbench_decision_subjects s ON s.decision_id = {{ACT}}
 WHERE {{PRESS}} IS NOT NULL AND {{SUBJECT}}""",
    OBJECT=_put(_KEPT, KIND="d.object_kind", THING="d.object_id", U="u.user_id"),
    SUBJECT=_put(_KEPT, KIND="s.kind", THING="s.subject_id", U="u.user_id"),
)


def act_in(users: str, act: str, press: str) -> str:
    """The act newly held back from the Users `users` selects: one act more of each of its things."""
    of_act = _put(_OF_ACT, USERS=users, ACT=act, PRESS=press)
    return (
        f"{_INTO} SELECT press_id, user_id, about, kind, thing, 1"  # noqa: S608
        f" FROM ({of_act}) WHERE 1{_ADDED}"
    )


def act_out(users: str, act: str, press: str) -> str:
    """The act held back from them no more: each of its things sought by its own key, which an IN
    over them would walk the table for."""
    of_act = _put(_OF_ACT, USERS=users, ACT=act, PRESS=press)
    there = _put(_THERE, U="g.user_id")
    return (
        f"{_INTO} SELECT g.press_id, g.user_id, g.about, g.kind, g.thing, -1"  # noqa: S608
        f" FROM ({of_act}) g WHERE {there}{_ADDED}"
    )


def thing_in(users: str, press: str, about: int, kind: str, thing: str) -> str:
    """One thing more named by an act held back from the Users `users` selects."""
    return (
        f"{_INTO} SELECT {press}, u.user_id, {about}, {kind}, {thing}, 1 FROM {users} u"  # noqa: S608
        f" WHERE {press} IS NOT NULL AND {kind} IS NOT NULL AND {thing} IS NOT NULL"
        f" AND {_put(_KEPT, KIND=kind, THING=thing, U='u.user_id')}{_ADDED}"
    )


def thing_out(users: str, press: str, about: int, kind: str, thing: str) -> str:
    return (
        "UPDATE workbench_held_things SET acts = acts - 1"  # noqa: S608
        f" WHERE press_id = {press} AND user_id IN {users} AND about = {about}"
        f" AND kind = {kind} AND thing = {thing}"
    )


#: A thing no act held back names any more.
SPENT: Final = (
    "workbench_held_thing_spent",
    "AFTER UPDATE OF acts ON workbench_held_things WHEN NEW.acts <= 0",
    "DELETE FROM workbench_held_things WHERE press_id = NEW.press_id AND user_id = NEW.user_id"
    " AND about = NEW.about AND kind = NEW.kind AND thing = NEW.thing",
)

# --- a page of files counted in or out: `:acts` are the acts on one file or a few they alone hold,
# each its press, and `:objects` what those were done with, each `press, kind, thing, acts` ---

_OF_ACTS = _put(
    """SELECT o.press_id AS press_id, 0 AS about, o.kind AS kind, o.thing AS thing, o.acts AS acts
  FROM (SELECT json_extract(value, '$[0]') AS press_id, json_extract(value, '$[1]') AS kind,
               json_extract(value, '$[2]') AS thing, json_extract(value, '$[3]') AS acts
          FROM json_each(:objects)) o
 WHERE {{OBJECT}}
UNION ALL
SELECT a.value, 1, s.kind, s.subject_id, 1
  FROM json_each(:acts) a CROSS JOIN workbench_decision_subjects s ON s.decision_id = a.key
 WHERE {{SUBJECT}}""",
    OBJECT=_put(_KEPT, KIND="o.kind", THING="o.thing", U=":user"),
    SUBJECT=_put(_KEPT, KIND="s.kind", THING="s.subject_id", U=":user"),
)
THINGS_IN: Final = splice(
    """{{INTO}}
SELECT press_id, :user, about, kind, thing, SUM(acts) FROM ({{OF_ACTS}})
 GROUP BY press_id, about, kind, thing{{ADDED}}""",
    INTO=_INTO,
    OF_ACTS=_OF_ACTS,
    ADDED=_ADDED,
)
THINGS_OUT: Final = splice(
    """{{INTO}}
SELECT g.press_id, :user, g.about, g.kind, g.thing, -SUM(g.acts) FROM ({{OF_ACTS}}) g
 WHERE {{THERE}}
 GROUP BY g.press_id, g.about, g.kind, g.thing{{ADDED}}""",
    INTO=_INTO,
    THERE=_put(_THERE, U=":user"),
    OF_ACTS=_OF_ACTS,
    ADDED=_ADDED,
)

# The acts naming each of `:files`, about it or done with it.
NAMING: Final = """SELECT d.press_id AS press_id, 1 AS about, f.value AS file{{WHAT}}
  FROM json_each(:files) f
 CROSS JOIN workbench_decision_subjects s ON s.kind = 'asset' AND s.subject_id = f.value
 CROSS JOIN workbench_decisions d ON d.id = s.decision_id
 WHERE d.press_id IS NOT NULL{{AND}}
UNION ALL
SELECT d.press_id, 0, f.value{{WHAT}}
  FROM json_each(:files) f
 CROSS JOIN workbench_decisions d INDEXED BY ix_workbench_object
    ON d.object_kind = 'asset' AND d.object_id = f.value
 WHERE d.press_id IS NOT NULL{{AND}}"""
#: Files now in Hidden themselves: no thing of a press any more.
OWN_ROWS_OUT: Final = splice(
    """DELETE FROM workbench_held_things
 WHERE (press_id, user_id, about, kind, thing) IN (
       SELECT press_id, :user, about, 'asset', file FROM ({{NAMING}}))""",
    NAMING=_put(NAMING, WHAT="", AND=""),
)


def own_rows_in(counted: str) -> str:
    """Files out of Hidden: each a thing again of the acts naming it that `counted` finds another
    file holding still."""
    return splice(
        """{{INTO}}
SELECT press_id, :user, about, 'asset', file, COUNT(*) FROM ({{NAMING}})
 GROUP BY press_id, about, file
    ON CONFLICT DO UPDATE SET acts = excluded.acts""",
        INTO=_INTO,
        NAMING=_put(NAMING, WHAT="", AND=f" AND {counted}"),
    )


def things_of(held: str) -> str:
    """The things of the acts `held` selects, each with its User and press, all counted at once."""
    return splice(
        """{{INTO}}
SELECT press_id, user_id, about, kind, thing, COUNT(*) FROM (
  SELECT h.press_id AS press_id, h.user_id AS user_id, 0 AS about, d.object_kind AS kind,
         d.object_id AS thing
    FROM ({{HELD}}) h CROSS JOIN workbench_decisions d ON d.id = h.id
   WHERE d.object_kind IS NOT NULL AND d.object_id IS NOT NULL AND {{OBJECT}}
  UNION ALL
  SELECT h.press_id, h.user_id, 1, s.kind, s.subject_id
    FROM ({{HELD}}) h CROSS JOIN workbench_decision_subjects s ON s.decision_id = h.id
   WHERE {{SUBJECT}})
 GROUP BY press_id, user_id, about, kind, thing""",
        INTO=_INTO,
        HELD=held,
        OBJECT=_put(_KEPT, KIND="d.object_kind", THING="d.object_id", U="h.user_id"),
        SUBJECT=_put(_KEPT, KIND="s.kind", THING="s.subject_id", U="h.user_id"),
    )
