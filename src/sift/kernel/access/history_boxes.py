# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import replace
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, urlparse

from sift.kernel.access import sentences as say
from sift.kernel.access.alias_sources import alias_held, reader
from sift.kernel.access.filing_address import BOX_SOURCE, Filing
from sift.kernel.access.history_line import Actor, Detail, Event, Link
from sift.kernel.access.history_unshown import shown_of
from sift.kernel.access.kept_counts import with_a_file
from sift.kernel.access.sentences import A_THING, SIFT, FilledField, Line, Piece
from sift.kernel.access.viewer import Viewer
from sift.kernel.db import Database, Row, in_clause, point_read
from sift.kernel.records import Subject, fields_filled, fields_of, said_plainly, value_said
from sift.kernel.sql_splice import splice

if TYPE_CHECKING:  # pragma: no cover
    from sift.kernel.access.history_events import LedgerEvent


def kept_line(row: Row, own: Piece) -> Line:
    field_key, subject = str(row["field"]), own.kind or ""
    return say.kept_mine(
        None,
        own,
        str(row["box"]),
        field_word(subject, field_key),
        value_said(subject, field_key, row["mine"]),
        value_said(subject, field_key, row["theirs"]),
    )


_KEPT = point_read(
    "history.kept_mine",
    """
SELECT b.name AS box, k.key AS field, k.mine AS mine, k.theirs AS theirs, k.decided_at AS at,
       k.box_id AS box_id
  FROM stash_box_kept k
  JOIN stash_boxes b ON b.id = k.box_id
 WHERE k.subject = ? AND k.local_id = ?
 ORDER BY k.decided_at ASC, k.key ASC
""",
)


async def kept_events(database: Database, own: Piece) -> list[Event]:
    subject, local_id = own.kind or "", own.id or ""
    return [
        Event(
            at=int(row["at"]),
            actor=Actor.SOMEBODY,
            actor_name=None,
            kind="kept_mine",
            pieces=kept_line(row, own),
            answer=(subject, local_id, str(row["box_id"]), str(row["field"])),
        )
        for row in await database.fetch_all(_KEPT, (subject, local_id))
    ]


def field_word(subject: str, key: str) -> str:
    try:
        whose = Subject(subject)
    except ValueError:
        return key.replace("_", " ")
    return said_plainly(whose, (key,))[0]


RUN_SPAN = 60

_KEPT_ANSWER: Mapping[str, str] = {
    "person": "SELECT payload FROM person_stash_box_links WHERE person_id = ? AND box_id = ?",
    "site": "SELECT payload FROM site_stash_box_links WHERE site_id = ? AND box_id = ?",
    "tag": "SELECT payload FROM tag_stash_box_links WHERE tag_id = ? AND box_id = ?",
}
_RECORD_ROW: Mapping[str, str] = {
    "person": "SELECT * FROM people WHERE id = ?",
    "site": "SELECT * FROM sites WHERE id = ?",
    "tag": "SELECT * FROM tags WHERE id = ?",
}
_ALIASES_HELD: Mapping[str, str] = {
    "person": splice(
        "SELECT al.alias AS name, al.added_at AS at FROM people_aliases al"
        " WHERE al.person_id = :of AND NOT {{HELD}}",
        HELD=alias_held("person", "al"),
    ),
    "site": splice(
        "SELECT al.alias AS name, al.added_at AS at FROM site_aliases al"
        " WHERE al.site_id = :of AND NOT {{HELD}}",
        HELD=alias_held("site", "al"),
    ),
    "tag": "SELECT alias AS name, added_at AS at FROM tag_aliases WHERE tag_id = :of",
}
_LINKS_HELD: Mapping[str, str] = {
    "person": "SELECT url AS name, created_at AS at FROM people_links WHERE person_id = :of",
    "site": "SELECT url AS name, created_at AS at FROM site_links WHERE site_id = :of",
}
_TAGS_HELD: Mapping[str, str] = {
    "person": "SELECT t.id AS id, t.name AS name, j.added_at AS at"
    " FROM person_tags j JOIN tags t ON t.id = j.tag_id WHERE j.person_id = :of",
    "site": "SELECT t.id AS id, t.name AS name, j.added_at AS at"
    " FROM site_tags j JOIN tags t ON t.id = j.tag_id WHERE j.site_id = :of",
}
_USERNAMES_JOINED = """
SELECT s.subject_id AS id, COALESCE(u.name, s.name) AS name, u.person_id AS person_id,
       u.id IS NULL AS gone, st.id AS site_id, st.name AS site
  FROM workbench_decisions d
  JOIN workbench_decision_subjects s ON s.decision_id = d.id AND s.kind = 'username'
  LEFT JOIN usernames u ON u.id = s.subject_id
  LEFT JOIN sites st ON st.id = u.site_id
 WHERE d.verb = 'linked' AND d.object_kind = 'person' AND d.object_id = ?
   AND d.decided_at BETWEEN ? AND ?
   AND (d.actor_kind = 'user' OR d.actor_id = ?)
 ORDER BY d.decided_at, s.name
"""
_SITE_NAMED = "SELECT id, name FROM sites WHERE name = ? COLLATE NOCASE"
_SHOWN_SITE_NAMED = splice(
    "SELECT s.id, s.name FROM {{KEPT}} nm CROSS JOIN sites s ON s.id = nm.object_id"
    " WHERE nm.user_id = ? AND nm.kind = 'site' AND nm.permitted > 0"
    " AND CASE WHEN s.id = nm.object_id THEN s.name = ? COLLATE NOCASE END",
    KEPT=with_a_file(),
)


_COLUMN: Mapping[str, str] = {"details": "notes", "parent": "parent_id"}

_WORD_ONLY = frozenset({"details", "description"})


def _kept_fields(payload: object) -> Mapping[str, object]:
    try:
        records = json.loads(str(payload))
    except ValueError:
        return {}
    first = records[0] if isinstance(records, list) and records else None
    fields = first.get("fields") if isinstance(first, dict) else None
    return fields if isinstance(fields, dict) else {}


def _folded(value: object) -> set[str]:
    if isinstance(value, str):
        with suppress(ValueError):
            value = json.loads(value) if value[:1] in "[{" else value
    items = value if isinstance(value, list | tuple) else [value]
    return {str(one).strip().casefold() for one in items if one is not None and str(one).strip()}


def _host(url: str) -> str:
    host = urlparse(url).netloc or url
    return host.removeprefix("www.")


class _Held:
    def __init__(
        self, database: Database, subject: str, local_id: str, viewer: Viewer | None = None
    ) -> None:
        self.database = database
        self.viewer = viewer
        self.subject = subject
        self.local_id = local_id
        self.row: Row | None = None
        self.lists: dict[str, list[Row]] = {}

    async def load(self) -> None:
        rows = await self.database.fetch_all(_RECORD_ROW[self.subject], (self.local_id,))
        self.row = rows[0] if rows else None
        bound = {**reader(self.viewer), "of": self.local_id}
        for key, reads in (
            ("aliases", _ALIASES_HELD),
            ("links", _LINKS_HELD),
            ("tags", _TAGS_HELD),
        ):
            statement = reads.get(self.subject)
            if statement is not None:
                self.lists[key] = list(await self.database.fetch_all(statement, bound))

    def value(self, key: str) -> object:
        if self.row is None:
            return None
        column = _COLUMN.get(key, key)
        columns = list(self.row.keys())
        return self.row[column] if column in columns else None


async def _single(
    held: _Held, subject: Subject, key: str, theirs: object, *, agreeing: bool
) -> FilledField | None:
    label = said_plainly(subject, (key,))[0]
    if key in _WORD_ONLY:
        return None if agreeing else FilledField(label)
    if key == "parent":
        viewer = held.viewer
        found = await (
            held.database.fetch_all(_SITE_NAMED, (str(theirs),))
            if viewer is None or viewer.is_admin
            else held.database.fetch_all(_SHOWN_SITE_NAMED, (viewer.id, str(theirs)))
        )
        site = found[0] if found else None
        same = site is not None and held.value("parent") == site["id"]
        value: Line = (
            say.said(say.thing("site", str(site["id"]), str(site["name"])))
            if site is not None
            else say.said(str(theirs))
        )
    elif isinstance(theirs, list | tuple):
        same = _folded(theirs) == _folded(held.value(key))
        items = tuple(say.said(str(one)) for one in theirs if str(one).strip())
        if agreeing and not same:
            return None
        return FilledField(label, count=max(len(items), 1), values=items, changed=not same)
    else:
        said_value = value_said(subject, key, theirs)
        if said_value is None:
            return None if agreeing else FilledField(label)
        same = _folded(theirs) == _folded(held.value(key))
        value = say.said(said_value)
    if agreeing and not same:
        return None
    return FilledField(label, values=(value,), changed=not same)


def _added_rows(rows: Sequence[Row], offered: set[str], at: int | None) -> list[Row]:
    return [
        one
        for one in rows
        if str(one["name"]).strip().casefold() in offered
        and (
            at is None
            or (one["at"] is not None and at - RUN_SPAN <= int(one["at"]) <= at + RUN_SPAN)
        )
    ]


async def _joined_usernames(held: _Held, at: int, box_id: str) -> tuple[list[Line], int]:
    rows = await held.database.fetch_all(
        _USERNAMES_JOINED, (held.local_id, at - RUN_SPAN, at + RUN_SPAN, box_id)
    )
    seen = await shown_of(held.database, held.viewer, "username", [str(one["id"]) for one in rows])
    values: list[Line] = []
    for one in rows:
        if one["gone"]:
            continue
        if str(one["id"]) not in seen:
            values.append(say.said(A_THING["username"]))
            continue
        owner = None if one["person_id"] is None else str(one["person_id"])
        name = say.thing(
            "username",
            str(one["id"]),
            say.name_of("username", one["name"]),
            href=say.username_opens(str(one["id"]), owner),
        )
        where = (
            say.said(" on ", say.thing("site", str(one["site_id"]), str(one["site"])))
            if one["site_id"] is not None
            else None
        )
        values.append(say.said(name, where))
    return values, len(rows)


async def _tags_said(held: _Held, added: Sequence[Row]) -> list[Line]:
    seen = await shown_of(held.database, held.viewer, "tag", [str(one["id"]) for one in added])
    return [
        say.said(say.thing("tag", str(one["id"]), str(one["name"])))
        if str(one["id"]) in seen
        else say.said(A_THING["tag"])
        for one in added
    ]


async def _listed_field(
    held: _Held,
    subject: Subject,
    key: str,
    theirs: Mapping[str, object],
    count: int | None,
    at: int | None,
    box_id: str,
) -> FilledField | None:
    label = said_plainly(subject, (key,))[0]
    values: list[Line] = []
    joined = 0
    if key == "accounts" and subject is Subject.PERSON and at is not None:
        values, joined = await _joined_usernames(held, at, box_id)
    elif key == "links":
        accounts = theirs.get("accounts")
        offered = _folded(theirs.get("links")) | {
            str(entry.get("url") or "").strip().casefold()
            for entry in (accounts if isinstance(accounts, list) else [])
            if isinstance(entry, dict)
        }
        values = [
            say.said(_host(str(one["name"])))
            for one in _added_rows(held.lists.get("links", []), offered, at)
        ]
    elif key in ("aliases", "tags"):
        offered = _folded(theirs.get(key))
        moment = None if subject is Subject.TAG else at
        added = _added_rows(held.lists.get(key, []), offered, moment)
        values = (
            await _tags_said(held, added)
            if key == "tags"
            else [say.said(str(one["name"])) for one in added]
        )
        if subject is Subject.TAG:
            count = len(values)
    else:
        return None
    if count is None:
        if not values and not joined:
            return None
        count = max(len(values), joined)
    return FilledField(label, count=max(count, len(values)), values=tuple(values))


_LISTS = frozenset({"aliases", "links", "tags", "accounts"})


async def filled_named(
    database: Database,
    subject: str,
    local_id: str,
    box_id: str,
    *,
    at: int | None,
    stored: object,
    viewer: Viewer | None = None,
) -> tuple[FilledField, ...] | None:
    kind = next((one for one in Subject if one.value == subject), None)
    if kind is None or subject not in _KEPT_ANSWER or not isinstance(stored, str) or not stored:
        return None
    try:
        applied = json.loads(stored)
    except ValueError:
        return None
    if isinstance(applied, list):
        counts: dict[str, int | None] = {str(one): None for one in applied}
    elif isinstance(applied, dict):
        counts = {
            str(key): int(value)
            for key, value in applied.items()
            if isinstance(value, int) and value > 0
        }
    else:
        return None
    kept = await database.fetch_all(_KEPT_ANSWER[subject], (local_id, box_id))
    theirs = _kept_fields(kept[0]["payload"]) if kept else {}
    held = _Held(database, subject, local_id, viewer)
    await held.load()
    out: list[FilledField] = []
    for key in _in_record_order(kind, counts):
        label = said_plainly(kind, (key,))[0]
        one: FilledField | None
        if key in _LISTS:
            one = await _listed_field(held, kind, key, theirs, counts[key], at, box_id)
        elif key in theirs:
            one = await _single(held, kind, key, theirs[key], agreeing=False)
        else:
            one = None
        out.append(one if one is not None else FilledField(label, count=counts[key] or 1))
    return tuple(out)


async def agreeing_with_box(
    database: Database, subject: str, local_id: str, box_id: str, viewer: Viewer | None = None
) -> tuple[FilledField, ...]:
    kind = next((one for one in Subject if one.value == subject), None)
    if kind is None or subject not in _KEPT_ANSWER:
        return ()
    kept = await database.fetch_all(_KEPT_ANSWER[subject], (local_id, box_id))
    theirs = _kept_fields(kept[0]["payload"]) if kept else {}
    if not theirs:
        return ()
    held = _Held(database, subject, local_id, viewer)
    await held.load()
    out: list[FilledField] = []
    for key in _in_record_order(kind, dict.fromkeys(theirs)):
        if key == "name":
            continue
        if key in _LISTS:
            one = (
                await _listed_field(held, kind, key, theirs, None, None, box_id)
                if key != "accounts"
                else None
            )
        else:
            one = await _single(held, kind, key, theirs[key], agreeing=True)
        if one is not None and one.values:
            out.append(one)
    return tuple(out)


def _in_record_order(kind: Subject, keys: Mapping[str, object]) -> list[str]:
    declared = [one.key for one in fields_of(kind) if one.key in keys]
    return declared + [one for one in keys if one not in declared]


def box_filled_in(
    *,
    at: int,
    box: str,
    box_id: str | None,
    pressed: bool | None,
    filled: Sequence[str] | None,
    whom: Piece,
    again: bool = False,
    named: Sequence[FilledField] | None = None,
    presser: tuple[Actor, str | None] | None = None,
) -> Event:
    folded = say.filled_folded(filled)
    by = None if presser is None else say.by_word(presser[0].value, presser[1])
    who, line = say.box_line(box, pressed, filled, again, whom=whom, named=named, by=by)
    shown = (
        [(one.label, say.text_of(say.filled_field(one, most=None))) for one in named]
        if named and filled is not None and len(named) == len(filled)
        else [(one, one) for one in filled or ()]
    )
    actor = {say.YOU: Actor.YOU, SIFT: Actor.SIFT, "": Actor.SOMEBODY}.get(who, Actor.STASH_BOX)
    by_presser = presser is not None and by is not None and who == by
    if presser is not None and by_presser:
        actor = presser[0]
    detail = (
        (
            Detail(
                kind="field",
                words=folded,
                links=tuple(Link(kind="field", id=key, name=words) for key, words in shown),
            ),
        )
        if folded is not None
        else ()
    )
    return Event(
        at=at,
        actor=actor,
        actor_name=box
        if actor is Actor.STASH_BOX
        else presser[1]
        if by_presser and presser
        else None,
        kind="enriched",
        pieces=line,
        detail=detail,
        by_hand=pressed,
        box_id=box_id,
        via="stash",
    )


def enriched_by_box(
    event: LedgerEvent,
    own: Piece,
    *,
    again: bool = False,
    named: Sequence[FilledField] | None = None,
    presser: tuple[Actor, str | None] | None = None,
) -> Event:
    box = event.object
    subject = next((one for one in Subject if one.value == own.kind), None)
    return box_filled_in(
        at=event.at,
        box=(box.name if box is not None and box.name else None) or "A stash-box",
        box_id=None if box is None else box.id,
        pressed=event.actor_kind == "user",
        filled=None if subject is None else fields_filled(subject, event.payload or None),
        whom=own,
        again=again,
        named=named,
        presser=presser if event.actor_kind == "user" else None,
    )


async def named_of_event(
    database: Database,
    event: LedgerEvent,
    kind: str,
    subject_id: str,
    viewer: Viewer | None = None,
) -> tuple[FilledField, ...] | None:
    box = event.object
    if box is None or not box.id:
        return None
    return await filled_named(
        database, kind, subject_id, box.id, at=event.at, stored=event.payload or None, viewer=viewer
    )


async def named_of_events(
    database: Database, events: Sequence[LedgerEvent]
) -> dict[str, tuple[FilledField, ...]]:
    out: dict[str, tuple[FilledField, ...]] = {}
    for event in events:
        if event.verb != "enriched" or event.object is None or event.object.kind != "box":
            continue
        about = next((one for one in event.subjects if one.kind in _KEPT_ANSWER), None)
        if about is None:
            continue
        named = await named_of_event(database, event, about.kind, about.id)
        if named:
            out[event.id] = named
    return out


async def linked_line(
    database: Database,
    own: Piece,
    row: Row,
    viewer: Viewer | None = None,
) -> Event:
    subject, local_id = Subject(own.kind or ""), own.id or ""
    box_id = str(row["box_id"])
    box = str(row["box"])
    run_at = row["run_at"]
    event = box_filled_in(
        at=int(row["at"]),
        box=box,
        box_id=box_id,
        pressed=_by_hand(row),
        filled=fields_filled(subject, row["applied"]),
        whom=own,
        named=None
        if run_at is None
        else await filled_named(
            database,
            subject.value,
            local_id,
            box_id,
            at=int(run_at),
            stored=row["applied"],
            viewer=viewer,
        ),
    )
    if run_at is not None:
        return event
    matching = await agreeing_with_box(database, subject.value, local_id, box_id, viewer)
    return replace(event, pieces=say.linked_before_recorded(box, matching, own))


_TAG_LINKED = """
SELECT b.name AS box, l.box_id AS box_id, l.fetched_at AS at,
       (SELECT r.automatic FROM enrichment_runs r
         WHERE r.subject = 'tag' AND r.local_id = l.tag_id AND r.box_id = l.box_id
         ORDER BY r.at DESC, r.id DESC LIMIT 1) AS automatic,
       (SELECT r.at FROM enrichment_runs r
         WHERE r.subject = 'tag' AND r.local_id = l.tag_id AND r.box_id = l.box_id
         ORDER BY r.at DESC, r.id DESC LIMIT 1) AS run_at,
       (SELECT r.applied FROM enrichment_runs r
         WHERE r.subject = 'tag' AND r.local_id = l.tag_id AND r.box_id = l.box_id
         ORDER BY r.at DESC, r.id DESC LIMIT 1) AS applied
  FROM tag_stash_box_links l
  JOIN stash_boxes b ON b.id = l.box_id
 WHERE l.tag_id = ?
"""

_SITE_LINKED = """
SELECT b.name AS box, l.box_id AS box_id, l.fetched_at AS at,
       (SELECT r.automatic FROM enrichment_runs r
         WHERE r.subject = 'site' AND r.local_id = l.site_id AND r.box_id = l.box_id
         ORDER BY r.at DESC, r.id DESC LIMIT 1) AS automatic,
       (SELECT r.at FROM enrichment_runs r
         WHERE r.subject = 'site' AND r.local_id = l.site_id AND r.box_id = l.box_id
         ORDER BY r.at DESC, r.id DESC LIMIT 1) AS run_at,
       (SELECT r.applied FROM enrichment_runs r
         WHERE r.subject = 'site' AND r.local_id = l.site_id AND r.box_id = l.box_id
         ORDER BY r.at DESC, r.id DESC LIMIT 1) AS applied
  FROM site_stash_box_links l
  JOIN stash_boxes b ON b.id = l.box_id
 WHERE l.site_id = ?
"""

_LINKED: Mapping[Subject, str] = {Subject.TAG: _TAG_LINKED, Subject.SITE: _SITE_LINKED}


async def thing_linked(database: Database, own: Piece, viewer: Viewer | None = None) -> list[Event]:
    rows = await database.fetch_all(_LINKED[Subject(own.kind or "")], (own.id,))
    return [await linked_line(database, own, row, viewer) for row in rows]


def runs_not_drawn(linked: Sequence[Event], drawn: Sequence[Event]) -> list[Event]:
    said = {one.box_id for one in drawn if one.kind == "enriched" and one.box_id}
    return [one for one in linked if one.box_id is None or one.box_id not in said]


def _by_hand(row: Row) -> bool | None:
    automatic = row["automatic"]
    return None if automatic is None else not bool(automatic)


_ROW_FIELDS = frozenset({"people", "tags", "site", "creator"})


def _filled_said(stored: object) -> list[str] | None:
    filled = fields_filled(Subject.ASSET, stored)
    return None if filled is None else [f"the {one}" for one in filled]


def _wrote(stored: object) -> tuple[str, ...]:
    return tuple(f"the {one}" for one in fields_filled(Subject.ASSET, stored, _ROW_FIELDS) or ())


BOX_OF_A_ROW = """
CASE WHEN link.source = 'stash_box' THEN (
  CASE WHEN link.box_id IS NOT NULL THEN (
    SELECT b.name FROM stash_boxes b WHERE b.id = link.box_id
  ) ELSE (
    SELECT CASE WHEN COUNT(*) = 1 THEN MIN(b.name) END
      FROM asset_stash_box_matches m
      JOIN stash_boxes b ON b.id = m.box_id
     WHERE m.asset_id = link.asset_id AND m.state = 'applied'
  ) END
) END"""


def files_of_filing(parameter: str, subject: str, row: Mapping[str, Any]) -> str:
    source = None if row["source"] is None else str(row["source"])
    box = None if row["box"] is None else str(row["box"])
    filing = Filing(
        parameter=parameter,
        subject=subject,
        source=source,
        day=None if row["day"] is None else int(row["day"]),
        box=box if source == BOX_SOURCE else None,
    )
    return f"/browse?{parameter}={quote(filing.value, safe='')}"


_BOXES_THAT_NAMED = splice(
    """
SELECT {{BOX}} AS box, COUNT(*) AS files
  FROM asset_people link
 WHERE link.asset_id IN (?*) AND link.person_id = ? AND link.source = 'stash_box'
 GROUP BY box
""",
    BOX=BOX_OF_A_ROW,
)
_BOX_TABLES = (
    "SELECT name FROM sqlite_master WHERE type = 'table'"
    " AND name IN ('asset_stash_box_matches', 'stash_boxes')"
)
_FILES_PER_READ = 500


async def boxes_that_named(
    database: Database, person_id: str, asset_ids: Sequence[str]
) -> list[str]:
    present = {str(row["name"]) for row in await database.fetch_all(_BOX_TABLES)}
    if not stash_box_tables_in(present):
        return []
    counted: dict[str, int] = {}
    wanted = list(dict.fromkeys(asset_ids))
    for begin in range(0, len(wanted), _FILES_PER_READ):
        query, params = in_clause(_BOXES_THAT_NAMED, wanted[begin : begin + _FILES_PER_READ])
        for row in await database.fetch_all(query, [*params, person_id]):
            if row["box"] is not None:
                name = str(row["box"])
                counted[name] = counted.get(name, 0) + int(row["files"])
    return sorted(counted, key=lambda name: (-counted[name], name.casefold()))


def stash_box_tables_in(present: set[str]) -> bool:
    return {"asset_stash_box_matches", "stash_boxes"} <= present
