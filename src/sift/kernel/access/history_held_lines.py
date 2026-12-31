# SPDX-License-Identifier: AGPL-3.0-or-later
"""A folded line's press less what Hidden holds back, read from what is kept by press and by thing
(`history_held_presses`, `history_held_things`): one row a line and one a thing some of whose acts
are held, never an act. The name and the newest act of such a thing are sought only for those a line
shows, from the newest down.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from sift.kernel.access.history_held import ACTS_A_THING, acts_withheld
from sift.kernel.access.history_held_presses import COUNTED
from sift.kernel.db import Database, Row
from sift.kernel.sql_splice import splice

_SUMS = """
SELECT k.press_id AS press_id, k.acts AS acts, k.untold AS untold, k.standing AS standing,
       k.objects AS objects, k.files AS files
  FROM json_each(:presses) p
 CROSS JOIN workbench_held_presses k ON k.press_id = p.value AND k.user_id = :viewer
"""
# The things of these presses a held act names, none of them a file in Hidden, each beside its
# press's own row.
_THINGS = """
SELECT t.about AS about, t.press_id AS press_id, t.kind AS kind, t.thing AS thing, t.acts AS held,
       p.acts AS acts, p.name AS name, p.at AS at, p.latest AS latest
  FROM json_each(:presses) j
 CROSS JOIN workbench_held_things t ON t.press_id = j.value AND t.user_id = :viewer AND t.about = 1
 CROSS JOIN workbench_press_subjects p
    ON p.press_id = t.press_id AND p.kind = t.kind AND p.subject_id = t.thing
UNION ALL
SELECT 0, t.press_id, t.kind, t.thing, t.acts, o.acts, o.name, NULL, NULL
  FROM json_each(:presses) j
 CROSS JOIN workbench_held_things t ON t.press_id = j.value AND t.user_id = :viewer AND t.about = 0
 CROSS JOIN workbench_press_objects o
    ON o.press_id = t.press_id AND o.object_kind = t.kind AND o.object_id = t.thing
"""

# An act this admin is told of: neither counted among those their files hold nor one of `:others`.
_TOLD = splice(
    "d.id NOT IN (SELECT value FROM json_each(:others)) AND NOT {{COUNTED}}", COUNTED=COUNTED
)
_WANTED = """WITH wanted AS (
  SELECT json_extract(value, '$[0]') AS press_id, json_extract(value, '$[1]') AS kind,
         json_extract(value, '$[2]') AS thing, json_extract(value, '$[3]') AS name,
         json_extract(value, '$[4]') AS at, json_extract(value, '$[5]') AS latest
    FROM json_each(:wanted)
)"""
_NAMES_IT = """EXISTS (SELECT 1 FROM workbench_decision_subjects s
                 WHERE s.decision_id = d.id AND s.kind = w.kind AND s.subject_id = w.thing)"""
# Whether the newest act, the newest moment and the largest name a press keeps of a thing are each
# an act's this admin is told of; most often the one act is all three.
_NEWEST_TOLD = splice(
    """{{WANTED}}
SELECT w.press_id AS press_id, w.kind AS kind, w.thing AS thing
  FROM wanted w
 WHERE EXISTS (SELECT 1 FROM workbench_decisions d WHERE d.id = w.latest AND {{TOLD}})
   AND EXISTS (SELECT 1 FROM workbench_decisions d
                WHERE d.press_id = w.press_id AND d.decided_at = w.at AND {{NAMES_IT}} AND {{TOLD}})
   AND (w.name IS NULL
     OR EXISTS (SELECT 1 FROM workbench_decision_subjects s
                 CROSS JOIN workbench_decisions d ON d.id = s.decision_id
                 WHERE s.kind = w.kind AND s.subject_id = w.thing AND s.name = w.name
                   AND d.press_id = w.press_id AND {{TOLD}}))
""",
    WANTED=_WANTED,
    NAMES_IT=_NAMES_IT,
    TOLD=_TOLD,
)
# The things for which one is not: summed from their own acts of the press.
_NEWEST_LEFT = splice(
    """{{WANTED}}
SELECT w.press_id AS press_id, w.kind AS kind, w.thing AS thing, MAX(s.name) AS name,
       MAX(d.decided_at) AS at, MAX(d.id) AS latest
  FROM wanted w
 CROSS JOIN workbench_decision_subjects s ON s.kind = w.kind AND s.subject_id = w.thing
 CROSS JOIN workbench_decisions d ON d.id = s.decision_id AND d.press_id = w.press_id
 WHERE {{TOLD}}
 GROUP BY w.press_id, w.kind, w.thing
""",
    WANTED=_WANTED,
    TOLD=_TOLD,
)
# The same for presses of few acts, each read once: things about (1) and done with (0).
_LEFT_BY_PRESS = splice(
    """{{WANTED}}
SELECT 1 AS about, d.press_id AS press_id, s.kind AS kind, s.subject_id AS thing,
       MAX(s.name) AS name, MAX(d.decided_at) AS at, MAX(d.id) AS latest
  FROM (SELECT DISTINCT press_id FROM wanted) p
 CROSS JOIN workbench_decisions d ON d.press_id = p.press_id
 CROSS JOIN workbench_decision_subjects s ON s.decision_id = d.id
 WHERE (d.press_id, +s.kind, +s.subject_id) IN (SELECT press_id, kind, thing FROM wanted WHERE about)
   AND {{TOLD}}
 GROUP BY d.press_id, s.kind, s.subject_id
UNION ALL
SELECT 0, d.press_id, d.object_kind, d.object_id, MAX(d.object_name), 0, ''
  FROM (SELECT DISTINCT press_id FROM wanted) p
 CROSS JOIN workbench_decisions d ON d.press_id = p.press_id
 WHERE (d.press_id, +d.object_kind, +d.object_id) IN
       (SELECT press_id, kind, thing FROM wanted WHERE NOT about)
   AND {{TOLD}}
 GROUP BY d.press_id, d.object_kind, d.object_id
""",
    WANTED="""WITH wanted AS MATERIALIZED (
  SELECT json_extract(value, '$[0]') AS about, json_extract(value, '$[1]') AS press_id,
         json_extract(value, '$[2]') AS kind, json_extract(value, '$[3]') AS thing
    FROM json_each(:wanted)
)""",
    TOLD=_TOLD,
)
# The name of a thing done with: the press's own where an act told carries it, else the largest one
# such an act does.
_NAMES_LEFT = splice(
    """{{WANTED}}
SELECT w.press_id AS press_id, w.kind AS kind, w.thing AS thing,
       COALESCE((SELECT w.name WHERE EXISTS (
                   SELECT 1 FROM workbench_decisions d
                    WHERE d.press_id = w.press_id AND d.object_kind = w.kind
                      AND d.object_id = w.thing AND d.object_name = w.name AND {{TOLD}})),
                (SELECT MAX(d.object_name) FROM workbench_decisions d
                  WHERE d.press_id = w.press_id AND d.object_kind = w.kind
                    AND d.object_id = w.thing AND {{TOLD}})) AS name
  FROM wanted w
""",
    WANTED=_WANTED,
    TOLD=_TOLD,
)

Key = tuple[str, str]


@dataclass(slots=True)
class Part:
    """A thing some of a press's acts naming it are held back: how many are left, and the name and
    newest act the press keeps of it, no smaller than its own until it is settled."""

    acts: int
    name: str | None
    at: int
    latest: str
    settled: bool = False


@dataclass(slots=True)
class Less:
    """What comes off one press: its sums, how many of its things are gone, the things gone that are
    no file in Hidden (`objects` and `subjects`, None), and those left in part."""

    acts: int = 0
    untold: int = 0
    standing: int = 0
    objects_gone: int = 0
    gone: Counter[str] = field(default_factory=Counter)
    objects: dict[Key, Part | None] = field(default_factory=dict)
    subjects: dict[Key, Part | None] = field(default_factory=dict)

    def takes(self, about: int, key: Key, left: Part) -> None:
        kept = left if left.acts > 0 else None
        if about:
            self.subjects[key] = kept
            self.gone[key[0]] += kept is None
        else:
            self.objects[key] = kept
            self.objects_gone += kept is None


async def less_by_press(
    database: Database, values: Mapping[str, object], presses: Sequence[str], near: str
) -> tuple[dict[str, Less], str]:
    """What Hidden holds back from each of these presses, and the acts of theirs anything but a file
    holds, as a JSON list. `near` is those acts as the page's own read found them, each its id and
    whether that is certain."""
    bound = {"viewer": values["viewer"], "presses": json.dumps(list(presses))}
    less = {
        str(row["press_id"]): Less(
            acts=int(row["acts"]),
            untold=int(row["untold"]),
            standing=int(row["standing"]),
            objects_gone=int(row["objects"]),
            gone=Counter(asset=int(row["files"])),
        )
        for row in await database.fetch_all(_SUMS, bound)
    }
    things: dict[tuple[int, str, Key], Part] = {}
    for row in await database.fetch_all(_THINGS, bound):
        key = (int(row["about"]), str(row["press_id"]), (str(row["kind"]), str(row["thing"])))
        things[key] = _part(row, int(row["acts"]) - int(row["held"]))
    others: list[str] = []
    hidden: set[tuple[str, Key]] = set()
    for row in [] if near == "[]" else await acts_withheld(database, values, presses, near):
        press, part = str(row["press_id"]), int(row["part"])
        if part == 0:
            one = less.setdefault(press, Less())
            one.acts += int(row["acts"])
            one.untold += int(row["untold"])
            one.standing += int(row["standing"])
            others += json.loads(str(row["name"]))
            continue
        thing = (str(row["kind"]), str(row["thing"]))
        if part == 3:
            hidden.add((press, thing))
            continue
        known = things.setdefault(
            (part - 1, press, thing), _part(row, int(row["kept_acts"]), "kept_")
        )
        known.acts -= int(row["acts"])
    for (about, press, thing), left in things.items():
        # A file in Hidden is counted by its press's row already.
        if (press, thing) not in hidden:
            less.setdefault(press, Less()).takes(about, thing, left)
    return less, json.dumps(others)


def _part(row: Row, acts: int, kept: str = "") -> Part:
    name, at, latest = row[f"{kept}name"], row[f"{kept}at"], row[f"{kept}latest"]
    return Part(
        acts,
        None if name is None else str(name),
        0 if at is None else int(at),
        "" if latest is None else str(latest),
    )


@dataclass(slots=True)
class Listing:
    """One kind of thing a line lists a page of: those told whole, and those left in part. By the
    newest act, or by id where the line pages its files."""

    press: str
    kind: str
    by_id: bool
    parts: dict[str, Part]
    whole: list[tuple[int, str, str]] = field(default_factory=list)

    def unsettled(self, shown: int, ahead: int) -> list[list[object]]:
        """The parts among the first `shown` still to be settled, and as many as `ahead` after them,
        asked together."""
        ranked = [(at, latest, thing) for at, latest, thing in self.whole]
        ranked += [(one.at, one.latest, thing) for thing, one in self.parts.items()]
        if self.by_id:
            ranked.sort(key=lambda one: one[2])
        else:
            ranked.sort(reverse=True)
        if all(self._told(thing) for _at, _latest, thing in ranked[:shown]):
            return []
        return [
            [self.press, self.kind, thing, one.name, one.at, one.latest]
            for _at, _latest, thing in ranked[: shown + ahead]
            if (one := self.parts.get(thing)) is not None and not one.settled
        ]

    def _told(self, thing: str) -> bool:
        one = self.parts.get(thing)
        return one is None or one.settled


async def settle_small(
    database: Database,
    viewer: object,
    others: str,
    less: Mapping[str, Less],
    acts: Mapping[str, int],
    shown: int,
) -> None:
    """Every thing in part of the presses that cost less read act by act than `shown` of their things
    one by one."""
    wanted: dict[tuple[int, str, Key], Part] = {}
    for press, one in less.items():
        parts = [(1, key, part) for key, part in one.subjects.items() if part is not None]
        parts += [(0, key, part) for key, part in one.objects.items() if part is not None]
        if acts.get(press, 0) <= ACTS_A_THING * min(len(parts), shown):
            wanted |= {(about, press, key): part for about, key, part in parts}
    if not wanted:
        return
    asks = json.dumps([[about, press, *key] for about, press, key in wanted])
    bound = {"viewer": viewer, "others": others, "wanted": asks}
    for row in await database.fetch_all(_LEFT_BY_PRESS, bound):
        key = (str(row["kind"]), str(row["thing"]))
        part = wanted[int(row["about"]), str(row["press_id"]), key]
        part.name = None if row["name"] is None else str(row["name"])
        part.at, part.latest, part.settled = int(row["at"]), str(row["latest"]), True


async def settle(
    database: Database, viewer: object, others: str, listings: Sequence[Listing], shown: int
) -> None:
    """The name and newest act of each thing in part its line shows, as this admin is told of them:
    from the first down, since what a press keeps is no smaller than what is left."""
    of = {(one.press, one.kind): one for one in listings}
    ahead = 0
    while wanted := [ask for one in listings for ask in one.unsettled(shown, ahead)]:
        ahead = 2 * ahead + shown
        bound = {"viewer": viewer, "others": others, "wanted": json.dumps(wanted)}
        for row in await database.fetch_all(_NEWEST_TOLD, bound):
            of[str(row["press_id"]), str(row["kind"])].parts[str(row["thing"])].settled = True
        left = [
            ask for ask in wanted if not of[str(ask[0]), str(ask[1])].parts[str(ask[2])].settled
        ]
        if left:
            bound["wanted"] = json.dumps(left)
            for row in await database.fetch_all(_NEWEST_LEFT, bound):
                name = None if row["name"] is None else str(row["name"])
                one = of[str(row["press_id"]), str(row["kind"])].parts[str(row["thing"])]
                one.name, one.at, one.latest = name, int(row["at"]), str(row["latest"])
                one.settled = True
        for press, kind, thing, *_kept in left:
            # Its last act told of went between the two reads.
            if not of[str(press), str(kind)].parts[str(thing)].settled:
                del of[str(press), str(kind)].parts[str(thing)]


async def names_left(
    database: Database, viewer: object, others: str, wanted: Sequence[tuple[str, Key, Part]]
) -> None:
    """The name of each of these things a press was done with, as this admin is told of it."""
    asked = {
        (press, *key): one for press, key, one in wanted if one.name is not None and not one.settled
    }
    if not asked:
        return
    asks = json.dumps([[*key, one.name] for key, one in asked.items()])
    bound = {"viewer": viewer, "others": others, "wanted": asks}
    for row in await database.fetch_all(_NAMES_LEFT, bound):
        one = asked[str(row["press_id"]), str(row["kind"]), str(row["thing"])]
        one.name = None if row["name"] is None else str(row["name"])
