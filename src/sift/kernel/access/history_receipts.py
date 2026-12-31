# SPDX-License-Identifier: AGPL-3.0-or-later
"""A workbench decision as a History line."""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from sift.kernel.access import sentences as say
from sift.kernel.access.history_actors import _actor_of_act, _Who
from sift.kernel.access.history_line import (
    LINK_KINDS,
    Actor,
    Event,
    FaceAnswer,
    KeptAnswer,
    Link,
    Undo,
    by_of,
    link_of_piece,
    piece_of,
)
from sift.kernel.access.history_reads import _text_or_none
from sift.kernel.access.sentences import (
    A_GONE,
    A_THING,
    SIFT,
    VANTAGE_FILE,
    Line,
    Piece,
    today_words,
)
from sift.kernel.db import Database, Row, in_clause
from sift.kernel.sql_splice import splice
from sift.kernel.vocabulary import (
    FACE_SAID_NO,
    FACE_SAID_YES,
    ON_FILES_QUEUES,
    RECEIPT_FACES,
    RECEIPT_KEPT,
)

if TYPE_CHECKING:  # pragma: no cover (the registry type, for the annotation only)
    from sift.kernel.workbench import Workbench

#: What else a receipt named besides this file; bounded by the `_DECIDED` page.
_RECEIPT_NAMED = (
    "SELECT decision_id, kind, subject_id, name FROM workbench_decision_subjects"
    " WHERE decision_id IN (?*) AND kind <> 'asset'"
)


async def _receipt_objects(
    database: Database, receipt_ids: Sequence[str]
) -> dict[str, tuple[str, str, str | None]]:
    """What each of these receipts was about besides this file, where it still exists."""
    from sift.kernel.access.history_events import subjects_present

    statement, bound = in_clause(_RECEIPT_NAMED, sorted(set(receipt_ids)))
    rows = list(await database.fetch_all(statement, bound))
    if not rows:
        return {}
    wanted: dict[str, list[str]] = {}
    for row in rows:
        wanted.setdefault(str(row["kind"]), []).append(str(row["subject_id"]))
    present = await subjects_present(database, wanted)
    named: dict[str, tuple[str, str, str | None]] = {}
    for row in rows:
        key = str(row["decision_id"])
        kind, subject_id = str(row["kind"]), str(row["subject_id"])
        if key in named or (kind, subject_id) not in present:
            continue
        named[key] = (kind, subject_id, None if row["name"] is None else str(row["name"]))
    return named


#: The one payload key Sift reads: a receipt that wants its stored sentence linked declares the way
#: there itself.
_RECEIPT_LINK = "link"


def _declared(payload: object, key: str) -> object:
    """What a receipt declares under this key, or None; unreadable is nothing."""
    text = str(payload or "")
    # A payload can hold a megabyte of files and is read on the event loop: decoded only for a key
    # it names.
    if f'"{key}"' not in text:
        return None
    try:
        held = json.loads(text)
    except ValueError:
        return None
    return held.get(key) if isinstance(held, dict) else None


def kept_answers_of(payload: object) -> tuple[tuple[KeptAnswer, str], ...]:
    """The stash-box answers a receipt says it kept, each with how, off the declared key alone."""
    listed = _declared(payload, RECEIPT_KEPT)
    out: list[tuple[KeptAnswer, str]] = []
    for one in listed if isinstance(listed, list) else []:
        if not isinstance(one, dict):
            continue
        words = [one.get(name) for name in ("subject", "local_id", "box_id", "key", "how")]
        if not all(isinstance(word, str) and word for word in words):
            continue
        subject, local_id, box_id, key, how = (str(word) for word in words)
        out.append(((subject, local_id, box_id, key), how))
    return tuple(out)


def faces_answered_of(payload: object) -> tuple[FaceAnswer, ...]:
    """The faces a receipt says it answered for, off the declared key alone."""
    listed = _declared(payload, RECEIPT_FACES)
    out: list[FaceAnswer] = []
    for one in listed if isinstance(listed, list) else []:
        if not isinstance(one, dict):
            continue
        words = [one.get(name) for name in ("person_id", "asset_id", "how")]
        if not all(isinstance(word, str) and word for word in words):
            continue
        person_id, asset_id, how = (str(word) for word in words)
        if how not in (FACE_SAID_YES, FACE_SAID_NO):
            continue
        out.append((person_id, asset_id, how))
    return tuple(out)


#: The key of an `undo_rows` row holding a page of a receipt's faces, each by its `asset_id`. Such a
#: receipt has one `{person_id, how}` under `RECEIPT_FACES`, not a list it would write again a page.
FACES_KEPT = "faces"

# One page's own file, or every one for ''. A kept picture's row is long and is never parsed.
_FACES_BESIDE = """
SELECT u.receipt_id AS id, json_extract(f.value, '$.asset_id') AS asset_id
  FROM undo_rows u
  JOIN json_each(CASE WHEN substr(u.row, 1, 10) = '{"faces": ' AND json_valid(u.row)
                      THEN u.row ELSE '{}' END, '$.faces') f
 WHERE u.receipt_id IN (?*) AND ? IN ('', json_extract(f.value, '$.asset_id'))
"""


async def faces_beside(
    database: Database, rows: Sequence[Row], *, asset_id: str = ""
) -> dict[str, tuple[FaceAnswer, ...]]:
    """The faces each standing receipt keeps beside it, in one file or in all; a receipt with its
    faces in its payload is `faces_answered_of`'s."""
    answers: dict[str, tuple[str, str]] = {}
    for row in rows:
        if row["reversed_at"] is not None:
            continue
        said = _declared(row["payload"], RECEIPT_FACES)
        if isinstance(said, dict) and said.get("how") in (FACE_SAID_YES, FACE_SAID_NO):
            answers[str(row["id"])] = (str(said.get("person_id")), str(said["how"]))
    if not answers:
        return {}
    statement, bound = in_clause(_FACES_BESIDE, sorted(answers))
    found: dict[str, list[FaceAnswer]] = {}
    for row in await database.fetch_all(statement, (*bound, asset_id)):
        person_id, how = answers[str(row["id"])]
        found.setdefault(str(row["id"]), []).append((person_id, str(row["asset_id"]), how))
    return {receipt: tuple(faces) for receipt, faces in found.items()}


def receipt_link(payload: object) -> Link | None:
    """The way somewhere a receipt wrote into its own payload, or None; unreadable is nothing."""
    link = _declared(payload, _RECEIPT_LINK)
    if not isinstance(link, dict):
        return None
    kind, link_id = link.get("kind"), link.get("id")
    words, href = link.get("words"), link.get("href")
    if not all(isinstance(one, str) and one for one in (kind, link_id, words, href)):
        return None
    if kind not in LINK_KINDS:
        return None
    return Link(kind=str(kind), id=str(link_id), name=str(words), href=str(href))


#: Receipts about these keep their stored words: the pane already draws a line for them, and the
#: receipt is the richer one.
_KEEPS_ITS_TITLE = ("person", "tag", "username", "site")


def _worded_from_ledger(row: Row, about: tuple[str, str, str | None]) -> bool:
    """Whether this receipt's line is assembled here, or is the words it was stored with."""
    verb = row["verb"]
    if verb is None or str(verb) == "decided":
        return False
    if about[0] in _KEEPS_ITS_TITLE:
        return False
    return receipt_link(row["payload"]) is None


def _decided_line(
    row: Row,
    named: Mapping[str, tuple[str, str, str | None]],
    by: str | None = None,
    own: Piece | None = None,
) -> Line:
    """What one receipt says, as pieces; `own` is the page's own file, on a file's page."""
    about = named.get(str(row["id"]))
    if about is None or own is None or not _worded_from_ledger(row, about):
        title = today_words(str(row["title"]))
        return titled(title, receipt_link(row["payload"]))
    verb = str(row["verb"])
    kind, subject_id, name = about
    return say.event_said(
        verb,
        by=by or SIFT,
        here=VANTAGE_FILE,
        own=own,
        about_kind="asset",
        task=_text_or_none(row["actor_id"]) if row["actor_kind"] in (None, "sift") else None,
        object_kind=kind,
        object_id=subject_id,
        object_name=name,
    ).pieces


def titled(title: str, link: Link | None) -> Line:
    """A stored title as a line, with the one link its writer declared placed on its words."""
    return say.said(title) if link is None else placed(say.said(title), link)


def placed(line: Line, link: Link) -> Line:
    """The line with this thing's link on the first plain words that are its name."""
    for index, one in enumerate(line):
        at = one.text.find(link.name) if link.name and one.kind is None and not one.rest else -1
        if at >= 0:
            after = one.text[at + len(link.name) :]
            return say.said(*line[:index], one.text[:at], piece_of(link), after, *line[index + 1 :])
    return line


#: What the file of the assets row `{{FILE}}` is called in a line, in the file page's order
#: (`Repository.names_on_disk`), so both say the same name.
FILE_CALLED = """COALESCE(NULLIF({{FILE}}.title, ''),
  (SELECT l.filename FROM asset_locations l WHERE l.asset_id = {{FILE}}.id AND l.status = 'present'
    ORDER BY l.first_seen_at, l.id LIMIT 1),
  NULLIF({{FILE}}.original_filename, ''),
  (SELECT l.filename FROM asset_locations l WHERE l.asset_id = {{FILE}}.id
    ORDER BY l.first_seen_at, l.id LIMIT 1))"""

_FILE_NAMES = splice(
    "SELECT a.id AS id, {{CALLED}} AS name FROM assets a WHERE a.id IN (?*)",
    CALLED=splice(FILE_CALLED, FILE="a"),
)


#: How many files one read of their names binds, well under SQLite's variable limit.
_NAMES_PER_READ = 500


async def files_called(database: Database, asset_ids: Sequence[str]) -> dict[str, str]:
    """What each of these files is called in a line about it, for those still there."""
    wanted = sorted(set(asset_ids))
    called: dict[str, str] = {}
    for start in range(0, len(wanted), _NAMES_PER_READ):
        statement, bound = in_clause(_FILE_NAMES, wanted[start : start + _NAMES_PER_READ])
        called |= {
            str(row["id"]): str(row["name"])
            for row in await database.fetch_all(statement, bound)
            if row["name"]
        }
    return called


async def the_one_files(database: Database, rows: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """What the one file of each counted group of one is called, read once for a page's groups."""
    wanted = [str(one["one_file"]) for one in rows if int(one["files"]) == 1 and one["one_file"]]
    return await files_called(database, wanted)


def files_counted(row: Mapping[str, Any], called: Mapping[str, str], wall: Piece) -> Piece:
    """The files a group stands for: the one file by its name (`the_one_files`), or the count,
    which goes to the `wall` of exactly those files."""
    one = str(row["one_file"] or "")
    if int(row["files"]) == 1 and one in called:
        return say.thing("asset", one, called[one])
    return wall


#: How a receipt's stored title said the file it was about, before lines named the file.
_HERE_IN_A_TITLE = re.compile(r"\bhere\b|\bthis file\b")


async def files_of_decisions(database: Database, rows: Sequence[Row]) -> dict[str, Link | str]:
    """The one file each of these decisions was about, for a page that is not that file's."""
    from sift.kernel.access.history_events import subjects_of

    if not rows:
        return {}
    subjects = await subjects_of(database, [str(row["id"]) for row in rows])
    one_file: dict[str, tuple[str, str | None]] = {}
    for decision, things in subjects.items():
        files = {thing.id: thing.name for thing in things if thing.kind == "asset"}
        if len(files) == 1:
            one_file[decision] = next(iter(files.items()))
    if not one_file:
        return {}
    statement, bound = in_clause(_FILE_NAMES, sorted({one for one, _ in one_file.values()}))
    named = {str(row["id"]): row["name"] for row in await database.fetch_all(statement, bound)}
    answer: dict[str, Link | str] = {}
    for decision, (asset_id, snapshot) in one_file.items():
        if asset_id not in named:
            answer[decision] = snapshot or A_GONE["asset"]
            continue
        answer[decision] = Link(
            kind="asset", id=asset_id, name=str(snapshot or named[asset_id] or A_THING["asset"])
        )
    return answer


def the_file_named(line: Line, file: Link | str) -> Line:
    """A saved title's "here" or "this file" said as the file it meant."""
    named: Piece | str = piece_of(file) if isinstance(file, Link) else file
    for at, one in enumerate(line):
        if one.kind is not None:
            continue
        found = _HERE_IN_A_TITLE.search(one.text)
        if found is None:
            continue
        return say.said(
            *line[:at],
            one.text[: found.start()],
            "in " if found[0] == "here" else None,
            named,
            one.text[found.end() :],
            *line[at + 1 :],
        )
    return line


def _decision_events(
    rows: Sequence[Row],
    who: _Who,
    *,
    final: frozenset[str],
    bench: Workbench | None = None,
    named: Mapping[str, tuple[str, str, str | None]] | None = None,
    files: Mapping[str, Link | str] | None = None,
    lines: Mapping[str, Line] | None = None,
    under: Mapping[str, Line] | None = None,
    own: Piece | None = None,
    beside: Mapping[str, tuple[FaceAnswer, ...]] | None = None,
    unsaid: Collection[str] = (),
) -> list[Event]:
    """A bulk judgement that named this page's thing, plus the moment it was taken back; `own` is
    the file, on a file's page, `beside` is `faces_beside`, and `unsaid` the ones worded later."""
    if own is not None:
        # The file's own thread says each of these by the act written under the receipt.
        rows = [row for row in rows if row["queue"] not in ON_FILES_QUEUES]
        file = link_of_piece(own)
        files = {str(row["id"]): file for row in rows}
    events: list[Event] = []
    for row in rows:
        actor, name = _actor_of_act(
            _text_or_none(row["actor_kind"]),
            _text_or_none(row["actor_id"]),
            _text_or_none(row["user_id"]),
            who,
        )
        reversed_at = row["reversed_at"]
        queue = str(row["queue"])
        offered = who.viewer.is_admin and reversed_at is None and queue not in final
        if offered and bench is not None:
            offered = not bench.is_final(queue, str(row["payload"] or ""))
        line = _decided_line(row, named or {}, by_of(actor, name), own)
        if lines is not None and str(row["id"]) in lines:
            line = lines[str(row["id"])]
        elif files is not None and str(row["id"]) in files:
            line = the_file_named(line, files[str(row["id"])])
        events.append(
            Event(
                at=int(row["decided_at"]),
                actor=actor,
                actor_name=name,
                kind=_RECEIPT_MARKS.get(str(row["verb"] or ""), "decided"),
                pieces=line,
                undo=Undo(kind="decision", id=str(row["id"])) if offered else None,
                reversed=reversed_at is not None,
                # Its own id always: whether it can be undone is a separate question from which act
                # it is.
                receipt=str(row["id"]),
                kept=kept_answers_of(row["payload"]),
                faces=(beside or {}).get(str(row["id"])) or faces_answered_of(row["payload"]),
                stored_words=lines is None or str(row["id"]) not in lines,
                more_pieces=(under or {}).get(str(row["id"]), ()),
                unsaid=str(row["id"]) if str(row["id"]) in unsaid else None,
            )
        )
        if reversed_at is None:
            continue
        events.append(
            Event(
                at=int(reversed_at),
                actor=Actor.SOMEBODY,
                actor_name=None,
                kind="undone",
                pieces=say.undone(line),
                unsaid=str(row["id"]) if str(row["id"]) in unsaid else None,
            )
        )
    return events


#: Which mark each act wears, by family; a receipt with its own mark never wears the Organize tray.
_RECEIPT_MARKS: Mapping[str, str] = {"song_named": "song_named"}
