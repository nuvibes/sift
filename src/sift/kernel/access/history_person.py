# SPDX-License-Identifier: AGPL-3.0-or-later
"""What happened to one person, in order, counted per source and day rather than listed per file."""

from __future__ import annotations

import json
from collections.abc import Collection, Sequence
from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING

from sift.kernel.access import sentences as say
from sift.kernel.access.history import (
    EVERY_LINE,
    Actor,
    Event,
    FaceAnswer,
    _decision_events,
    _names_of,
    _via_of_source,
    _Who,
    actor_of_source,
    by_of,
    files_of_decisions,
    files_of_filing,
    kept_events,
    ledger_events,
    one_line_per_face_answer,
    one_line_per_kept,
    ordered,
    recognized_lines,
    runs_not_drawn,
    stash_box_tables_in,
)
from sift.kernel.access.history_actors import made_by

# Reached past the underscore so a person's thread and a file's say one act the same way.
from sift.kernel.access.history_boxes import linked_line
from sift.kernel.access.history_entity import NAMES_A_FILE
from sift.kernel.access.history_events import NOTHING_HIDDEN, verdict_of
from sift.kernel.access.history_folds import (
    NO_RECEIPT,
    NOTHING_TAKEN,
    RECEIPT_OF_A_NAMING,
    RECEIPT_OF_A_REFUSAL,
    REMOVAL_QUEUES,
    TAKEN_BY_A_NAMING,
    TAKEN_BY_A_REMOVAL,
    counted_apart_from_receipts,
    drawn_bound,
    drawn_receipts,
)
from sift.kernel.access.history_hands import linked_by_hand
from sift.kernel.access.history_receipts import faces_beside, files_counted, the_one_files
from sift.kernel.access.history_runs import run_lines
from sift.kernel.access.history_sources import _folders_seen
from sift.kernel.access.history_unshown import unshown_said
from sift.kernel.access.repository import Repository
from sift.kernel.access.sentences import (
    FACES_CONFIRMED,
    SIFT,
    VANTAGE_PERSON,
    Line,
    Piece,
    counted_faces,
    faces_of_person,
    files,
)
from sift.kernel.access.viewer import Viewer
from sift.kernel.access.visibility_verdict import FILE_SEEN_BY_VIEWER, seen_by
from sift.kernel.access.worded import decided_said, lines_under
from sift.kernel.db import Database, Row
from sift.kernel.sql_splice import splice
from sift.kernel.vocabulary import FACE_SAID_NO, FACE_SAID_YES
from sift.kernel.where import folder_said

if TYPE_CHECKING:  # pragma: no cover (the registry type, for the annotation only)
    from sift.kernel.workbench import Workbench

#: The tables a feature owns, absent in a process that never imported its slice.
_FEATURE_TABLES = (
    "face_confirmations",
    "folder_people",
    "face_references",
    "stash_box_kept",
    "face_rejections",
    "person_stash_box_links",
    "stash_boxes",
    "workbench_decisions",
    "workbench_decision_subjects",
)

_TABLES = "SELECT name FROM sqlite_master WHERE type = 'table'"

_PERSON = (
    "SELECT name, created_at, created_by_kind, created_by_via, created_by_user_id,"
    " created_by_box_id"
    " FROM people WHERE id = ?"
)

#: The face tables keep milliseconds, so their moment is divided down to seconds first.

#: Every file this person was put on, by source, box and day, counting only files this viewer may be
#: shown.
# Each group carries its receipt (`history_folds.RECEIPT_OF_A_NAMING`) so a card on this page
# absorbs its own namings, grouped over a derived row as that constant says.
_NAMED_SQL = """{{TAKEN}}
SELECT source, box, day, receipt, COUNT(*) AS files, MAX(decided_at) AS at,
       MIN(asset_id) AS one_file FROM (
SELECT link.source AS source,
       CASE WHEN link.source = 'stash_box' THEN (
         CASE WHEN link.box_id IS NOT NULL THEN (
           SELECT b.name FROM stash_boxes b WHERE b.id = link.box_id
         ) ELSE (
           SELECT CASE WHEN COUNT(*) = 1 THEN MIN(b.name) END
             FROM asset_stash_box_matches m
             JOIN stash_boxes b ON b.id = m.box_id
            WHERE m.asset_id = link.asset_id AND m.state = 'applied'
         ) END
       ) END AS box,
       unixepoch(link.decided_at, 'unixepoch', 'localtime') / 86400 AS day,
       {{RECEIPT}} AS receipt,
       link.decided_at AS decided_at,
       link.asset_id AS asset_id
  FROM asset_people link
 WHERE link.person_id = :person AND {{SEEN}}
)
 GROUP BY source, box, day, receipt
"""
_NAMED = splice(
    _NAMED_SQL, SEEN=FILE_SEEN_BY_VIEWER, RECEIPT=RECEIPT_OF_A_NAMING, TAKEN=TAKEN_BY_A_NAMING
)
_NAMED_NO_LEDGER = splice(
    _NAMED_SQL, SEEN=FILE_SEEN_BY_VIEWER, RECEIPT=NO_RECEIPT, TAKEN=NOTHING_TAKEN
)

#: The same without the stash-box tables; two fixed statements, since query text is never built.
_NAMED_NO_BOX_SQL = """{{TAKEN}}
SELECT source, box, day, receipt, COUNT(*) AS files, MAX(decided_at) AS at,
       MIN(asset_id) AS one_file FROM (
SELECT link.source AS source,
       NULL AS box,
       unixepoch(link.decided_at, 'unixepoch', 'localtime') / 86400 AS day,
       {{RECEIPT}} AS receipt,
       link.decided_at AS decided_at,
       link.asset_id AS asset_id
  FROM asset_people link
 WHERE link.person_id = :person AND {{SEEN}}
)
 GROUP BY source, box, day, receipt
"""
_NAMED_NO_BOX = splice(
    _NAMED_NO_BOX_SQL,
    SEEN=FILE_SEEN_BY_VIEWER,
    RECEIPT=RECEIPT_OF_A_NAMING,
    TAKEN=TAKEN_BY_A_NAMING,
)
_NAMED_NO_BOX_NO_LEDGER = splice(
    _NAMED_NO_BOX_SQL, SEEN=FILE_SEEN_BY_VIEWER, RECEIPT=NO_RECEIPT, TAKEN=NOTHING_TAKEN
)

_CONFIRMED = splice(
    """
SELECT unixepoch(link.created_at / 1000, 'unixepoch', 'localtime') / 86400 AS day,
       COUNT(*) AS faces,
       MAX(link.created_at) / 1000 AS at,
       GROUP_CONCAT(link.asset_id) AS assets
  FROM face_confirmations link
 WHERE link.person_id = :person AND {{SEEN}}
 GROUP BY day
""",
    SEEN=FILE_SEEN_BY_VIEWER,
)

_REJECTED = splice(
    """
SELECT unixepoch(r.created_at / 1000, 'unixepoch', 'localtime') / 86400 AS day,
       COUNT(*) AS faces,
       MAX(r.created_at) / 1000 AS at,
       GROUP_CONCAT(link.asset_id) AS assets
  FROM face_rejections r
  JOIN face_tracks link ON link.id = r.track_id
 WHERE r.person_id = :person AND {{SEEN}}
 GROUP BY day
""",
    SEEN=FILE_SEEN_BY_VIEWER,
)

#: A stash-box that knows this person, and what its last ask filled in; a subquery so one box is one
#: line.
_LINKED = """
SELECT b.name AS box, l.box_id AS box_id, l.fetched_at AS at,
       (SELECT r.automatic FROM enrichment_runs r
         WHERE r.subject = 'person' AND r.local_id = l.person_id AND r.box_id = l.box_id
         ORDER BY r.at DESC, r.id DESC LIMIT 1) AS automatic,
       (SELECT r.at FROM enrichment_runs r
         WHERE r.subject = 'person' AND r.local_id = l.person_id AND r.box_id = l.box_id
         ORDER BY r.at DESC, r.id DESC LIMIT 1) AS run_at,
       (SELECT r.applied FROM enrichment_runs r
         WHERE r.subject = 'person' AND r.local_id = l.person_id AND r.box_id = l.box_id
         ORDER BY r.at DESC, r.id DESC LIMIT 1) AS applied
  FROM person_stash_box_links l
  JOIN stash_boxes b ON b.id = l.box_id
 WHERE l.person_id = ?
"""

#: Every bulk judgement that named this person, newest first, never an event (`LEDGER_QUEUE`).
_JUDGED = """
SELECT d.id AS id
  FROM workbench_decision_subjects s
  JOIN workbench_decisions d ON d.id = s.decision_id
 WHERE s.kind = 'person' AND s.subject_id = :subject AND d.queue <> :ledger
 ORDER BY d.decided_at DESC, d.id DESC
"""

#: Those of `:among`, newest first, whose every file is one this viewer may be shown, since the
#: stored title's count cannot be scoped.
_DECIDED = splice(
    """
SELECT d.id AS id, d.title AS title, d.queue AS queue, d.user_id AS user_id,
       d.actor_kind AS actor_kind, d.actor_id AS actor_id,
       d.decided_at AS decided_at, d.reversed_at AS reversed_at, d.verb AS verb,
       d.object_kind AS object_kind, d.object_id AS object_id, d.payload AS payload,
       d.detail AS detail
  FROM json_each(:among) listed CROSS JOIN workbench_decisions d ON d.id = listed.value
 WHERE 1 = 1
{{NAMES_A_FILE}}
{{NOTHING_HIDDEN}}
 ORDER BY d.decided_at DESC, d.id DESC LIMIT :kept
""",
    NAMES_A_FILE=NAMES_A_FILE,
    NOTHING_HIDDEN=NOTHING_HIDDEN,
)


_FOLDERS_NAMED = """
SELECT f.id AS id, f.root_id AS root_id, f.rel_path AS path, f.name AS name
  FROM folder_people fp
  JOIN folders f ON f.id = fp.folder_id
 WHERE fp.person_id = ?
 ORDER BY f.rel_path
"""

#: In milliseconds, as `faces.store.now_ms` stamps it.
_TAUGHT = splice(
    """
SELECT unixepoch(link.created_at / 1000, 'unixepoch', 'localtime') / 86400 AS day,
       COUNT(*) AS faces,
       MAX(link.created_at) / 1000 AS at
  FROM face_references link
 WHERE link.person_id = :person AND link.origin != 'seed' AND (link.asset_id IS NULL OR {{SEEN}})
 GROUP BY day
""",
    SEEN=FILE_SEEN_BY_VIEWER,
)

#: Each refusal a drawn receipt tells carries that receipt, as `_NAMED_SQL` does.
_RULED_OUT_SQL = """{{TAKEN}}
SELECT NULL AS source, NULL AS box, day, receipt, COUNT(*) AS files,
       MIN(asset_id) AS one_file, MAX(refused_at) AS at FROM (
SELECT unixepoch(link.refused_at, 'unixepoch', 'localtime') / 86400 AS day,
       {{RECEIPT}} AS receipt,
       link.refused_at AS refused_at,
       link.asset_id AS asset_id
  FROM asset_person_refusals link
 WHERE link.person_id = :person AND {{SEEN}}
)
 GROUP BY day, receipt
"""
_RULED_OUT = splice(
    _RULED_OUT_SQL,
    SEEN=FILE_SEEN_BY_VIEWER,
    RECEIPT=RECEIPT_OF_A_REFUSAL,
    TAKEN=TAKEN_BY_A_REMOVAL,
)
_RULED_OUT_NO_LEDGER = splice(
    _RULED_OUT_SQL, SEEN=FILE_SEEN_BY_VIEWER, RECEIPT=NO_RECEIPT, TAKEN=NOTHING_TAKEN
)


async def history_of_person(
    database: Database,
    viewer: Viewer,
    person_id: str,
    *,
    limit: int = EVERY_LINE,
    final_queues: Sequence[str] = (),
    bench: Workbench | None = None,
    access: Repository | None = None,
) -> list[Event]:
    """Everything that happened to one person, oldest first, the newest `limit` kept."""
    kept = max(1, limit)
    present = {str(row["name"]) for row in await database.fetch_all(_TABLES)}
    here = {name for name in _FEATURE_TABLES if name in present}

    person = await database.fetch_one(_PERSON, (person_id,))
    if person is None:
        return []

    recorded = {"workbench_decisions", "workbench_decision_subjects"} <= here
    # One run's matches on many files are one line (`history_runs`), never a line a file.
    reader = None if bench is None else bench.person_runs
    runs = await reader.of_person(database, viewer, person_id) if recorded and reader else []
    folded = {one for run in runs for one in run.ids}
    decided = (
        await _newest_decided(database, viewer, person_id, kept=kept, apart=folded)
        if recorded
        else []
    )
    who = _Who(
        viewer=viewer,
        names=await _names_of(
            database, [str(row["user_id"]) for row in decided if row["user_id"] is not None]
        ),
    )
    own = say.thing("person", person_id, str(person["name"]))
    events = [await _person_added(database, viewer, own, person, here)]
    cards = await _person_decisions(
        database, viewer, own, decided, who, final_queues=final_queues, bench=bench
    )
    events.extend(cards)
    events.extend(
        await run_lines(database, viewer, runs, own, final=frozenset(final_queues), bench=bench)
    )
    drawn = drawn_receipts(cards) | folded
    seen = {**seen_by(viewer), "person": person_id}
    events.extend(await _person_named_events(database, viewer, access, own, present, seen, drawn))
    events.extend(await _person_face_answers(database, own, here, seen))
    # Held until the ledger is read: a box it draws press by press loses its latest-run line.
    linked: list[Event] = []
    if {"person_stash_box_links", "stash_boxes"} <= here:
        for row in await database.fetch_all(_LINKED, (person_id,)):
            linked.append(await linked_line(database, own, row, viewer))
    events.extend(await _person_runs(database, own, here, seen, drawn))
    ledger = await _person_ledger(database, viewer, own, kept=kept, box_said=bool(linked))
    events.extend(runs_not_drawn(linked, ledger))
    events.extend(ledger)
    events = one_line_per_kept(events)
    events = one_line_per_face_answer(events, reword=partial(_faces_left, own))

    return await unshown_said(database, access, viewer, ordered(events)[-kept:], own=own)


async def _newest_decided(
    database: Database, viewer: Viewer, person_id: str, *, kept: int, apart: Collection[str] = ()
) -> list[Row]:
    """The newest `kept` judgements of the person this viewer may be told, oldest first. An older
    one could not be drawn, so no line is folded into it, and none is asked who may see it."""
    from sift.kernel.vocabulary import LEDGER_QUEUE

    named = await database.fetch_all(_JUDGED, {"subject": person_id, "ledger": LEDGER_QUEUE})
    ids = [one for one in (str(row["id"]) for row in named) if one not in apart]
    found: list[Row] = []
    start, stretch = 0, kept
    while start < len(ids) and len(found) < kept:
        among = json.dumps(ids[start : start + stretch])
        asked = {**verdict_of(viewer), "among": among, "kept": kept - len(found)}
        found.extend(await database.fetch_all(_DECIDED, asked))
        # Twice as many each time, so a viewer told of few is asked in few reads.
        start, stretch = start + stretch, stretch * 2
    return found[::-1]


async def _person_added(
    database: Database, viewer: Viewer, own: Piece, person: Row, here: set[str]
) -> Event:
    """The line the person arrived with: who made the person, where the row records it."""
    actor, name = await made_by(database, viewer, person, boxes="stash_boxes" in here)
    return Event(
        at=int(person["created_at"]),
        actor=actor,
        actor_name=name,
        kind="added",
        pieces=say.person_added(by_of(actor, name), own, person["created_by_via"]),
    )


async def _person_decisions(
    database: Database,
    viewer: Viewer,
    own: Piece,
    decided: list[Row],
    who: _Who,
    *,
    final_queues: Sequence[str],
    bench: Workbench | None,
) -> list[Event]:
    """Every decision naming the person, worded the one way the feed words it."""
    decided_files = await files_of_decisions(database, decided)
    said = await decided_said(database, bench, viewer, decided, own=own)
    worded = {key: line.pieces for key, line in said.items()}
    recognized = await recognized_lines(database, decided, decided_files, own=own)
    cards = _decision_events(
        decided,
        who,
        final=frozenset(final_queues),
        bench=bench,
        files=decided_files,
        lines={**worded, **recognized},
        under=lines_under(said),
        beside=await faces_beside(database, decided),
    )
    return cards


async def _person_named_events(
    database: Database,
    viewer: Viewer,
    access: Repository | None,
    own: Piece,
    present: set[str],
    seen: dict[str, object],
    drawn: Collection[str | None],
) -> list[Event]:
    """A line per source that named the person on files, each count a link to those files."""
    from sift.kernel.vocabulary import LEDGER_QUEUE

    events: list[Event] = []
    person_id = own.id or ""
    answered = (
        await database.fetch_all(_FOLDERS_NAMED, (person_id,))
        if {"folder_people", "folders"} <= present
        else []
    )
    folders = await _folders_told(access, viewer, answered)
    receipts_here = {"workbench_decisions", "workbench_decision_subjects"} <= present
    if stash_box_tables_in(present):
        naming = _NAMED if receipts_here else _NAMED_NO_LEDGER
    else:
        naming = _NAMED_NO_BOX if receipts_here else _NAMED_NO_BOX_NO_LEDGER
    groups = counted_apart_from_receipts(
        await database.fetch_all(
            naming, {**seen, "ledger": LEDGER_QUEUE, "drawn": drawn_bound(drawn)}
        ),
        drawn,
    )
    called = await the_one_files(database, groups)
    by_hand = await linked_by_hand(database, viewer, own, groups, recorded=receipts_here)
    for group in groups:
        source = None if group["source"] is None else str(group["source"])
        count = int(group["files"])
        box = None if group["box"] is None else str(group["box"])
        actor, actor_name = by_hand.of(group) or actor_of_source(source, box)
        counted = files_counted(
            group,
            called,
            say.thing(
                "files", person_id, files(count), href=files_of_filing("named", person_id, group)
            ),
        )
        line: Line = say.named_on(
            say.by_word(actor.value, actor_name),
            source,
            counted,
            folders,
            whom=own,
        )
        events.append(
            Event(
                at=None if group["at"] is None else int(group["at"]),
                actor=actor,
                actor_name=actor_name,
                kind="named",
                pieces=line,
                via=_via_of_source(source),
            )
        )
    return events


async def _person_face_answers(
    database: Database, own: Piece, here: set[str], seen: dict[str, object]
) -> list[Event]:
    """Each day's Yes and No on the person's faces."""
    events: list[Event] = []
    person_id = own.id or ""
    if "face_confirmations" in here:
        for row in await database.fetch_all(_CONFIRMED, seen):
            events.append(
                Event(
                    at=int(row["at"]),
                    actor=Actor.SOMEBODY,
                    actor_name=None,
                    kind="confirmed",
                    pieces=_faces_agreed(own, int(row["faces"])),
                    faces=_faces_of(person_id, row["assets"], FACE_SAID_YES),
                )
            )
    if "face_rejections" in here:
        for row in await database.fetch_all(_REJECTED, seen):
            events.append(
                Event(
                    at=int(row["at"]),
                    actor=Actor.SOMEBODY,
                    actor_name=None,
                    kind="rejected",
                    # No link: a refusal takes the name off the face, so there is nowhere to go.
                    pieces=say.faces_refused(int(row["faces"]), own),
                    faces=_faces_of(person_id, row["assets"], FACE_SAID_NO),
                )
            )
    return events


async def _person_runs(
    database: Database,
    own: Piece,
    here: set[str],
    seen: dict[str, object],
    drawn: Collection[str | None],
) -> list[Event]:
    """What a stash-box kept, the faces Sift was taught from, and the files ruled out that no
    card on the page tells."""
    events: list[Event] = []
    if {"stash_box_kept", "stash_boxes"} <= here:
        events.extend(await kept_events(database, own))
    if "face_references" in here:
        for row in await database.fetch_all(_TAUGHT, seen):
            events.append(
                Event(
                    at=int(row["at"]),
                    actor=Actor.SIFT,
                    actor_name=SIFT,
                    kind="taught",
                    pieces=say.taught_by(int(row["faces"]), own),
                    via="faces",
                )
            )
    receipts_here = {"workbench_decisions", "workbench_decision_subjects"} <= here
    ruled_out = counted_apart_from_receipts(
        await database.fetch_all(
            _RULED_OUT if receipts_here else _RULED_OUT_NO_LEDGER,
            {**seen, **REMOVAL_QUEUES, "drawn": drawn_bound(drawn)},
        ),
        drawn,
    )
    called = await the_one_files(database, ruled_out)
    for one in ruled_out:
        events.append(
            Event(
                at=int(one["at"]),
                actor=Actor.SOMEBODY,
                actor_name=None,
                kind="ruled_out",
                pieces=say.ruled_out_of(
                    files_counted(one, called, say.Piece(files(int(one["files"])))), own
                ),
            )
        )
    return events


async def _person_ledger(
    database: Database, viewer: Viewer, own: Piece, *, kept: int, box_said: bool
) -> list[Event]:
    """The ledger's acts on the person: a rename, an edit, a share taken back."""
    return await ledger_events(
        database,
        viewer,
        here=VANTAGE_PERSON,
        kind="person",
        subject_id=own.id or "",
        grants_as=None,
        limit=kept,
        box_said=box_said,
        name_now=own.text,
        own=own,
    )


async def _folders_told(
    access: Repository | None, viewer: Viewer, answered: Sequence[Row]
) -> list[Piece]:
    """The folders answered as a person that this reader may be told, in one read."""
    if access is None or not answered:
        return []
    places = [(str(row["root_id"]), str(row["path"])) for row in answered]
    seen = await _folders_seen(access, viewer, places)
    return [
        say.folder_named(str(row["id"]), path or str(row["name"]))
        for row, (root, path) in zip(answered, places, strict=True)
        if folder_said(path, seen=seen.get(root, frozenset())) == path
    ]


def _faces_agreed(own: Piece, faces: int) -> Line:
    """The confirmed line's words for a count: the way to exactly the faces it counts."""
    person_id = own.id or ""
    return say.faces_agreed(
        say.thing(
            "faces",
            person_id,
            counted_faces(faces),
            href=faces_of_person(person_id, FACES_CONFIRMED),
        ),
        faces,
        own,
    )


def _faces_of(person_id: str, assets: object, how: str) -> tuple[FaceAnswer, ...]:
    """The faces a day's line counts, one `FaceAnswer` per face, off the files the SQL listed."""
    listed = str(assets).split(",") if assets else []
    return tuple((person_id, asset_id, how) for asset_id in listed if asset_id)


def _faces_left(own: Piece, event: Event, left: int) -> Event:
    """A day's face line said again for the faces no receipt on the page accounts for."""
    pieces = _faces_agreed(own, left) if event.kind == "confirmed" else say.faces_refused(left, own)
    return replace(event, pieces=pieces)
