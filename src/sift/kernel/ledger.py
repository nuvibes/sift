# SPDX-License-Identifier: AGPL-3.0-or-later
"""The one door every act in the library is written through: a closed verb list, few subjects
per event, and snapshots of names rather than keys, so a row outlives what it is about."""

from __future__ import annotations

import json
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Final

from sift.kernel.client import current as current_client
from sift.kernel.db import Connection, in_clause
from sift.kernel.ids import new_id
from sift.kernel.vocabulary import (
    LEDGER_QUEUE,
    SIFT_ACTS_BY,
    Subject,
    SubjectKind,
)

#: Every word an event's verb may be, closed so two areas cannot spell one act two ways.
VERBS: Final = frozenset(
    {
        "added",
        "removed",
        "renamed",
        "named",
        "filed",
        "moved",
        "linked",
        "unlinked",
        "hidden",
        "revealed",
        "shared",
        "unshared",
        # A thing kept from a guest, and let go of again: the opposite of a share, never one.
        "restricted",
        "unrestricted",
        "kept_local",
        "allowed",
        "kept_from_swaps",
        "allowed_in_swaps",
        "merged",
        "edited",
        "enriched",
        "asked",
        "scanned",
        "produced",
        "deleted",
        "forgot",
        # Two words for the two endings, because a reader filters on the verb.
        "downloaded",
        "download_failed",
        "paused",
        "resumed",
        # Which judgement lives in the queue's own payload.
        "decided",
        "cookies_saved",
        "cookies_replaced",
        "cookies_forgotten",
        "canceled",
        "saved",
        "ran",
        "pressed",
        "face_run",
        "song_named",
        # A swap's payload never holds an address, a token or the code.
        "swap_started",
        "swap_ended",
        "swap_waiting",
        "swap_port",
        "swap_undone",
        # A guest's request for a swap: asked, taken back, declined, and a decline taken back.
        "swap_asked",
        "swap_withdrawn",
        "swap_declined",
        "swap_put_back",
        # Retired sends; kept so the older lines still read.
        "wall_sent",
        "restored",
        "adopted",
        # Acts on the computer running Sift (`kernel/machine_acts.py`), not on the library.
        "sharing_turned_on",
        "sharing_turned_off",
        "start_with_windows_on",
        "start_with_windows_off",
        "firewall_opened",
        "storage_moved",
        "update_started",
        "library_opened",
        "restarted",
        "signed_in_outside",
        "recounted",
    }
)

#: The acts Sift may record without naming its task, each saying how the task is already known.
SIFT_WITHOUT_A_TASK: Final[Mapping[str, str]] = {
    "ran": "the subject is the run itself, named with the task's own word",
}

#: The kinds that always have a name: nobody can name one afterwards, so a nameless one is refused.
NAMED_KINDS: Final = frozenset(
    {"asset", "person", "tag", "site", "collection", "photo_set", "song"}
)

#: What each kind is called now, the one definition the writer and the history reader share.
#: An asset answers in the file page's order: title, name on disk, then the name it arrived under.
#: A person or Site being deleted keeps its name with a space after it (`deleting.FREE_THE_NAME`).
NAME_NOW: Final[Mapping[str, str]] = {
    "asset": (
        "SELECT a.id AS id, COALESCE(NULLIF(a.title, ''),"
        " (SELECT l.filename FROM asset_locations l"  # nosemgrep: sift-no-asset-sql-outside-kernel
        "  WHERE l.asset_id = a.id AND l.status = 'present' ORDER BY l.first_seen_at LIMIT 1),"
        " a.original_filename) AS name"
        " FROM assets a WHERE a.id IN (?*)"  # nosemgrep: sift-no-asset-sql-outside-kernel
    ),
    "person": "SELECT id AS id, rtrim(name) AS name FROM people WHERE id IN (?*)",
    "site": "SELECT id AS id, rtrim(name) AS name FROM sites WHERE id IN (?*)",
    "tag": "SELECT id AS id, name AS name FROM tags WHERE id IN (?*)",
    "collection": "SELECT id AS id, name AS name FROM collections WHERE id IN (?*)",
    "photo_set": "SELECT id AS id, name AS name FROM photo_sets WHERE id IN (?*)",
    "song": "SELECT id AS id, name AS name FROM songs WHERE id IN (?*)",
    "username": "SELECT id AS id, name AS name FROM usernames WHERE id IN (?*)",
    "login": "SELECT id AS id, username AS name FROM users WHERE id IN (?*)",
    "guest_group": "SELECT id AS id, name AS name FROM acl_groups WHERE id IN (?*)",
    # A guest's request for a swap is called by who asked.
    "swap_request": (
        "SELECT r.id AS id, u.username AS name FROM swap_requests r"
        " JOIN users u ON u.id = r.user_id WHERE r.id IN (?*)"
    ),
    "folder": "SELECT id AS id, name AS name FROM folders WHERE id IN (?*)",  # nosemgrep: sift-no-asset-sql-outside-kernel
    "download": (
        "SELECT id AS id, COALESCE(NULLIF(filename, ''), url) AS name"
        " FROM downloads WHERE id IN (?*) AND hidden_at IS NULL"
    ),
}

#: How many ids one name lookup binds, well under SQLite's variable limit.
_NAMES_PER_READ: Final = 500


#: The most subjects one event may name, unless it is a receipt or a press on many files
#: (`record_press`): above it, a list is really a pass and hands a count.
MOST_SUBJECTS: Final = 8

#: The three words `created_by_kind` already stores, reused rather than re-spelled.
ACTOR_SIFT: Final = "sift"
ACTOR_USER: Final = "user"
ACTOR_BOX: Final = "box"


@dataclass(frozen=True, slots=True)
class Actor:
    """Who took an act: a snapshot of kind and id (a user, a pass for Sift, a box), never a key."""

    kind: str
    id: str | None = None

    @staticmethod
    def sift(via: str | None = None) -> Actor:
        """Sift itself, and which pass or task (`SIFT_ACTS_BY`)."""
        return Actor(ACTOR_SIFT, via)

    @staticmethod
    def user(user_id: str) -> Actor:
        """Somebody signed in, by their user id."""
        return Actor(ACTOR_USER, user_id)

    @staticmethod
    def box(box_id: str) -> Actor:
        """A stash-box answered, by its id."""
        return Actor(ACTOR_BOX, box_id)


@dataclass(frozen=True, slots=True)
class Object:
    """What an act was done with, and the name it had at the time."""

    kind: SubjectKind
    id: str
    name: str | None = None


@dataclass(frozen=True, slots=True)
class Reversal:
    """What makes an event a receipt: the queue that can take it back, and the sentence it shows."""

    queue: str
    title: str
    detail: str


# A User removed while their act ran is written as one removed after it: no account, and the
# actor's id kept, so the act and the work it records still stand.
_RECORD = (
    "INSERT INTO workbench_decisions"
    " (id, queue, user_id, title, detail, payload, decided_at, reversed_at,"
    " verb, actor_kind, actor_id, object_kind, object_id, object_name, touched,"
    " client_kind, device_id, under)"
    " VALUES (?, ?, (SELECT id FROM users WHERE id = ?), ?, ?, ?, ?, NULL,"
    " ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)

#: The receipt an act names as the one it was written under: there, and a receipt.
_IS_A_RECEIPT = "SELECT 1 FROM workbench_decisions WHERE id = ? AND queue <> ?"
#: A receipt this user wrote and nobody has taken back, how many rows it keeps for its Undo, and
#: the act written under it.
STANDING_RECEIPT = (
    "SELECT d.payload AS payload, d.object_id AS thing_id,"
    " (SELECT COUNT(*) FROM undo_rows u WHERE u.receipt_id = d.id) AS kept,"
    " (SELECT a.id FROM workbench_decisions a WHERE a.under = d.id AND a.verb = 'linked'"
    "   ORDER BY a.id LIMIT 1) AS act"
    " FROM workbench_decisions d"
    " WHERE d.id = ? AND d.queue = ? AND d.user_id = ? AND d.reversed_at IS NULL"
)
#: The files a receipt names, in the order it took them.
FILES_OF_A_RECEIPT = (
    "SELECT subject_id FROM workbench_decision_subjects"
    " WHERE decision_id = ? AND kind = 'asset' ORDER BY rowid"
)

# `OR IGNORE`: a subject handed twice is the same true thing said twice.
_RECORD_SUBJECT = (
    "INSERT OR IGNORE INTO workbench_decision_subjects (decision_id, kind, subject_id, name)"
    " VALUES (?, ?, ?, ?)"
)


class LedgerError(ValueError):
    """A call the door refuses, with a sentence saying which rule it broke."""


async def record_event(
    connection: Connection,
    *,
    actor: Actor,
    verb: str,
    subject: Subject | Sequence[Subject],
    object: Object | None = None,
    count: int | None = None,
    payload: str | None = None,
    receipt: Reversal | None = None,
    under: str | None = None,
    at: int | None = None,
) -> str:
    """Write one event on the caller's own connection; its id is also its receipt id.

    `under` is the receipt of the press this act is part of, written before it: History says the
    press once, by its receipt, and lists the act under that line. `at` is the moment of a press
    of several acts, so they are one line however long the press took to write."""
    _refuse_actor(actor, verb)
    await _refuse_under(connection, under, receipt)

    subjects = [subject] if isinstance(subject, Subject) else list(subject)
    if not subjects and receipt is None:
        raise LedgerError("an event with no subject is an event about nothing")
    if count is not None and len(subjects) > 1:
        raise LedgerError(
            "an event carrying a count names at most one subject: the thing the pass ran over."
            " A pass that can afford to name each file does not need the count"
        )
    if count is not None and count < 1:
        raise LedgerError("a count of nothing is not a pass that ran")
    if receipt is None and len(subjects) > MOST_SUBJECTS:
        raise LedgerError(
            f"{len(subjects)} subjects for one event, and the ceiling is {MOST_SUBJECTS}."
            " A press on many files is `record_press`; a pass hands a count. See MOST_SUBJECTS"
        )

    subjects, object = await _named(connection, subjects, object)

    # Read here so no writer can forget it; only a User's act was taken from a window.
    stamped = current_client() if actor.kind == ACTOR_USER else None

    event_id = new_id()
    happened_at = int(time.time()) if at is None else at
    await connection.execute(
        _RECORD,
        (
            event_id,
            LEDGER_QUEUE if receipt is None else receipt.queue,
            actor.id if actor.kind == ACTOR_USER else None,
            "" if receipt is None else receipt.title,
            "" if receipt is None else receipt.detail,
            payload or "",
            happened_at,
            verb,
            actor.kind,
            actor.id,
            None if object is None else object.kind,
            None if object is None else object.id,
            None if object is None else object.name,
            count,
            None if stamped is None else stamped.kind,
            None if stamped is None else stamped.device,
            under,
        ),
    )
    await connection.executemany(
        _RECORD_SUBJECT,
        [(event_id, one.kind, one.id, one.name) for one in subjects],
    )
    return event_id


async def _refuse_under(
    connection: Connection, under: str | None, receipt: Reversal | None = None
) -> None:
    """An act is written under a receipt that is there, and a receipt under nothing: an act
    naming one that never came would be on no line of History at all."""
    if under is None:
        return
    if receipt is not None:
        raise LedgerError("a receipt is the line of its press, and is written under no other")
    if not list(await connection.execute_fetchall(_IS_A_RECEIPT, (under, LEDGER_QUEUE))):
        raise LedgerError(
            f"{under!r} is not a receipt in the record. Write the press's receipt first, then"
            " the acts under it, in the same write"
        )


#: A press's files counted on its own row as each page lands; `touched` moves no fold mark.
_PRESS_GREW = "UPDATE workbench_decisions SET touched = touched + ? WHERE id = ? AND verb = ?"


async def record_press(
    connection: Connection,
    *,
    actor: Actor,
    verb: str,
    files: Sequence[str],
    object: Object,
    into: str | None = None,
    under: str | None = None,
    payload: str | None = None,
    at: int | None = None,
) -> str:
    """One act for a whole press on many files, every file a subject and `touched` their count.
    `under` and `at` as `record_event` takes them; an act added to (`into`) keeps its own.

    A press written in pages calls this once per page, in that page's own write, handing back the
    id the first page answered as `into`: the files land on the one act as their rows do, so a
    press cut short between pages names exactly the files it wrote. A page that wrote no file
    does not call it."""
    named = list(dict.fromkeys(files))
    if not named:
        raise LedgerError("a press on no files is an event about nothing")
    subjects = [Subject(kind="asset", id=one) for one in named]
    if into is not None:
        cursor = await connection.execute(_PRESS_GREW, (len(named), into, verb))
        if cursor.rowcount:
            found, _ = await _named(connection, subjects, None)
            await connection.executemany(
                _RECORD_SUBJECT, [(into, one.kind, one.id, one.name) for one in found]
            )
            return into
    _refuse_actor(actor, verb)
    await _refuse_under(connection, under)
    found, called = await _named(connection, subjects, object)
    object = called or object
    stamped = current_client() if actor.kind == ACTOR_USER else None
    event_id = new_id()
    await connection.execute(
        _RECORD,
        (
            event_id,
            LEDGER_QUEUE,
            actor.id if actor.kind == ACTOR_USER else None,
            "",
            "",
            payload or "",
            int(time.time()) if at is None else at,
            verb,
            actor.kind,
            actor.id,
            object.kind,
            object.id,
            object.name,
            len(named),
            None if stamped is None else stamped.kind,
            None if stamped is None else stamped.device,
            under,
        ),
    )
    await connection.executemany(
        _RECORD_SUBJECT, [(event_id, one.kind, one.id, one.name) for one in found]
    )
    return event_id


# Only a receipt nobody has taken back: a line taken back says what it took back.
_EXTEND = (
    "UPDATE workbench_decisions SET title = ?, payload = ?"
    " WHERE id = ? AND queue <> ? AND reversed_at IS NULL"
)


async def extend_receipt(
    connection: Connection,
    receipt_id: str,
    *,
    title: str,
    payload: str,
    subjects: Sequence[Subject],
) -> bool:
    """Add to a receipt an act that runs a while writes as it goes: its sentence and payload as
    they read now, and the subjects it has reached since. False, and nothing written, when the
    receipt is not there or has been taken back: the caller opens a new one."""
    named, _ = await _named(connection, list(subjects), None)
    cursor = await connection.execute(_EXTEND, (title, payload, receipt_id, LEDGER_QUEUE))
    if not cursor.rowcount:
        return False
    await connection.executemany(
        _RECORD_SUBJECT,
        [(receipt_id, one.kind, one.id, one.name) for one in named],
    )
    return True


_PLACE_UNDER = (
    "UPDATE workbench_decisions SET under = ? WHERE id = ? AND queue = ? AND under IS NULL"
)


async def place_under(connection: Connection, receipt_id: str, acts: Sequence[str]) -> int:
    """Name `receipt_id` as the receipt these acts were written under, for acts a press wrote
    before an act could say so: how many took it. A receipt and an act under one are left."""
    await _refuse_under(connection, receipt_id)
    placed = 0
    for one in acts:
        cursor = await connection.execute(_PLACE_UNDER, (receipt_id, one, LEDGER_QUEUE))
        placed += cursor.rowcount
    return placed


def _refuse_actor(actor: Actor, verb: str) -> None:
    if verb not in VERBS:
        raise LedgerError(
            f"{verb!r} is not a verb the ledger knows. Add it to VERBS in kernel/ledger.py, once,"
            " rather than reaching for the nearest word that is already there"
        )
    if actor.kind not in (ACTOR_SIFT, ACTOR_USER, ACTOR_BOX):
        raise LedgerError(f"{actor.kind!r} is not one of sift, user or box")
    if actor.kind == ACTOR_SIFT and actor.id is not None and actor.id not in SIFT_ACTS_BY:
        raise LedgerError(
            f"{actor.id!r} is not a pass this build has a word for. See MADE_VIAS and TASK_VIAS"
            " in kernel/vocabulary.py, the first of which is the vocabulary a row's provenance uses"
        )
    if actor.kind == ACTOR_SIFT and actor.id is None and verb not in SIFT_WITHOUT_A_TASK:
        raise LedgerError(
            f"Sift {verb} something and did not say which task did it. Name the pass or task"
            " (Actor.sift(VIA_...)). Only the acts in SIFT_WITHOUT_A_TASK may leave it out"
        )
    if actor.kind != ACTOR_SIFT and not actor.id:
        raise LedgerError(f"an actor of kind {actor.kind!r} has to say which one")


async def _named(
    connection: Connection, subjects: list[Subject], object: Object | None
) -> tuple[list[Subject], Object | None]:
    """The same things, each carrying its name; a name the caller handed is kept as handed."""
    missing: dict[str, set[str]] = {}
    for one in subjects:
        if not one.name and one.kind in NAME_NOW:
            missing.setdefault(one.kind, set()).add(one.id)
    if object is not None and not object.name and object.kind in NAME_NOW:
        missing.setdefault(object.kind, set()).add(object.id)

    found, there = await _names_now(connection, missing)

    named = [
        one if one.name else replace(one, name=found.get((one.kind, one.id), one.name))
        for one in subjects
    ]
    if object is not None and not object.name:
        object = replace(object, name=found.get((object.kind, object.id), object.name))

    # Refused only where the row is gone: a row with an empty name is recorded as it is.
    for kind, thing_id, name in [
        *((one.kind, one.id, one.name) for one in named),
        *(() if object is None else ((object.kind, object.id, object.name),)),
    ]:
        if kind in NAMED_KINDS and not name and (kind, thing_id) not in there:
            raise LedgerError(
                f"the {kind} {thing_id} has no name to record, and a {kind} always has one."
                " It is not there to look up either: the writer recorded after it went. Read the"
                " name before the row goes and hand it in (see NAMED_KINDS)"
            )
    return named, object


async def _names_now(
    connection: Connection, missing: dict[str, set[str]]
) -> tuple[dict[tuple[str, str], str], set[tuple[str, str]]]:
    """The names found for the missing ids, and which of those rows are there at all."""
    found: dict[tuple[str, str], str] = {}
    there: set[tuple[str, str]] = set()
    for kind, ids in missing.items():
        ordered = sorted(ids)
        for start in range(0, len(ordered), _NAMES_PER_READ):
            asked, values = in_clause(NAME_NOW[kind], ordered[start : start + _NAMES_PER_READ])
            for row in await connection.execute_fetchall(asked, values):
                there.add((kind, str(row["id"])))
                if row["name"]:
                    found[(kind, str(row["id"]))] = str(row["name"])
    return found, there


#: The kinds whose rename History can take back: the name is the row's own, nothing hangs on it.
RENAMES_TAKEN_BACK: frozenset[str] = frozenset({"tag", "photo_set"})

#: An edit's payload flag: what was there before is kept apart, admin-only, so Undo can put it
#: back. The words themselves never go in the payload, which History lines are worded from.
BEFORE_KEPT: Final = "before_kept"


def taken_back_sort(
    kind: str, verb: str | None, payload: str, object_kind: str | None
) -> str | None:
    """Which sort of act this is among those a History of `kind` can take back, or None.

    Only the newest standing act of each sort is taken back, so an older act never undoes one made
    since: a rename, a Photo Set's files put in or taken out, its cover, its details."""
    if verb == "renamed":
        return "renamed" if kind in RENAMES_TAKEN_BACK else None
    if kind != "photo_set":
        return None
    if verb in ("linked", "unlinked"):
        return "files" if object_kind == "photo_set" else None
    if verb != "edited":
        return None
    try:
        held = json.loads(payload) if payload else None
    except ValueError:
        return None
    if not isinstance(held, dict) or not held.get(BEFORE_KEPT):
        return None
    return "notes" if held.get("field") == "notes" else "cover"


# Not reversed already, and still the newest rename of that thing, so an older name never
# replaces one given since.
_RENAME_HELD = """
SELECT d.payload AS payload, s.subject_id AS subject_id, s.name AS name
  FROM workbench_decisions d
  JOIN workbench_decision_subjects s ON s.decision_id = d.id AND s.kind = ?
 WHERE d.id = ? AND d.verb = 'renamed' AND d.queue = ? AND d.reversed_at IS NULL
   AND NOT EXISTS (
     SELECT 1 FROM workbench_decisions later
       JOIN workbench_decision_subjects ls ON ls.decision_id = later.id
      WHERE ls.kind = s.kind AND ls.subject_id = s.subject_id AND later.verb = 'renamed'
        AND later.reversed_at IS NULL
        AND (later.decided_at > d.decided_at OR (later.decided_at = d.decided_at AND later.id > d.id))
   )
"""

_TAKE_BACK = "UPDATE workbench_decisions SET reversed_at = ? WHERE id = ? AND reversed_at IS NULL"


@dataclass(frozen=True, slots=True)
class Renamed:
    """A rename History may take back: what it renamed, from what, to what."""

    subject_id: str
    before: str
    after: str


async def rename_to_take_back(connection: Connection, kind: str, event_id: str) -> Renamed | None:
    """The rename `event_id` made, where it is this kind's, not taken back and the newest."""
    if kind not in RENAMES_TAKEN_BACK:
        return None
    rows = list(await connection.execute_fetchall(_RENAME_HELD, (kind, event_id, LEDGER_QUEUE)))
    if not rows:
        return None
    try:
        before = json.loads(str(rows[0]["payload"])).get("before")
    except (ValueError, AttributeError):
        return None
    if not isinstance(before, str) or not before:
        return None
    return Renamed(str(rows[0]["subject_id"]), before, str(rows[0]["name"] or ""))


async def taken_back(connection: Connection, event_id: str) -> None:
    """Mark an act taken back; its line stays, drawn as reversed."""
    await connection.execute(_TAKE_BACK, (int(time.time()), event_id))
