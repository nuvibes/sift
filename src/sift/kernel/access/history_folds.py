# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import replace
from typing import Any

from sift.kernel.access import sentences as say
from sift.kernel.access.history_line import (
    Actor,
    Detail,
    Event,
    FaceAnswer,
    KeptAnswer,
    Link,
    by_of,
    piece_of,
)
from sift.kernel.access.history_receipts import placed
from sift.kernel.access.sentences import SIFT, Line, Piece
from sift.kernel.access.sentences_things import counted
from sift.kernel.db import Database, Row
from sift.kernel.sql_splice import splice
from sift.kernel.vocabulary import (
    DISAGREEMENTS_QUEUE,
    KEPT_BY_THE_PRESS,
    LEDGER_QUEUE,
    OFF_FILES_QUEUE,
    VIA_DOWNLOAD,
)


def one_line_per_kept(events: Sequence[Event]) -> list[Event]:
    standing: dict[KeptAnswer, tuple[int, str]] = {}
    for at, one in enumerate(events):
        if one.reversed:
            continue
        for answer, how in one.kept:
            held = standing.get(answer)
            if held is None or (one.at or 0) >= (events[held[0]].at or 0):
                standing[answer] = (at, how)
    if not standing:
        return list(events)
    out = list(events)
    gone: set[int] = set()
    for at, one in enumerate(events):
        if one.kind != "kept_mine" or one.answer is None or one.answer not in standing:
            continue
        into, how = standing[one.answer]
        if how == KEPT_BY_THE_PRESS and out[into].stored_words:
            out[into] = replace(out[into], pieces=one.pieces)
        gone.add(at)
    return [one for at, one in enumerate(out) if at not in gone]


_FACE_ANSWER_KINDS = frozenset({"confirmed", "rejected"})


def one_line_per_face_answer(
    events: Sequence[Event], *, reword: Callable[[Event, int], Event] | None = None
) -> list[Event]:
    standing: Counter[FaceAnswer] = Counter()
    for one in events:
        if one.receipt is None or one.reversed:
            continue
        standing.update(one.faces)
    if not standing:
        return list(events)
    out: list[Event] = []
    for one in events:
        if one.receipt is not None or not one.faces or one.kind not in _FACE_ANSWER_KINDS:
            out.append(one)
            continue
        left = 0
        for face in one.faces:
            if standing[face] > 0:
                standing[face] -= 1
            else:
                left += 1
        if left == len(one.faces):
            out.append(one)
        elif left:
            out.append(reword(one, left) if reword is not None else one)
    return out


_FOLDS_INTO_A_DECISION = ("filed", "named", "tagged", "matched", "ruled_out")


_RECEIPT_OBJECT_OF_KIND: Mapping[str, str] = {
    "named": "person",
    "matched": "person",
    "tagged": "tag",
    "filed": "username",
}


def _receipt_of_object(rows: Sequence[Row]) -> dict[tuple[str, str], str]:
    found: dict[tuple[str, str], str] = {}
    for row in rows:
        if row["object_kind"] is None or row["object_id"] is None:
            continue
        found.setdefault((str(row["object_kind"]), str(row["object_id"])), str(row["id"]))
    return found


def _receipt_for(by_object: Mapping[tuple[str, str], str], kind: str, object_id: str) -> str | None:
    return by_object.get((_RECEIPT_OBJECT_OF_KIND[kind], object_id))


_TAKEN_SQL = """WITH taken(asset_id, object_id, receipt) AS MATERIALIZED (
  SELECT rs.subject_id, d.object_id, d.id
    FROM json_each(:drawn) j
    JOIN workbench_decisions d ON d.id = j.value
    JOIN workbench_decision_subjects rs ON rs.decision_id = d.id AND rs.kind = 'asset'
   WHERE d.object_kind = '{{KIND}}' AND d.queue <> :ledger AND d.reversed_at IS NULL
     AND d.id = (SELECT r.id FROM workbench_decision_subjects oldest
                   JOIN workbench_decisions r ON r.id = oldest.decision_id
                  WHERE oldest.kind = 'asset' AND oldest.subject_id = rs.subject_id
                    AND r.queue <> :ledger AND r.reversed_at IS NULL
                    AND +r.object_kind = '{{KIND}}' AND +r.object_id = d.object_id
                  ORDER BY r.decided_at ASC, r.id ASC LIMIT 1)
)"""
TAKEN_BY_A_NAMING = splice(_TAKEN_SQL, KIND="person")
TAKEN_BY_A_TAGGING = splice(_TAKEN_SQL, KIND="tag")
TAKEN_BY_A_FILING = splice(_TAKEN_SQL, KIND="username")
NOTHING_TAKEN = ""

RECEIPT_OF_A_NAMING = (
    "(SELECT t.receipt FROM taken t"
    " WHERE t.asset_id = link.asset_id AND t.object_id = link.person_id)"
)
RECEIPT_OF_A_TAGGING = (
    "(SELECT t.receipt FROM taken t WHERE t.asset_id = link.asset_id AND t.object_id = link.tag_id)"
)
RECEIPT_OF_A_FILING = (
    "(SELECT t.receipt FROM taken t"
    " WHERE t.asset_id = link.asset_id AND t.object_id = link.username_id)"
)

NO_RECEIPT = "NULL"

# quirk: SQLite honours CROSS JOIN as an order to walk the left table first
TAKEN_BY_A_REMOVAL = """WITH removal(id, at) AS MATERIALIZED (
  SELECT d.id, CASE WHEN json_valid(d.payload) THEN json_extract(d.payload, '$.at') END
    FROM json_each(:drawn) j
   CROSS JOIN workbench_decisions d ON d.id = j.value
   WHERE d.queue IN (:off_files, :disagreements) AND d.reversed_at IS NULL
), taken(asset_id, at, receipt) AS MATERIALIZED (
  SELECT rs.subject_id, r.at, r.id
    FROM removal r
   CROSS JOIN workbench_decision_subjects rs ON rs.decision_id = r.id AND rs.kind = 'asset'
)"""
RECEIPT_OF_A_REFUSAL = (
    "(SELECT t.receipt FROM taken t"
    " WHERE t.asset_id = link.asset_id AND t.at = link.refused_at LIMIT 1)"
)

_RECEIPTS_ON_A_FILE = """
SELECT d.id AS id, d.object_kind AS object_kind, d.object_id AS object_id
  FROM workbench_decision_subjects s
  JOIN workbench_decisions d ON d.id = s.decision_id
 WHERE s.kind = 'asset' AND s.subject_id = :subject AND d.queue <> :ledger
   AND d.reversed_at IS NULL AND d.object_kind IS NOT NULL
 ORDER BY d.decided_at ASC, d.id ASC
"""


async def receipts_on_a_file(database: Database, asset_id: str) -> dict[tuple[str, str], str]:
    rows = await database.fetch_all(
        _RECEIPTS_ON_A_FILE, {"subject": asset_id, "ledger": LEDGER_QUEUE}
    )
    return _receipt_of_object(rows)


REMOVAL_QUEUES = {"off_files": OFF_FILES_QUEUE, "disagreements": DISAGREEMENTS_QUEUE}

_REMOVALS_ON_A_FILE = """
SELECT d.id AS id, who.subject_id AS person_id,
       CASE WHEN json_valid(d.payload) THEN json_extract(d.payload, '$.at') END AS at
  FROM workbench_decision_subjects s
  CROSS JOIN workbench_decisions d ON d.id = s.decision_id
  CROSS JOIN workbench_decision_subjects who ON who.decision_id = d.id AND who.kind = 'person'
 WHERE s.kind = 'asset' AND s.subject_id = :subject
   AND d.queue IN (:off_files, :disagreements)
   AND d.reversed_at IS NULL
"""


async def removals_on_a_file(database: Database, asset_id: str) -> dict[tuple[str, int], str]:
    rows = await database.fetch_all(_REMOVALS_ON_A_FILE, {"subject": asset_id, **REMOVAL_QUEUES})
    return {
        (str(row["person_id"]), int(row["at"])): str(row["id"])
        for row in rows
        if row["at"] is not None
    }


def drawn_receipts(events: Sequence[Event]) -> set[str | None]:
    return {one.receipt for one in events if one.kind == "decided"}


def drawn_bound(drawn: Collection[str | None]) -> str:
    return json.dumps(sorted(one for one in drawn if one is not None))


Counted = Mapping[str, Any]


def counted_apart_from_receipts(
    rows: Sequence[Row], drawn: Collection[str | None]
) -> list[Counted]:
    groups: dict[tuple[object, object, object], dict[str, Any]] = {}
    for row in rows:
        receipt = row["receipt"]
        if receipt is not None and str(receipt) in drawn:
            continue
        key = (row["source"], row["box"], row["day"])
        at = None if row["at"] is None else int(row["at"])
        one = groups.get(key)
        if one is None:
            groups[key] = {
                "source": row["source"],
                "box": row["box"],
                "day": row["day"],
                "files": int(row["files"]),
                "one_file": row["one_file"],
                "at": at,
            }
            continue
        one["files"] += int(row["files"])
        if at is not None and (one["at"] is None or at > one["at"]):
            one["at"] = at
    return list(groups.values())


def _merged(decision: Event, absorbed: Event) -> Event:
    if absorbed.kind == "ruled_out":
        return decision
    return replace(
        decision,
        via=decision.via or absorbed.via,
        pieces=_the_carry(decision, absorbed) if absorbed.source == "copy" else absorbed.pieces,
    )


def _the_carry(decision: Event, absorbed: Event) -> Line:
    line = decision.pieces
    for link in absorbed.links:
        if link.kind != "asset":
            line = placed(line, link)
    return line


def _one_line_per_act(events: Sequence[Event]) -> list[Event]:
    folded = list(events)
    receipts = {one.receipt: at for at, one in enumerate(folded) if one.kind == "decided"}
    absorbed: set[int] = set()
    for position, event in enumerate(folded):
        if event.kind not in _FOLDS_INTO_A_DECISION or event.receipt is None:
            continue
        into = receipts.get(event.receipt)
        if into is None:
            continue
        folded[into] = _merged(folded[into], event)
        absorbed.add(position)
    return [one for position, one in enumerate(folded) if position not in absorbed]


_FACE_ACTS_THAT_NAME = ("confirmed", "matched")


def _one_line_per_face_act(events: Sequence[Event]) -> list[Event]:
    answered = {
        link.id
        for one in events
        if one.kind in _FACE_ACTS_THAT_NAME
        for link in one.links
        if link.kind == "person"
    }
    if not answered:
        return list(events)
    return [
        one
        for one in events
        if not (
            one.kind == "named"
            and one.source is None
            and any(link.kind == "person" and link.id in answered for link in one.links)
        )
    ]


_FOLDS_BY_SOURCE = ("named", "tagged")


def _one_press(members: Sequence[Event], line: Line, kind: str, words: str) -> Event:
    first = members[0]
    if len(members) == 1:
        return replace(first, pieces=line)
    times = [one.at for one in members if one.at is not None]
    links = tuple(link for one in members for link in one.links if link.kind != "asset")
    return replace(
        first,
        at=max(times) if times else None,
        pieces=line,
        detail=(Detail(kind=kind, words=words, links=links),) if links else (),
    )


_BOX_WROTE: tuple[tuple[str, str, Callable[[int], str]], ...] = (
    ("named", "person", say.people),
    ("filed", "site", lambda count: counted("site", count)),
    ("tagged", "tag", say.tags),
)


def _by_the_box(box: Event, taken: Sequence[Event], file: Piece) -> Event:
    parts: list[Line | str] = []
    groups: list[Detail] = []
    for act, kind, several in _BOX_WROTE:
        members = [one for one in taken if one.kind == act]
        if not members:
            continue
        words = several(len(members))
        links = tuple(link for one in members for link in one.links if link.kind != "asset")
        named = next((one for one in links if one.kind == kind), links[0] if links else None)
        only = named is not None and len(members) == 1
        parts.append(say.with_its_kind(named.kind, piece_of(named)) if named and only else words)
        if links:
            groups.append(Detail(kind=kind, words=words, links=links))
    parts.extend(box.wrote)
    return replace(
        box,
        pieces=say.recognized(str(box.actor_name), box.by_hand, parts, file=file, grade=box.grade),
        detail=box.detail + tuple(groups),
    )


def _one_line_per_download(events: Sequence[Event]) -> list[Event]:
    if not any(one.kind == "downloaded" for one in events):
        return list(events)
    arrived = any(one.kind == "downloaded" and one.landed for one in events)
    return [
        one
        for one in events
        if not (one.kind == "filed" and one.source == VIA_DOWNLOAD)
        and not (arrived and one.kind == "added")
    ]


EPISODE_GAP = 600


def episodes(moments: Sequence[int | None]) -> list[list[int]]:
    order = sorted(range(len(moments)), key=lambda at: (moments[at] is not None, moments[at] or 0))
    runs: list[list[int]] = []
    last: int | None = None
    for position in order:
        moment = moments[position]
        opens = (
            not runs
            or (moment is None) != (last is None)
            or (moment is not None and last is not None and moment - last > EPISODE_GAP)
        )
        if opens:
            runs.append([])
        runs[-1].append(position)
        last = moment
    return runs


def _one_processed_line(events: Sequence[Event], file: Piece) -> list[Event]:
    routine = [one for one in events if one.routine]
    kept = [one for one in events if not one.routine]
    for run in episodes([one.at for one in routine]):
        steps = [routine[position] for position in run]
        if len(steps) < 2:
            kept.extend(steps)
            continue
        links = tuple(Link(kind="step", id=str(at), name=one.what) for at, one in enumerate(steps))
        kept.append(
            Event(
                at=steps[0].at,
                actor=Actor.SIFT,
                actor_name=SIFT,
                kind="ready",
                pieces=say.processed(file),
                detail=(Detail(kind="step", words=say.processed_steps(len(links)), links=links),),
            )
        )
    return kept


def _group_of(event: Event) -> tuple[str, str, str]:
    box = (event.actor_name or "") if event.via == "stash" else ""
    return event.kind, event.source or "", box


def _taken_by_boxes(events: Sequence[Event]) -> dict[int, list[Event]]:
    boxes = [one for one in events if one.kind == "enriched"]
    by_name = {one.actor_name: one for one in boxes if one.actor_name}

    def box_for(event: Event) -> Event | None:
        if event.via != "stash":
            return None
        if event.actor_name:
            return by_name.get(event.actor_name)
        return boxes[0] if len(boxes) == 1 else None

    taken: dict[int, list[Event]] = {}
    for event in events:
        if event.kind in _FOLDS_BY_SOURCE and (box := box_for(event)) is not None:
            taken.setdefault(id(box), []).append(event)
    for one in events:
        if one.kind == "filed" and (box := box_for(one)) is not None:
            taken.setdefault(id(box), []).append(one)
    return taken


def _said_by(events: Sequence[Event], file: Piece) -> list[Event]:
    taken = _taken_by_boxes(events)
    gone = {id(one) for absorbed in taken.values() for one in absorbed}
    groups: dict[tuple[str, str, str], list[Event]] = {}
    for event in events:
        if event.kind in _FOLDS_BY_SOURCE and id(event) not in gone:
            groups.setdefault(_group_of(event), []).append(event)

    written: dict[tuple[str, str, str], Event] = {}
    for (kind, source, _box), members in groups.items():
        first = members[0]
        by = by_of(first.actor, first.actor_name)
        naming = kind == "named"
        wanted = "person" if naming else "tag"
        things = [piece_of(link) for one in members for link in one.links if link.kind == wanted]
        places = [[link for link in one.links if link.kind == "folder"] for one in members]
        shared = {(place[0].id, place[0].name) for place in places if len(place) == 1}
        folder = (
            piece_of(places[0][0])
            if naming and len(shared) == 1 and all(len(place) == 1 for place in places)
            else None
        )
        words = say.people(len(things)) if naming else say.tags(len(things))
        who: Line | str = (things[0],) if len(things) == 1 else words
        line = (
            say.named_sentence(by, source or None, who, file, len(things), folder)
            if naming
            else say.tagged_sentence(by, source or None, who, file, len(things))
        )
        written[(kind, source, _box)] = _one_press(
            members, line, "person" if naming else "tag", words
        )

    kept: list[Event] = []
    for event in events:
        if id(event) in gone:
            continue
        if event.kind == "enriched" and id(event) in taken:
            kept.append(_by_the_box(event, taken[id(event)], file))
            continue
        if event.kind not in _FOLDS_BY_SOURCE:
            kept.append(event)
            continue
        key = _group_of(event)
        one_line = written.pop(key, None)
        if one_line is not None:
            kept.append(one_line)
    return kept
