# SPDX-License-Identifier: AGPL-3.0-or-later
"""The event ledger's acts as History lines, each drawn once."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, cast

from sift.kernel.access import sentences as say
from sift.kernel.access.history_actors import _actor_of_act, _names_of, _Who
from sift.kernel.access.history_boxes import enriched_by_box, named_of_event
from sift.kernel.access.history_line import (
    DEFAULT_LIMIT,
    VIAS,
    Actor,
    Detail,
    Event,
    Link,
    Undo,
    by_of,
    link_of_piece,
    piece_of,
)
from sift.kernel.access.history_reads import _text_or_none
from sift.kernel.access.history_removals import removals_named
from sift.kernel.access.history_thing_acts import (
    DOWNLOADED_FROM,
    DownloadDay,
    acts_of_thing,
    download_days,
)
from sift.kernel.access.history_unshown import unshown_unnamed
from sift.kernel.access.sentences import LINKED_KINDS as _LINKED_KINDS_OF
from sift.kernel.access.sentences import SIFT, Line, Piece, Said
from sift.kernel.access.sentences_things import files_listed, things_said
from sift.kernel.access.viewer import Viewer
from sift.kernel.db import Database, Row, point_read
from sift.kernel.ledger import taken_back_sort

# At module level, unlike `LEDGER_QUEUE` in `ledger_events`: the vocabulary imports nothing.
from sift.kernel.vocabulary import Subject as LedgerSubject

if TYPE_CHECKING:  # pragma: no cover
    from sift.kernel.access.history_events import LedgerEvent
    from sift.kernel.vocabulary import SubjectKind


#: Who made each share: `acl_grants` records only who a grant is for, never its maker.
_SHARES_MADE = """
SELECT d.object_id AS user_id, d.actor_kind AS actor_kind, d.actor_id AS actor_id,
       d.user_id AS by_user, d.decided_at AS at
  FROM workbench_decision_subjects s
  JOIN workbench_decisions d ON d.id = s.decision_id
 WHERE s.kind = ? AND s.subject_id = ? AND d.verb IN ('shared', 'restricted')
   AND d.object_kind IN ('login', 'guest_group')
 ORDER BY d.decided_at ASC, d.id ASC
"""

#: A grant and its event are written in one transaction from two reads of the clock.
_SHARE_CLOCK_SLACK = 2


def granted_to(grant: Row) -> Piece:
    """The guest or the group a grant is for, as a way to the pane that lists them."""
    kind = say.GUEST_GROUP if grant["to_group"] else "login"
    return say.thing(kind, str(grant["user_id"]), str(grant["username"]), href=say.USERS_PANE[kind])


async def share_makers(
    database: Database, viewer: Viewer, kind: str, subject_id: str, grants: Sequence[Row]
) -> list[tuple[Actor, str | None]]:
    """Who made each of these grants, in their order: the actor and the name a history gives it."""
    unknown: tuple[Actor, str | None] = (Actor.SOMEBODY, None)
    if not grants:
        return []
    recorded = len(list(await database.fetch_all(_LEDGER_TABLES))) == 2
    made = list(await database.fetch_all(_SHARES_MADE, (kind, subject_id))) if recorded else []
    who = _Who(
        viewer=viewer,
        names=await _names_of(
            database, [str(one["by_user"]) for one in made if one["by_user"] is not None]
        ),
    )
    answers: list[tuple[Actor, str | None]] = []
    for grant in grants:
        at = int(grant["created_at"]) + _SHARE_CLOCK_SLACK
        found = [
            one
            for one in made
            if str(one["user_id"]) == str(grant["user_id"]) and int(one["at"]) <= at
        ]
        if not found:
            answers.append(unknown)
            continue
        last = found[-1]
        answers.append(
            _actor_of_act(
                _text_or_none(last["actor_kind"]),
                _text_or_none(last["actor_id"]),
                _text_or_none(last["by_user"]),
                who,
            )
        )
    return answers


# --- The ledger's own events: one line per act, drawn only where no other source draws it.


#: The verbs a link table already draws; an event with one is dropped while its row stands.
LINK_VERBS = frozenset({"linked", "filed", "named", "shared", "restricted"})

#: The pages that count their links, where an object-side link belongs to the counted source.
COUNTED_ON_ITS_PAGE = frozenset({"person", "tag", "site"})

#: Acts whose line names what the event was about; a delete's file name exists nowhere else.
_SAID_FROM_SUBJECTS = frozenset({"deleted"})

#: Which of a file's links are still there; a site is two hops, through the username.
_STILL_LINKED = point_read(
    "history.still_linked",
    """
SELECT 'person' AS kind, person_id AS id FROM asset_people WHERE asset_id = :subject
 UNION ALL
SELECT 'tag' AS kind, tag_id AS id FROM asset_tags WHERE asset_id = :subject
 UNION ALL
SELECT 'site' AS kind, ac.site_id AS id
  FROM asset_usernames link
  JOIN usernames ac ON ac.id = link.username_id
 WHERE link.asset_id = :subject AND ac.site_id IS NOT NULL
""",
)

#: Apart from the statement above because it serves every kind of page, not only a file.
_STILL_GRANTED = point_read(
    "history.still_granted",
    "SELECT subject_user_id AS id FROM acl_grants WHERE object_type = :type AND object_id = :subject",
)

#: What was shared with whom, kept from whom, or asked for by whom: an admin's to read.
SHARING_VERBS: frozenset[str] = frozenset(
    {"shared", "unshared", "restricted", "unrestricted", "swap_declined", "swap_put_back"}
)

#: A save, a wall sent, and a request for a swap asked or withdrawn: the user's own and an
#: admin's to read.
OWN_VERBS: frozenset[str] = frozenset({"saved", "wall_sent", "swap_asked", "swap_withdrawn"})

_EVENT_KINDS: Mapping[str, str] = {
    "added": "added",
    "removed": "removed",
    "renamed": "renamed",
    "named": "named",
    "filed": "filed",
    "moved": "moved",
    "unlinked": "removed",
    "hidden": "hidden",
    "revealed": "revealed",
    "shared": "shared",
    "unshared": "shared",
    "restricted": "shared",
    "unrestricted": "shared",
    "kept_local": "kept_local",
    "kept_from_swaps": "kept_from_swaps",
    "allowed_in_swaps": "allowed_in_swaps",
    "allowed": "allowed",
    "merged": "merged",
    "edited": "edited",
    "enriched": "enriched",
    "asked": "asked",
    "scanned": "scanned",
    "face_run": "face_run",
    "produced": "copied_from",
    "deleted": "deleted",
    "forgot": "deleted",
    "decided": "decided",
    "downloaded": "downloaded",
    "download_failed": "download_failed",
    "saved": "saved",
    "wall_sent": "wall_sent",
    "paused": "paused",
    "resumed": "resumed",
    "cookies_saved": "cookies_saved",
    "cookies_replaced": "cookies_replaced",
    "cookies_forgotten": "cookies_forgotten",
    "canceled": "canceled",
    "ran": "ran",
    "pressed": "pressed",
    "song_named": "song_named",
    "swap_started": "swap_started",
    "swap_ended": "swap_ended",
    "swap_undone": "swap_undone",
    "swap_asked": "swap_asked",
    "swap_withdrawn": "swap_withdrawn",
    "swap_declined": "swap_declined",
    "swap_put_back": "swap_put_back",
    "restored": "restored",
    "adopted": "adopted",
    "sharing_turned_on": "sharing_turned_on",
    "sharing_turned_off": "sharing_turned_off",
    "start_with_windows_on": "start_with_windows_on",
    "start_with_windows_off": "start_with_windows_off",
    "firewall_opened": "firewall_opened",
    "storage_moved": "storage_moved",
    "update_started": "update_started",
    "library_opened": "library_opened",
    "restarted": "restarted",
    "signed_in_outside": "signed_in_outside",
    "recounted": "ran",
}

_LINKED_KINDS: Mapping[str, str] = {
    "person": "named",
    "tag": "tagged",
    "site": "filed",
}


#: Asked by the source itself: a guard a caller must remember is missing on the next history.
_LEDGER_TABLES = (
    "SELECT name FROM sqlite_master WHERE type = 'table'"
    " AND name IN ('workbench_decisions', 'workbench_decision_subjects')"
)


_STILL_A_COPY = "SELECT asset_id AS id FROM produced_files WHERE asset_id = :subject"
_STILL_COPIED = "SELECT asset_id AS id FROM produced_files WHERE source_asset_id = :subject"

_ONE_TABLE = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?"


async def _has_table(database: Database, name: str) -> bool:
    """Whether a feature's table is registered in this database."""
    return await database.fetch_one(_ONE_TABLE, (name,)) is not None


async def _links_that_stand(
    database: Database, *, kind: str, subject_id: str, grants_as: str | None
) -> set[tuple[str, str]]:
    """Every link this thing still has, as (what kind of thing it was made to, its id)."""
    standing: set[tuple[str, str]] = set()
    if kind == "asset":
        for row in await database.fetch_all(_STILL_LINKED, {"subject": subject_id}):
            standing.add((str(row["kind"]), str(row["id"])))
        # A copy whose row stands is drawn from `produced_files`; guarded, as that table is a
        # feature's.
        if await _has_table(database, "produced_files"):
            for statement in (_STILL_A_COPY, _STILL_COPIED):
                for row in await database.fetch_all(statement, {"subject": subject_id}):
                    standing.add(("produced", str(row["id"])))
    if grants_as is not None:
        for row in await database.fetch_all(
            _STILL_GRANTED, {"type": grants_as, "subject": subject_id}
        ):
            standing.add(("login", str(row["id"])))
    return standing


def _drawn_elsewhere(
    event: LedgerEvent,
    *,
    viewer: Viewer,
    standing: set[tuple[str, str]],
    ledger_queue: str,
    about: tuple[str, str] | None = None,
    box_said: bool = False,
    from_object: bool = False,
) -> bool:
    """Whether some other source already says this, in which case the event is not drawn."""
    if about is not None and box_said and event.verb == "enriched" and event.object is None:
        return True
    if event.queue != ledger_queue:
        return not (about is None and from_object and event.reversed_at is None)
    if event.verb == "added":
        return True
    # A download is said by the downloads source on the file's own page; kept for the Site's page.
    if event.verb == "downloaded" and about is None:
        return True
    # A press and a look for faces are said by the file's own pass and face lines.
    if event.verb in ("pressed", "face_run") and about is None:
        return True
    if (
        event.verb in LINK_VERBS
        and event.object is not None
        and (event.object.kind, event.object.id) in standing
    ):
        return True
    if event.verb in ("hidden", "revealed") and event.user_id != viewer.id:
        return True
    # The user's own and an admin's to read, as the save log is.
    if event.verb in OWN_VERBS and event.user_id != viewer.id and not viewer.is_admin:
        return True
    return event.verb in SHARING_VERBS and not viewer.is_admin


def _given_key(event: LedgerEvent) -> tuple[object, ...]:
    """What makes two given receipts one act: the verb, the queue, who, and the song it gave."""
    return (
        event.verb,
        event.queue,
        event.actor_kind,
        event.actor_id,
        say.payload_of(event.payload).get("song"),
    )


def _receipts_given_together(
    events: list[LedgerEvent],
    *,
    is_given: Callable[[LedgerEvent], bool],
    gap: int,
) -> list[LedgerEvent]:
    """Receipts this page gave (it is their object), one line per act rather than one per file."""
    folded: list[LedgerEvent] = []
    for one in events:
        last = folded[-1] if folded else None
        if (
            last is not None
            and is_given(one)
            and is_given(last)
            and _given_key(one) == _given_key(last)
            and last.at - one.at <= gap
        ):
            seen = {(thing.kind, thing.id) for thing in last.subjects}
            extra = tuple(thing for thing in one.subjects if (thing.kind, thing.id) not in seen)
            folded[-1] = replace(last, subjects=(*last.subjects, *extra))
            continue
        folded.append(one)
    return folded


def _said_about(
    event: LedgerEvent,
    here: str,
    who: _Who,
    own: Piece,
    about_kind: str | None = None,
    *,
    from_object: bool = False,
    counted: bool = False,
) -> Said:
    """The line for one event, with what it was written down about read out of its payload;
    `counted`: said by its count of files rather than by what it named."""
    actor, name = _ledger_actor(event, who)
    return say.event_said(
        event.verb or "",
        by=by_of(actor, name) or SIFT,
        here=here,
        own=own,
        task=_ledger_task(event),
        subjects=[
            LedgerSubject(kind=cast("SubjectKind", one.kind), id=one.id, name=one.name)
            for one in event.subjects
        ],
        about_kind=about_kind,
        object_kind=None if event.object is None else event.object.kind,
        object_id=None if event.object is None else event.object.id,
        object_name=None if event.object is None else event.object.name,
        title=event.title,
        from_object=from_object,
        payload=say.payload_of(event.payload),
        count=event.count if counted else None,
        counted="files" if counted else None,
    )


def _ledger_task(event: LedgerEvent) -> str | None:
    """Which task took an act Sift recorded, in the task's own word, or None."""
    if event.actor_kind not in (None, "sift"):
        return None
    return event.actor_id


@dataclass(frozen=True, slots=True)
class Lent:
    """Who did a dropped ledger event, and when, for the link row that still stands."""

    actor: Actor
    name: str | None
    at: int


def _ledger_actor(event: LedgerEvent, who: _Who) -> tuple[Actor, str | None]:
    """Who took an act, in the words a history says it in."""
    return _actor_of_act(event.actor_kind, event.actor_id, event.user_id, who)


_LEDGER_KIND_OF_LINK: Mapping[str, str] = {link: kind for kind, link in _LINKED_KINDS_OF.items()}


def _resolved(
    line: Line,
    present: Mapping[tuple[str, str], str],
    unshown: frozenset[tuple[str, str]] = frozenset(),
    *,
    own: Piece,
    ended: bool = False,
) -> Line:
    """A line's things as ways to them, or plain words where there is nowhere to go: a deleted
    thing says so, unless this act is what `ended` it. The page's `own` thing and the User who
    acted are there by the page and by the read that named them."""
    out: list[Piece] = []
    for at, one in enumerate(line):
        if one.rest:
            rest = _resolved(one.rest, present, unshown, own=own, ended=ended)
            out.append(replace(one, rest=rest))
            continue
        actor = at == 0 and one.kind == "login"
        if one.kind is None or one.gone or actor or (one.kind, one.id) == (own.kind, own.id):
            out.append(one)
            continue
        ledger_kind = _LEDGER_KIND_OF_LINK.get(one.kind, one.kind)
        if (ledger_kind, one.id or "") in unshown:
            out.append(Piece(one.text))
            continue
        address = present.get((ledger_kind, one.id or ""))
        if address is None:
            named = one.text not in (say.A_THING.get(ledger_kind), say.A_GONE.get(ledger_kind))
            deleted = named and not ended and ledger_kind in say.DELETED_KINDS
            out.append(Piece(say.since_deleted(one.text) if deleted else one.text))
        elif ledger_kind == "folder":
            out.append(replace(one, href=say.files_in_folder(address)))
        elif ledger_kind == "download":
            out.append(replace(one, href=say.download_row(one.id or "")))
        else:
            out.append(one)
    return say.said(*out)


async def ledger_events(
    database: Database,
    viewer: Viewer,
    *,
    here: str,
    kind: str,
    subject_id: str,
    grants_as: str | None = None,
    limit: int = DEFAULT_LIMIT,
    box_said: bool = False,
    name_now: str | None = None,
    lent: dict[tuple[str, str], Lent] | None = None,
    own: Piece,
) -> list[Event]:
    """Everything the ledger recorded about one thing, said in this history's own voice. `own` is
    that thing by name, as every line on its page says it."""
    from sift.kernel.access.history_events import events_of_asset
    from sift.kernel.vocabulary import LEDGER_QUEUE

    if len(list(await database.fetch_all(_LEDGER_TABLES))) != 2:
        return []
    standing = await _links_that_stand(
        database, kind=kind, subject_id=subject_id, grants_as=grants_as
    )
    on_object = _on_object_of(kind, subject_id)

    def is_line(one: LedgerEvent) -> bool:
        return not _drawn_elsewhere(
            one,
            viewer=viewer,
            standing=standing,
            ledger_queue=LEDGER_QUEUE,
            about=None if kind == "asset" else (kind, subject_id),
            box_said=box_said,
            from_object=on_object(one),
        )

    downloads: list[DownloadDay] = []
    if kind == "asset":
        found = await events_of_asset(database, viewer, subject_id, limit=limit)
        drawn = [one for one in found if is_line(one)]
    else:
        if kind == DOWNLOADED_FROM:
            downloads = await download_days(database, viewer, subject_id, days=limit)
        found = drawn = await _lines_of_thing(
            database, viewer, kind, subject_id, is_line=is_line, days=downloads, limit=limit
        )
    if not found and not downloads:
        return []
    drawn = await _with_subjects(database, viewer, drawn, kind, subject_id, on_object)
    drawn = await removals_named(database, drawn, subject_id if kind == "asset" else None)
    drawn = _copies_not_standing(drawn, standing, subject_id, on_object)
    drawn, unshown = await unshown_unnamed(database, viewer, drawn)
    present = await _present_of(database, drawn, on_object)
    who = await _ledger_who(database, viewer, found, drawn, downloads, standing, lent)

    said = await _said_oldest_first(
        database,
        drawn,
        kind=kind,
        subject_id=subject_id,
        here=here,
        who=who,
        present=present,
        name_now=name_now,
        on_object=on_object,
        viewer=viewer,
        unshown=unshown,
        own=own,
    )
    return [*said, *await _downloads_said(database, downloads, here, who, own)]


async def _lines_of_thing(
    database: Database,
    viewer: Viewer,
    kind: str,
    subject_id: str,
    *,
    is_line: Callable[[LedgerEvent], bool],
    days: Sequence[DownloadDay],
    limit: int,
) -> list[LedgerEvent]:
    """The newest `limit` acts on this page's thing that are lines of its own, newest first: read
    on past an act another source says, and no further back than its days of downloads fill."""
    asked = limit
    while True:
        found = await acts_of_thing(
            database,
            viewer,
            cast("SubjectKind", kind),
            subject_id,
            elsewhere=(LINK_VERBS if kind in COUNTED_ON_ITS_PAGE else frozenset())
            | {"added", "downloaded"},
            since=days[limit - 1].last if len(days) >= limit else 0,
            limit=asked,
        )
        lines = [one for one in found if is_line(one)]
        if len(lines) >= limit or len(found) < asked:
            return lines[:limit]
        asked *= 4


def _on_object_of(kind: str, subject_id: str) -> Callable[[LedgerEvent], bool]:
    """Whether an event was done WITH this page's thing, so its line reads from the object side."""

    def on_object(one: LedgerEvent) -> bool:
        return one.object is not None and (one.object.kind, one.object.id) == (kind, subject_id)

    return on_object


async def _with_subjects(
    database: Database,
    viewer: Viewer,
    drawn: list[LedgerEvent],
    kind: str,
    subject_id: str,
    on_object: Callable[[LedgerEvent], bool],
) -> list[LedgerEvent]:
    """The events whose line names what they named, with those subjects read in. A press on many
    files names a page of those this viewer may see (`press_files`)."""
    from sift.kernel.access.history_events import (
        FEED_FOLD_GAP,
        is_press,
        press_files,
        subjects_of,
    )
    from sift.kernel.vocabulary import LEDGER_QUEUE

    asked = [one.id for one in drawn if one.verb in _SAID_FROM_SUBJECTS or on_object(one)]
    if asked:
        pressed = {one.id for one in drawn if is_press(one)}
        named = await subjects_of(database, [one for one in asked if one not in pressed])
        counted: dict[str, int] = {}
        for event_id in pressed & set(asked):
            named[event_id], counted[event_id] = await press_files(database, viewer, event_id)
        drawn = [
            replace(
                one,
                subjects=tuple(
                    thing
                    for thing in named.get(one.id, ())
                    if not on_object(one) or (thing.kind, thing.id) != (kind, subject_id)
                ),
                # A press counts the files this viewer may see, not the files it named.
                count=counted.get(one.id, one.count),
            )
            if one.verb in _SAID_FROM_SUBJECTS or on_object(one)
            else one
            for one in drawn
        ]
        drawn = _receipts_given_together(
            drawn,
            is_given=lambda one: on_object(one) and one.queue != LEDGER_QUEUE,
            gap=FEED_FOLD_GAP,
        )
    return drawn


def _press_line(
    one: LedgerEvent,
    actor: Actor,
    actor_name: str | None,
    here: str,
    who: _Who,
    present: Mapping[tuple[str, str], str],
    own: Piece,
) -> Event:
    """A press on many files, on the page of what it was done with: one counted act ("You added
    149 files to Beach"), the first page of the files this viewer may see under "Show each"."""
    files = one.count or 0
    said = _said_about(
        replace(one, subjects=()), here, who, own, None, from_object=True, counted=True
    )
    links = tuple(
        Link(
            kind="asset",
            id=thing.id,
            name=thing.name or say.A_THING["asset"],
            gone=("asset", thing.id) not in present,
        )
        for thing in one.subjects
    )
    return Event(
        at=one.at,
        actor=actor,
        actor_name=actor_name,
        kind=_event_kind(one),
        pieces=_resolved(said.pieces, present, own=own),
        detail=(Detail(kind="asset", words=files_listed(len(links), files), links=links),),
        via=_ledger_via(one),
        press=(one.id, files),
    )


def _copies_not_standing(
    drawn: list[LedgerEvent],
    standing: set[tuple[str, str]],
    subject_id: str,
    on_object: Callable[[LedgerEvent], bool],
) -> list[LedgerEvent]:
    """Without a copy whose row still stands: the row draws it."""
    drawn = [
        one
        for one in drawn
        if one.verb != "produced"
        or not (
            ("produced", subject_id) in standing
            if not on_object(one)
            else any(("produced", thing.id) in standing for thing in one.subjects)
        )
    ]
    return drawn


async def _present_of(
    database: Database, drawn: list[LedgerEvent], on_object: Callable[[LedgerEvent], bool]
) -> dict[tuple[str, str], str]:
    """Which of the things the lines name are still there to link to."""
    from sift.kernel.access.history_events import subjects_present

    wanted: dict[str, list[str]] = {}
    for one in drawn:
        if one.object is not None:
            wanted.setdefault(one.object.kind, []).append(one.object.id)
        if on_object(one):
            for thing in one.subjects:
                wanted.setdefault(thing.kind, []).append(thing.id)
    present = await subjects_present(database, wanted) if wanted else {}
    return present


async def _ledger_who(
    database: Database,
    viewer: Viewer,
    found: list[LedgerEvent],
    drawn: list[LedgerEvent],
    downloads: Sequence[DownloadDay],
    standing: set[tuple[str, str]],
    lent: dict[tuple[str, str], Lent] | None,
) -> _Who:
    """The users who took the drawn acts, and what the dropped acts lend their link rows."""
    from sift.kernel.vocabulary import LEDGER_QUEUE

    standing_acts = (
        [
            (one.object, one)
            for one in found
            if one.queue == LEDGER_QUEUE
            and one.verb in LINK_VERBS
            and one.object is not None
            and (one.object.kind, one.object.id) in standing
        ]
        if lent is not None
        else []
    )
    who = _Who(
        viewer=viewer,
        names=await _names_of(
            database,
            [
                actor_id
                for actor_kind, actor_id in (
                    *((one.actor_kind, one.actor_id) for one in drawn),
                    *((one.actor_kind, one.actor_id) for one in downloads),
                    *((act.actor_kind, act.actor_id) for _thing, act in standing_acts),
                )
                if actor_kind == "user" and actor_id
            ],
        ),
    )
    if lent is not None:
        for thing, one in standing_acts:
            actor, actor_name = _ledger_actor(one, who)
            lent.setdefault((thing.kind, thing.id), Lent(actor, actor_name, one.at))
    return who


async def _said_oldest_first(
    database: Database,
    drawn: list[LedgerEvent],
    *,
    kind: str,
    subject_id: str,
    here: str,
    who: _Who,
    present: Mapping[tuple[str, str], str],
    name_now: str | None,
    on_object: Callable[[LedgerEvent], bool],
    own: Piece,
    viewer: Viewer | None = None,
    unshown: frozenset[tuple[str, str]] = frozenset(),
) -> list[Event]:
    """Each drawn event as a line, oldest first, so same-second events keep their order."""
    from sift.kernel.access.history_events import is_press

    first, taken = await _firsts_and_merged(database, drawn, kind, subject_id, name_now, on_object)
    undone = _undos(drawn, kind, viewer)
    events: list[Event] = []
    for one in reversed(drawn):
        if one.verb == "enriched" and one.object is not None and one.object.kind == "box":
            # One helper draws every box line, so an event and a link table cannot say one press two
            # ways.
            pressed_first = first.get(one.object.id)
            events.append(
                enriched_by_box(
                    one,
                    own,
                    again=pressed_first is not None and pressed_first != one.id,
                    named=await named_of_event(database, one, kind, subject_id, viewer),
                    presser=_ledger_actor(one, who),
                )
            )
            continue
        actor, actor_name = _ledger_actor(one, who)
        # A press this viewer sees one file of names that file, as a line about one file does.
        if on_object(one) and is_press(one) and not (one.count == 1 and len(one.subjects) == 1):
            events.append(
                replace(
                    _press_line(one, actor, actor_name, here, who, present, own),
                    undo=undone.get(one.id),
                    reversed=one.reversed_at is not None and _sort_of(one, kind) is not None,
                )
            )
            continue
        said = _said_about(
            one, here, who, own, None if kind == "asset" else kind, from_object=on_object(one)
        )
        ended = (one.verb or "") in say.ENDS_ITS_THING
        line = _resolved(said.pieces, present, unshown, own=own, ended=ended)
        events.append(
            Event(
                at=one.at,
                actor=actor,
                actor_name=actor_name,
                kind=_event_kind(one),
                pieces=line if one.id not in taken else say.as_then(line, taken[one.id], own),
                detail=_folded_detail(said.folded) + details_of(said.groups),
                via=_ledger_via(one),
                undo=undone.get(one.id),
                reversed=one.reversed_at is not None and _sort_of(one, kind) is not None,
            )
        )
    return events


def _sort_of(one: LedgerEvent, kind: str) -> str | None:
    return taken_back_sort(
        kind, one.verb, one.payload, None if one.object is None else one.object.kind
    )


def _undos(drawn: Sequence[LedgerEvent], kind: str, viewer: Viewer | None) -> dict[str, Undo]:
    """The acts an admin may take back here, by id: the newest standing act of each sort."""
    if viewer is None or not viewer.is_admin:
        return {}
    newest: dict[str, LedgerEvent] = {}
    for one in drawn:
        sort = _sort_of(one, kind)
        if sort is None or one.reversed_at is not None:
            continue
        held = newest.get(sort)
        if held is None or (one.at, one.id) > (held.at, held.id):
            newest[sort] = one
    # A tag has only its rename; a Photo Set's every sort goes back through one route.
    undo_kind = "tag_rename" if kind == "tag" else f"{kind}_change"
    return {one.id: Undo(kind=undo_kind, id=one.id) for one in newest.values()}


async def _firsts_and_merged(
    database: Database,
    drawn: list[LedgerEvent],
    kind: str,
    subject_id: str,
    name_now: str | None,
    on_object: Callable[[LedgerEvent], bool],
) -> tuple[Mapping[str, str], Mapping[str, str]]:
    """Each box's first press about this thing, and whose act each was where it was merged in."""
    from sift.kernel.access.history_events import first_presses

    first = (
        await first_presses(database, kind, subject_id)
        if any(one.verb == "enriched" for one in drawn)
        else {}
    )
    taken = (
        await _taken_as(
            database,
            drawn,
            kind=kind,
            subject_id=subject_id,
            name_now=name_now,
            on_object=on_object,
        )
        if kind != "asset"
        else {}
    )
    return first, taken


async def _taken_as(
    database: Database,
    drawn: Sequence[LedgerEvent],
    *,
    kind: str,
    subject_id: str,
    name_now: str | None,
    on_object: Callable[[LedgerEvent], bool],
) -> dict[str, str]:
    """Which lines were acts on somebody merged into this page, and the name each was taken as."""
    from sift.kernel.access.history_events import subjects_of

    merged_in = {
        thing.name.casefold()
        for one in drawn
        if one.verb == "merged" and on_object(one)
        for thing in one.subjects
        if thing.name
    }
    if name_now is not None:
        merged_in.discard(name_now.casefold())
    if not merged_in:
        return {}
    named = await subjects_of(database, [one.id for one in drawn if not on_object(one)])
    taken: dict[str, str] = {}
    for one in drawn:
        if one.verb in _NOT_TAKEN_AS:
            continue
        if on_object(one):
            then = None if one.object is None else one.object.name
        else:
            then = next(
                (
                    thing.name
                    for thing in named.get(one.id, ())
                    if (thing.kind, thing.id) == (kind, subject_id)
                ),
                None,
            )
        if then and then.casefold() in merged_in:
            taken[one.id] = then
    return taken


_NOT_TAKEN_AS = frozenset({"merged", "renamed"})


async def _downloads_said(
    database: Database, days: Sequence[DownloadDay], here: str, who: _Who, own: Piece
) -> list[Event]:
    """One line per day of downloads, counting its files and opening to them, a page at a time;
    oldest first."""
    from sift.kernel.access.history_events import subjects_present

    present = await subjects_present(
        database, {"asset": [thing.id for one in days for thing in one.things]}
    )
    events: list[Event] = []
    for one in reversed(days):
        actor, actor_name = _actor_of_act(one.actor_kind, one.actor_id, None, who)
        files = tuple(
            Link(
                kind="asset",
                id=thing.id,
                name=say.name_of("asset", thing.name),
                gone=("asset", thing.id) not in present,
            )
            for thing in one.things
        )
        pieces = [
            Piece(say.since_deleted(file.name)) if file.gone else piece_of(file) for file in files
        ]
        what = things_said("asset", pieces, one.files)
        several = one.files > 1
        events.append(
            Event(
                at=one.last,
                actor=actor,
                actor_name=actor_name,
                kind=_EVENT_KINDS["downloaded"],
                pieces=say.downloads_folded(by_of(actor, actor_name) or SIFT, what, here, own),
                detail=(
                    (Detail(kind="asset", words=files_listed(len(files), one.files), links=files),)
                    if several
                    else ()
                ),
                via=_via_of(one.actor_kind, one.actor_id),
                since=one.first if several else None,
                press=(one.id, one.files) if several else None,
            )
        )
    return events


def details_of(groups: Sequence[say.Group]) -> tuple[Detail, ...]:
    """What a line is about and does not say, as the groups its "Show each" opens to."""
    return tuple(
        Detail(kind=one.kind, words=one.words, links=tuple(link_of_piece(t) for t in one.things))
        for one in groups
    )


def _folded_detail(folded: tuple[str, tuple[str, ...]] | None) -> tuple[Detail, ...]:
    """A counted line's members as the one group its "Show each" opens to."""
    if folded is None:
        return ()
    words, members = folded
    return (
        Detail(
            kind="field",
            words=words,
            links=tuple(Link(kind="field", id=one, name=one) for one in members),
        ),
    )


def _event_kind(event: LedgerEvent) -> str:
    """Which mark one event wears. A link says what it was made TO."""
    if event.verb == "linked":
        return _LINKED_KINDS.get("" if event.object is None else event.object.kind, "added")
    return _EVENT_KINDS.get(event.verb or "", "decided")


def _ledger_via(event: LedgerEvent) -> str | None:
    """Which pass did it, in the `enriched:` filter's own words, or None where it was not a pass."""
    return _via_of(event.actor_kind, event.actor_id)


def _via_of(actor_kind: str | None, actor_id: str | None) -> str | None:
    if actor_kind not in (None, "sift"):
        return None
    return actor_id if actor_id in VIAS else None
