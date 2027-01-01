# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace

from sift.kernel.access.held_places import gone_file_said
from sift.kernel.access.history_deletes import deletes_told
from sift.kernel.access.history_events import (
    _EVENT_COLUMNS,
    _FILTERED,
    DEFAULT_LIMIT,
    FEED_FOLD_SHOWN,
    NOTHING_HIDDEN,
    LedgerEvent,
    Thing,
    _event,
    _kept,
    is_press,
    press_files,
    subjects_of,
    verdict_of,
)
from sift.kernel.access.history_feed_pages import _IN_PRESS, page_of_presses
from sift.kernel.access.history_guest_pages import page_for_guest
from sift.kernel.access.history_held import Withheld, withheld
from sift.kernel.access.history_held_lines import (
    Less,
    Listing,
    Part,
    less_by_press,
    names_left,
    settle,
    settle_small,
)
from sift.kernel.access.history_presses import told_again
from sift.kernel.access.viewer import Viewer
from sift.kernel.db import Database, Row, in_clause
from sift.kernel.sql_splice import splice
from sift.kernel.vocabulary import LEDGER_QUEUE

_MEMBERS = splice(
    """
WITH lines AS (
  SELECT json_extract(value, '$[0]') AS top, json_extract(value, '$[1]') AS press_id,
         json_extract(value, '$[2]') AS from_at, json_extract(value, '$[3]') AS from_id,
         json_extract(value, '$[4]') AS to_at
    FROM json_each(:lines)
),
folds AS MATERIALIZED (
  SELECT d.id AS id, d.decided_at AS at, l.top AS top
    FROM lines l
    JOIN workbench_decisions d
      ON d.press_id = l.press_id AND d.decided_at BETWEEN l.from_at AND l.to_at
   WHERE (d.decided_at, d.id) >= (l.from_at, l.from_id)
     AND (d.decided_at, d.id) <= (l.to_at, l.top)
{{NOTHING_HIDDEN}}
{{FILTERED}}
)""",
    NOTHING_HIDDEN=NOTHING_HIDDEN,
    FILTERED=_FILTERED,
)

_FOLDED_THINGS = splice(
    """{{MEMBERS}}
SELECT 0 AS part, f.top AS top, d.object_kind AS kind, d.object_id AS id,
       MAX(d.object_name) AS name, COUNT(*) AS acts,
       SUM(CASE WHEN d.actor_id IS NULL THEN 1 ELSE 0 END) AS untold,
       SUM(CASE WHEN d.queue <> :ledger AND d.reversed_at IS NULL THEN 1 ELSE 0 END) AS standing,
       NULL AS at, NULL AS latest
  FROM folds f
  CROSS JOIN workbench_decisions d ON d.id = f.id
 GROUP BY f.top, d.object_kind, d.object_id
UNION ALL
SELECT 1, f.top, s.kind, s.subject_id, MAX(s.name), 0, 0, 0, MAX(f.at), MAX(f.id)
  FROM folds f
  CROSS JOIN workbench_decision_subjects s ON s.decision_id = f.id
 WHERE s.kind <> 'asset'
    OR EXISTS (SELECT 1 FROM viewer_assets v
                WHERE v.user_id = :viewer AND v.asset_id = s.subject_id
                  AND (:reveal = 1 OR v.concealed = 0))
    OR {{GONE}}
 GROUP BY f.top, s.kind, s.subject_id
 ORDER BY part, at DESC, latest DESC
""",
    MEMBERS=_MEMBERS,
    GONE=gone_file_said("s.subject_id"),
)

_ALL_OF_KIND = """
SELECT p.value AS press_id
  FROM json_each(:presses) p
 WHERE NOT EXISTS (
         SELECT 1 FROM workbench_decisions d
          WHERE d.press_id = p.value
            AND NOT EXISTS (SELECT 1 FROM workbench_decision_subjects s
                             WHERE s.decision_id = d.id AND s.kind = :kind))
"""

_STORED_TOTALS = """
SELECT t.press_id AS press_id, t.acts AS acts, t.untold AS untold, t.standing AS standing,
       t.objects AS objects, t.kinds AS kinds
  FROM json_each(:presses) j
  CROSS JOIN workbench_press_totals t ON t.press_id = j.value
 WHERE t.whole = 1
"""

_STORED_THINGS = """
WITH kinds AS (
  SELECT json_extract(value, '$[0]') AS press_id, json_extract(value, '$[1]') AS kind,
         json_extract(value, '$[2]') AS by_id
    FROM json_each(:kinds)
)
SELECT 0 AS part, o.press_id AS press_id, o.object_kind AS kind, o.object_id AS id,
       o.name AS name, o.acts AS acts, NULL AS at, NULL AS latest
  FROM json_each(:presses) j
  CROSS JOIN workbench_press_objects o
    ON o.rowid IN (SELECT x.rowid FROM workbench_press_objects x
                    WHERE x.press_id = j.value AND x.object_kind IS NOT NULL
                      AND x.object_id IS NOT NULL
                      AND x.press_id || ' ' || x.object_kind || ' ' || x.object_id
                          NOT IN (SELECT value FROM json_each(:objects))
                      AND NOT (x.object_kind = 'asset' AND EXISTS (
                               SELECT 1 FROM workbench_held_files h
                                WHERE h.user_id = :hiding AND h.file_id = x.object_id))
                    ORDER BY x.acts DESC, x.object_kind, x.object_id LIMIT :shown)
UNION ALL
SELECT 1, s.press_id, s.kind, s.subject_id, s.name, s.acts, s.at, s.latest
  FROM kinds k
  CROSS JOIN workbench_press_subjects s
    ON s.press_id = k.press_id AND s.kind = k.kind
   AND s.subject_id IN (SELECT x.subject_id FROM workbench_press_subjects x
                         WHERE x.press_id = k.press_id AND x.kind = k.kind
                           AND x.press_id || ' ' || x.kind || ' ' || x.subject_id
                               NOT IN (SELECT value FROM json_each(:subjects))
                           AND NOT (x.kind = 'asset' AND EXISTS (
                                    SELECT 1 FROM workbench_held_files h
                                     WHERE h.user_id = :hiding AND h.file_id = x.subject_id))
                         ORDER BY x.at DESC, x.latest DESC, x.subject_id DESC LIMIT :shown)
 WHERE k.by_id = 0
UNION ALL
SELECT 2, s.press_id, s.kind, s.subject_id, s.name, s.acts, s.at, s.latest
  FROM kinds k
  CROSS JOIN workbench_press_subjects s
    ON s.press_id = k.press_id AND s.kind = k.kind
   AND s.subject_id IN (SELECT x.subject_id FROM workbench_press_subjects x
                         WHERE x.press_id = k.press_id AND x.kind = k.kind
                           AND x.press_id || ' ' || x.kind || ' ' || x.subject_id
                               NOT IN (SELECT value FROM json_each(:subjects))
                           AND NOT (x.kind = 'asset' AND EXISTS (
                                    SELECT 1 FROM workbench_held_files h
                                     WHERE h.user_id = :hiding AND h.file_id = x.subject_id))
                         ORDER BY x.subject_id LIMIT :shown)
 WHERE k.by_id = 1
"""

_UNDER = splice(
    """
SELECT r.value AS receipt,
       (SELECT d.id FROM workbench_decisions d WHERE d.under = r.value
{{NOTHING_HIDDEN}}
         ORDER BY d.decided_at DESC, d.id DESC LIMIT 1) AS id,
       (SELECT d.id FROM workbench_decisions d WHERE d.under = r.value
{{NOTHING_HIDDEN}}
         ORDER BY d.decided_at, d.id LIMIT 1) AS first,
       (SELECT d.press_id FROM workbench_decisions d WHERE d.under = r.value LIMIT 1) AS press_id
  FROM json_each(:receipts) r
 WHERE EXISTS (SELECT 1 FROM workbench_decisions d WHERE d.under = r.value)
""",
    NOTHING_HIDDEN=NOTHING_HIDDEN,
)

_ACTS_UNDER = splice(
    "SELECT d.id AS id FROM workbench_decisions d WHERE d.under = :receipt\n{{NOTHING_HIDDEN}}\n"
    " ORDER BY d.decided_at, d.id\n",
    NOTHING_HIDDEN=NOTHING_HIDDEN,
)

_FOLDED_MEMBERS = splice(
    """
SELECT d.id AS id, d.queue AS queue
  FROM workbench_decisions me
  JOIN workbench_decisions d ON {{IN_PRESS}}
 WHERE me.id = :event
{{NOTHING_HIDDEN}}
{{FILTERED}}
 ORDER BY d.decided_at DESC, d.id DESC
""",
    IN_PRESS=_IN_PRESS,
    C="me",
    NOTHING_HIDDEN=NOTHING_HIDDEN,
    FILTERED=_FILTERED,
)

_EVENTS_BY_ID = splice(
    "{{COLUMNS}}\n  FROM workbench_decisions d\n WHERE d.id IN (?*)\n",
    COLUMNS=_EVENT_COLUMNS,
)


@dataclass(frozen=True, slots=True)
class FoldedThing:
    kind: str
    id: str
    name: str | None
    acts: int


@dataclass(frozen=True, slots=True)
class Press:
    event: LedgerEvent
    folded: int = 1
    first: LedgerEvent | None = None
    objects: tuple[FoldedThing, ...] = ()
    subjects: tuple[Thing, ...] = ()
    untold: int = 0
    standing: int = 0
    objects_total: int = 0
    subject_counts: Mapping[str, int] = field(default_factory=dict)
    first_files: tuple[Thing, ...] = ()
    files: int | None = None
    under: Press | None = None


def _fold_values(
    viewer: Viewer, kind: str | None, verb: str | None, decisions: bool
) -> dict[str, object]:
    return {
        **verdict_of(viewer),
        "kind": kind,
        "verb": verb,
        "decisions": int(decisions),
        "ledger": LEDGER_QUEUE,
    }


async def presses_recent(
    database: Database,
    viewer: Viewer,
    *,
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
    kind: str | None = None,
    verb: str | None = None,
    decisions: bool = False,
) -> tuple[list[Press], int]:
    values = _fold_values(viewer, kind, verb, decisions)
    asked = {**values, "limit": _kept(limit), "offset": max(0, offset)}
    read = None if viewer.is_admin else await page_for_guest(database, viewer, kind, asked)
    rows, total = read or await page_of_presses(database, viewer, kind, asked)
    if not rows:
        return [], total
    firsts = {str(row["id"]): str(row["first"]) for row in rows if row["first"] != row["id"]}
    wanted = sorted({*(str(row["id"]) for row in rows), *firsts.values()})
    statement, bound = in_clause(_EVENTS_BY_ID, wanted)
    events = {
        one.id: one for one in (_event(row) for row in await database.fetch_all(statement, bound))
    }
    events, files = await _subjects_read(database, viewer, events)
    spans = [
        [key, row["press_id"], events[firsts[key]].at, firsts[key], events[key].at]
        for row in rows
        if (key := str(row["id"])) in firsts and key in events and firsts[key] in events
    ]
    held: dict[str, _Held] = {}
    if viewer.is_admin and not decisions and spans:
        whole = spans if kind is None else await _all_of_kind(database, kind, spans)
        found = rows[0].get("near")
        near = None if found is None else str(found)
        if near is not None and rows[0].get("kept"):
            held = await _kept_lines(database, values, whole, near)
        else:
            held = await _stored(database, values, whole, near=near)
    held |= await _held(database, values, [one for one in spans if one[0] not in held])
    alone = [key for row in rows if (key := str(row["id"])) not in firsts and key in events]
    under = await _written_under(
        database, viewer, [one for one in alone if events[one].queue != LEDGER_QUEUE]
    )
    presses: list[Press] = []
    for line in rows:
        key = str(line["id"])
        event = events.get(key)
        if event is None:
            continue
        if key not in firsts:
            presses.append(Press(event=event, files=files.get(key), under=under.get(key)))
            continue
        parts = held.get(key, _Held())
        presses.append(
            replace(
                parts.shaped(),
                event=event,
                folded=max(parts.acts, 2),
                first=events.get(firsts[key]),
            )
        )
    presses = await deletes_told(database, viewer, await _said_again(database, presses))
    return presses, total


async def _all_of_kind(
    database: Database, kind: str, spans: list[list[object]]
) -> list[list[object]]:
    bound = {"presses": json.dumps([one[1] for one in spans]), "kind": kind}
    whole = {str(row["press_id"]) for row in await database.fetch_all(_ALL_OF_KIND, bound)}
    return [one for one in spans if str(one[1]) in whole]


async def _said_again(database: Database, lines: Sequence[Press]) -> list[Press]:
    told: list[tuple[LedgerEvent, list[str]]] = []
    for one in lines:
        things = one.subjects if one.folded > 1 else one.event.subjects
        files = [thing.id for thing in things if thing.kind == "asset"]
        whole = one.folded == 1 or one.subject_counts.get("asset", 0) == len(files)
        told.append((one.event, files if whole else []))
    events = await told_again(database, told)
    return [replace(one, event=event) for one, event in zip(lines, events, strict=True)]


async def _subjects_read(
    database: Database, viewer: Viewer, events: dict[str, LedgerEvent]
) -> tuple[dict[str, LedgerEvent], dict[str, int]]:
    files: dict[str, int] = {}
    read: dict[str, LedgerEvent] = {}
    for key, one in events.items():
        if is_press(one):
            seen, total = await press_files(database, viewer, key)
            read[key] = replace(one, subjects=tuple(seen))
            if total == 1 and len(seen) == 1:
                read[key] = replace(read[key], count=None)
            else:
                files[key] = total
    named = await subjects_of(database, [key for key in events if key not in read])
    for key, one in events.items():
        read.setdefault(key, replace(one, subjects=tuple(named.get(key, ()))))
    return read, files


@dataclass(slots=True)
class _Held:
    objects: list[FoldedThing] = field(default_factory=list)
    subjects: list[tuple[int, str, Thing]] = field(default_factory=list)
    acts: int = 0
    untold: int = 0
    standing: int = 0
    objects_total: int | None = None
    counts: dict[str, int] | None = None
    first_files: list[Thing] = field(default_factory=list)

    def shaped(self) -> Press:
        counts = self.counts or dict(Counter(thing.kind for _at, _latest, thing in self.subjects))
        newest = sorted(self.subjects, key=lambda one: (one[0], one[1], one[2].kind, one[2].id))
        paged = counts.get("asset", 0) > FEED_FOLD_SHOWN
        taken: Counter[str] = Counter()
        subjects: list[Thing] = []
        for _at, _latest, thing in reversed(newest):
            if taken[thing.kind] < FEED_FOLD_SHOWN and not (paged and thing.kind == "asset"):
                taken[thing.kind] += 1
                subjects.append(thing)
        files = self.first_files or [one[2] for one in self.subjects if one[2].kind == "asset"]
        return Press(
            event=_NO_EVENT,
            objects=tuple(
                sorted(self.objects, key=lambda one: (-one.acts, one.kind, one.id))[
                    :FEED_FOLD_SHOWN
                ]
            ),
            subjects=tuple(subjects),
            untold=self.untold,
            standing=self.standing,
            objects_total=len(self.objects) if self.objects_total is None else self.objects_total,
            subject_counts=counts,
            first_files=tuple(sorted(files, key=lambda one: one.id)[:FEED_FOLD_SHOWN])
            if paged
            else (),
        )


_NO_EVENT = LedgerEvent(
    id="", at=0, verb=None, actor_kind=None, actor_id=None, user_id=None, object=None,
    count=None, queue="", payload="", title="", detail="", reversed_at=None,
)  # fmt: skip


async def _stored(
    database: Database,
    values: dict[str, object],
    spans: Sequence[list[object]],
    near: str | None = None,
) -> dict[str, _Held]:
    if not spans:
        return {}
    tops = {str(one[1]): str(one[0]) for one in spans}
    totals = await database.fetch_all(_STORED_TOTALS, {"presses": json.dumps(list(tops))})
    if not totals:
        return {}
    acts = sum(int(row["acts"]) for row in totals)
    presses = [str(row["press_id"]) for row in totals]
    taken = await withheld(database, values, presses, near, acts=acts)
    held: dict[str, _Held] = {}
    wanted: list[list[object]] = []
    objects: list[str] = []
    subjects: list[str] = []
    for row in totals:
        press = str(row["press_id"])
        less = taken.get(press, Withheld())
        counts = {str(kind): int(n) for kind, n in json.loads(str(row["kinds"])).items()}
        for (kind, _thing), left in less.subjects.items():
            if left is None:
                counts[kind] -= 1
        counts = {kind: n for kind, n in counts.items() if n > 0}
        held[press] = _Held(
            acts=int(row["acts"]) - less.acts,
            untold=int(row["untold"]) - less.untold,
            standing=int(row["standing"]) - less.standing,
            objects_total=int(row["objects"]) - sum(one is None for one in less.objects.values()),
            counts=counts,
        )
        paged = counts.get("asset", 0) > FEED_FOLD_SHOWN
        wanted += [[press, kind, int(paged and kind == "asset")] for kind in counts]
        objects += [f"{press} {kind} {thing}" for kind, thing in less.objects]
        subjects += [f"{press} {kind} {thing}" for kind, thing in less.subjects]
        _take_apart(held[press], less, paged=paged)
    found = await database.fetch_all(
        _STORED_THINGS,
        {
            "presses": json.dumps(list(held)),
            "kinds": json.dumps(wanted),
            "objects": json.dumps(objects),
            "subjects": json.dumps(subjects),
            "shown": FEED_FOLD_SHOWN,
            "hiding": None,
        },
    )
    for row in found:
        _take(held[str(row["press_id"])], row)
    return {tops[press]: parts for press, parts in held.items()}


def _left(totals: Row, less: Less) -> _Held:
    counts = {
        str(kind): left
        for kind, n in json.loads(str(totals["kinds"])).items()
        if (left := int(n) - less.gone[str(kind)]) > 0
    }
    return _Held(
        acts=int(totals["acts"]) - less.acts,
        untold=int(totals["untold"]) - less.untold,
        standing=int(totals["standing"]) - less.standing,
        objects_total=int(totals["objects"]) - less.objects_gone,
        counts=counts,
    )


def _listed(press: str, left: _Held, less: Less) -> Iterator[Listing]:
    for kind, n in (left.counts or {}).items():
        parts = {thing: one for (of, thing), one in less.subjects.items() if one and of == kind}
        yield Listing(press, kind, kind == "asset" and n > FEED_FOLD_SHOWN, parts)


async def _kept_lines(
    database: Database, values: dict[str, object], spans: Sequence[list[object]], near: str
) -> dict[str, _Held]:
    if not spans:
        return {}
    tops = {str(one[1]): str(one[0]) for one in spans}
    totals = await database.fetch_all(_STORED_TOTALS, {"presses": json.dumps(list(tops))})
    if not totals:
        return {}
    presses = [str(row["press_id"]) for row in totals]
    taken, others = await less_by_press(database, values, presses, near)
    acts = {str(row["press_id"]): int(row["acts"]) for row in totals}
    await settle_small(database, values["viewer"], others, taken, acts, FEED_FOLD_SHOWN)
    held: dict[str, _Held] = {}
    listings: dict[tuple[str, str], Listing] = {}
    for row in totals:
        press = str(row["press_id"])
        less = taken.get(press, Less())
        held[press] = _left(row, less)
        for listing in _listed(press, held[press], less):
            listings[press, listing.kind] = listing
    found = await database.fetch_all(
        _STORED_THINGS,
        {
            "presses": json.dumps(presses),
            "kinds": json.dumps(
                [[one.press, one.kind, int(one.by_id)] for one in listings.values()]
            ),
            "objects": json.dumps(
                [f"{p} {k} {i}" for p, one in taken.items() for k, i in one.objects]
            ),
            "subjects": json.dumps(
                [f"{p} {k} {i}" for p, one in taken.items() for k, i in one.subjects]
            ),
            "shown": FEED_FOLD_SHOWN,
            "hiding": values["viewer"],
        },
    )
    for row in found:
        _take(held[str(row["press_id"])], row)
        if row["part"]:
            newest = (int(row["at"]), str(row["latest"]), str(row["id"]))
            listings[str(row["press_id"]), str(row["kind"])].whole.append(newest)
    viewer = values["viewer"]
    await settle(database, viewer, others, list(listings.values()), FEED_FOLD_SHOWN)
    for listing in listings.values():
        for thing, one in listing.parts.items():
            if one.settled:
                _lists(held[listing.press], listing, Thing(listing.kind, thing, one.name), one)
    await _done_with(database, viewer, others, taken, held)
    return {tops[press]: parts for press, parts in held.items()}


async def _done_with(
    database: Database,
    viewer: object,
    others: str,
    taken: Mapping[str, Less],
    held: Mapping[str, _Held],
) -> None:
    done_with = [
        (press, key, one)
        for press, less in taken.items()
        for key, one in sorted(
            ((key, one) for key, one in less.objects.items() if one is not None),
            key=lambda each: (-each[1].acts, each[0]),
        )[:FEED_FOLD_SHOWN]
    ]
    await names_left(database, viewer, others, done_with)
    for press, (kind, thing), one in done_with:
        held[press].objects.append(FoldedThing(kind=kind, id=thing, name=one.name, acts=one.acts))


def _lists(parts: _Held, listing: Listing, thing: Thing, one: Part) -> None:
    if listing.by_id:
        parts.first_files.append(thing)
    else:
        parts.subjects.append((one.at, one.latest, thing))


def _take_apart(parts: _Held, less: Withheld, *, paged: bool) -> None:
    for (kind, thing), left in less.objects.items():
        if left is not None:
            parts.objects.append(FoldedThing(kind=kind, id=thing, name=left[1], acts=left[0]))
    for (kind, thing), told in less.subjects.items():
        if told is None:
            continue
        one = Thing(kind=kind, id=thing, name=told.name)
        if paged and kind == "asset":
            parts.first_files.append(one)
        else:
            parts.subjects.append((told.at, told.latest, one))


def _take(parts: _Held, row: Row) -> None:
    kind, thing = str(row["kind"]), str(row["id"])
    name = None if row["name"] is None else str(row["name"])
    if row["part"] == 0:
        acts = int(str(row["acts"]))
        parts.objects.append(FoldedThing(kind=kind, id=thing, name=name, acts=acts))
    elif row["part"] == 1:
        one = Thing(kind=kind, id=thing, name=name)
        parts.subjects.append((int(str(row["at"])), str(row["latest"]), one))
    else:
        parts.first_files.append(Thing(kind=kind, id=thing, name=name))


async def _held(
    database: Database, values: dict[str, object], spans: Sequence[list[object]]
) -> dict[str, _Held]:
    if not spans:
        return {}
    bound = {**values, "lines": json.dumps(spans)}
    held: dict[str, _Held] = {}
    for row in await database.fetch_all(_FOLDED_THINGS, bound):
        parts = held.setdefault(str(row["top"]), _Held())
        if row["part"]:
            parts.subjects.append(
                (
                    int(row["at"]),
                    str(row["latest"]),
                    Thing(
                        kind=str(row["kind"]),
                        id=str(row["id"]),
                        name=None if row["name"] is None else str(row["name"]),
                    ),
                )
            )
            continue
        parts.acts += int(row["acts"])
        parts.untold += int(row["untold"] or 0)
        parts.standing += int(row["standing"] or 0)
        if row["kind"] is not None and row["id"] is not None:
            parts.objects.append(
                FoldedThing(
                    kind=str(row["kind"]),
                    id=str(row["id"]),
                    name=None if row["name"] is None else str(row["name"]),
                    acts=int(row["acts"]),
                )
            )
    return held


async def _written_under(
    database: Database, viewer: Viewer, receipts: Sequence[str]
) -> dict[str, Press]:
    if not receipts:
        return {}
    values = _fold_values(viewer, None, None, False)
    found = [
        dict(row)
        for row in await database.fetch_all(_UNDER, {**values, "receipts": json.dumps(receipts)})
        if row["id"] is not None
    ]
    if not found:
        return {}
    wanted = sorted({str(row[end]) for row in found for end in ("id", "first")})
    statement, bound = in_clause(_EVENTS_BY_ID, wanted)
    ends = {
        one.id: one for one in (_event(row) for row in await database.fetch_all(statement, bound))
    }
    spans: list[list[object]] = [
        [str(row["id"]), row["press_id"], ends[str(row["first"])].at, str(row["first"]),
         ends[str(row["id"])].at]
        for row in found
    ]  # fmt: skip
    held: dict[str, _Held] = {}
    if viewer.is_admin:
        held = await _stored(database, values, spans)
    held |= await _held(database, values, [one for one in spans if one[0] not in held])
    return {
        str(row["receipt"]): replace(parts.shaped(), folded=max(parts.acts, 1))
        for row in found
        if (parts := held.get(str(row["id"]))) is not None
    }


async def acts_under(database: Database, viewer: Viewer, receipt_id: str) -> list[str]:
    rows = await database.fetch_all(_ACTS_UNDER, {**verdict_of(viewer), "receipt": receipt_id})
    return [str(row["id"]) for row in rows]


async def press_of(
    database: Database,
    viewer: Viewer,
    event_id: str,
    *,
    kind: str | None = None,
    verb: str | None = None,
    decisions: bool = False,
) -> list[tuple[str, str]]:
    rows = await database.fetch_all(
        _FOLDED_MEMBERS, {**_fold_values(viewer, kind, verb, decisions), "event": event_id}
    )
    acts = [(str(row["id"]), str(row["queue"])) for row in rows]
    return acts if any(one == event_id for one, _queue in acts) else []
