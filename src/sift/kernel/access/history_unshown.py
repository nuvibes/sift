# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a History line may not name to this viewer: each thing they may not be shown said in a
stranger's words, and a folder by its name alone."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING

from sift.kernel.access import sentences as say
from sift.kernel.access.history_line import Event, Link, without_paths
from sift.kernel.access.kept_counts import with_a_file
from sift.kernel.access.sentences import A_THING, KIND_BEFORE, Line, Piece
from sift.kernel.access.viewer import Viewer
from sift.kernel.db import Database, in_clause
from sift.kernel.sql_splice import splice
from sift.kernel.where import folder_said

if TYPE_CHECKING:  # pragma: no cover
    from sift.kernel.access.history_events import LedgerEvent, Thing
    from sift.kernel.access.repository import Repository

_SHOWN_OF = splice(
    "SELECT object_id FROM {{KEPT}}"
    " WHERE user_id = ? AND kind = ? AND permitted > 0 AND object_id IN (?*)",
    KEPT=with_a_file(),
)


async def shown_of(
    database: Database, viewer: Viewer | None, kind: str, ids: Sequence[str]
) -> set[str]:
    """Which of these things the viewer may be shown: every one for an admin, or with no viewer."""
    wanted = sorted(set(ids))
    if viewer is None or viewer.is_admin or not wanted:
        return set(wanted)
    statement, values = in_clause(_SHOWN_OF, wanted)
    rows = await database.fetch_all(statement, [viewer.id, kind, *values])
    return {str(row["object_id"]) for row in rows}


_COUNTED_KINDS = ("person", "tag", "site", "username", "collection", "photo_set", "song")

#: A guest's own Collection: an admin is told of it on asking and by no list, so their History
#: counts it and does not name it.
_A_GUESTS_OWN = (
    "SELECT c.id FROM collections c JOIN users u ON u.id = c.owner_id"
    " WHERE u.role <> 'admin' AND c.id IN (?*)"
)


async def guests_own(database: Database, ids: Sequence[str]) -> set[str]:
    """Which of these Collections are a guest's own."""
    statement, values = in_clause(_A_GUESTS_OWN, sorted(set(ids)))
    return {str(row["id"]) for row in await database.fetch_all(statement, values)}


async def unshown_unnamed(
    database: Database, viewer: Viewer, drawn: list[LedgerEvent]
) -> tuple[list[LedgerEvent], frozenset[tuple[str, str]]]:
    """The events with each thing this viewer may not be shown left nameless, and those things."""
    wanted: dict[str, set[str]] = {}
    counted = ("collection",) if viewer.is_admin else _COUNTED_KINDS
    for one in drawn:
        for thing in (one.object, *one.subjects):
            if thing is not None and thing.kind in counted and thing.id:
                wanted.setdefault(thing.kind, set()).add(thing.id)
    unshown: set[tuple[str, str]] = set()
    for kind, ids in wanted.items():
        if viewer.is_admin:
            unshown |= {(kind, one) for one in await guests_own(database, sorted(ids))}
            continue
        seen = await shown_of(database, viewer, kind, sorted(ids))
        unshown |= {(kind, one) for one in ids - seen}
    if not unshown:
        return drawn, frozenset()

    def nameless(thing: Thing) -> Thing:
        return replace(thing, name=None) if (thing.kind, thing.id) in unshown else thing

    return [
        replace(
            one,
            object=None if one.object is None else nameless(one.object),
            subjects=tuple(map(nameless, one.subjects)),
        )
        for one in drawn
    ], frozenset(unshown)


_FOLDER_PLACES = "SELECT id, root_id, rel_path FROM folders WHERE id IN (?*)"
#: Kinds whose page is an admin's screen (the Downloads queue, Organize, the users); a count keeps
#: its words.
_AN_ADMINS_PAGE = ("download", "face_pile", "faces", "login", "guest_group")


async def _unshown_of(
    database: Database, access: Repository | None, viewer: Viewer, wanted: Mapping[str, set[str]]
) -> set[tuple[str, str]]:
    """Which of these things the viewer may not be shown; a folder by `kernel.where`'s rule."""
    from sift.kernel.access.history_sources import _folders_seen  # it imports this module

    unshown: set[tuple[str, str]] = set()
    for kind, ids in wanted.items():
        if kind in _AN_ADMINS_PAGE:
            unshown |= {(kind, one) for one in ids}
            continue
        if kind != "folder":
            shown = await shown_of(database, viewer, kind, list(ids))
            unshown |= {(kind, one) for one in ids - shown}
            continue
        statement, values = in_clause(_FOLDER_PLACES, sorted(ids))
        places = {str(row["id"]): row for row in await database.fetch_all(statement, values)}
        named = [(str(row["root_id"]), str(row["rel_path"])) for row in places.values()]
        seen = {} if access is None else await _folders_seen(access, viewer, named)
        for one in ids:
            row = places.get(one)
            path = "" if row is None else str(row["rel_path"])
            if row is None or folder_said(path, seen=seen.get(str(row["root_id"]), ())) != path:
                unshown.add((kind, one))
    return unshown


def _nameless(line: Line, unshown: set[tuple[str, str]]) -> Line:
    """The line with each unshown thing in a stranger's words, its kind said once."""
    out: list[say.Piece] = []
    for one in line:
        if one.rest:
            out.append(replace(one, rest=_nameless(one.rest, unshown)))
        elif one.kind is not None and (one.kind, one.id or "") in unshown:
            words = A_THING.get(one.kind, one.text)
            before = KIND_BEFORE.get(one.kind, "").casefold()
            if before and out and out[-1].kind is None and out[-1].text.casefold().endswith(before):
                out[-1] = say.Piece(out[-1].text[: -len(before)])
            out.append(say.Piece(words))
        else:
            out.append(one)
    return say.said(*out)


async def unshown_said(
    database: Database,
    access: Repository | None,
    viewer: Viewer,
    events: list[Event],
    *,
    own: Piece,
) -> list[Event]:
    """A thread's lines as they leave, each thing the viewer may not be shown said nameless, and
    each folder by its name alone for anyone but an admin. The page's `own` thing is one the
    viewer opened, so its name is theirs to read."""
    if viewer.is_admin:
        return events
    wanted: dict[str, set[str]] = {}
    events = [without_paths(event) for event in events]
    for event in events:
        named = [
            (one.kind or "", one.id or "")
            for one in say.things_in((*event.pieces, *event.more_pieces))
        ]
        named += [(link.kind, link.id) for group in event.detail for link in group.links]
        for kind, one in named:
            if kind in (*_COUNTED_KINDS, "folder", *_AN_ADMINS_PAGE) and one:
                wanted.setdefault(kind, set()).add(one)
    wanted.get(own.kind or "", set()).discard(own.id or "")
    unshown = await _unshown_of(database, access, viewer, wanted) if wanted else set()
    if not unshown:
        return events
    return [
        replace(
            event,
            pieces=_nameless(event.pieces, unshown),
            more_pieces=_nameless(event.more_pieces, unshown),
            detail=tuple(
                replace(
                    group,
                    links=tuple(
                        Link(kind="", id="", name=A_THING.get(one.kind, one.name))
                        if (one.kind, one.id) in unshown
                        else one
                        for one in group.links
                    ),
                )
                for group in event.detail
            ),
        )
        for event in events
    ]
