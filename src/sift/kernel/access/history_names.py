# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a thing an event named is called now.

A line says a thing by the name it has today (`kernel.ledger.NAME_NOW`): the name stored with the
event answers for one that has gone, in the line of a rename, which is where an older name is
found, and in a line that came over by a merge, which was of the one that went (`merged_lines`).
One gone with no name stored keeps its kind, and a tunnel-valued setting's ids are said by
the tunnels' names now. One read per kind.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Final

from sift.kernel.db import Database, in_clause
from sift.kernel.ledger import NAME_NOW
from sift.kernel.settings_registry import get_registered

if TYPE_CHECKING:  # pragma: no cover
    from sift.kernel.access.history_events import LedgerEvent

#: How many ids one read binds, under SQLite's variable limit and far over an ordinary page.
_NAMES_PER_READ: Final = 10_000


#: The act whose line says the names of its own time.
_NAMES_ITS_TIME: Final = "renamed"


def said_now(
    kind: str, stored: str | None, thing_id: str, now: Mapping[tuple[str, str], str]
) -> str | None:
    """The name a line says: today's, else the one stored. A folder still called what the end of
    its stored path says keeps the path."""
    today = now.get((kind, thing_id))
    if today is None or stored is None:
        return today or stored
    if kind == "folder" and stored.rpartition("/")[2] == today:
        return stored
    return today


async def names_now(
    database: Database, wanted: Mapping[str, Sequence[str]]
) -> dict[tuple[str, str], str]:
    """What these things are called now, by kind and id. A thing not found is left out."""
    named: dict[tuple[str, str], str] = {}
    for kind, ids in wanted.items():
        statement = NAME_NOW.get(kind)
        if statement is None or not ids:
            continue
        ordered = sorted(set(ids))
        for start in range(0, len(ordered), _NAMES_PER_READ):
            asked, values = in_clause(statement, ordered[start : start + _NAMES_PER_READ])
            for row in await database.fetch_all(asked, values):
                mapping = dict(row)
                if mapping["name"] is not None:
                    named[(kind, str(mapping["id"]))] = str(mapping["name"])
    return named


def tunnel_ids(payload: Mapping[str, object]) -> list[object]:
    return [_decoded(payload.get("before")), _decoded(payload.get("after"))]


def tunnels_said_in(payload: Mapping[str, object], said: Mapping[str, str]) -> dict[str, object]:
    """The payload with each side said: a tunnel's name, or its menu's word for none."""
    declared = get_registered(str(payload.get("key")))
    none = declared.choice_labels[0] if declared and declared.choice_labels else None
    before, after = (
        said.get(one, none) if isinstance(one, str) and one else none for one in tunnel_ids(payload)
    )
    return {**payload, "before_said": before, "after_said": after}


def _decoded(stored: object) -> object:
    try:
        return json.loads(stored) if isinstance(stored, str) else None
    except ValueError:
        return None


def _unsaid_tunnel(one: LedgerEvent) -> dict[str, object] | None:
    if one.verb != "edited" or '"key"' not in one.payload:
        return None
    payload = _decoded(one.payload)
    if not isinstance(payload, dict) or "after_said" in payload:
        return None
    declared = get_registered(str(payload.get("key")))
    return payload if declared is not None and declared.names_a_tunnel else None


async def _tunnels_said(database: Database, events: list[LedgerEvent]) -> list[LedgerEvent]:
    from sift.kernel.tunnels.store import tunnels_said

    unsaid = {one.id: payload for one in events if (payload := _unsaid_tunnel(one)) is not None}
    if not unsaid:
        return events
    async with database.read() as connection:
        said = await tunnels_said(
            connection, [one for payload in unsaid.values() for one in tunnel_ids(payload)]
        )
    return [
        replace(one, payload=json.dumps(tunnels_said_in(unsaid[one.id], said)))
        if one.id in unsaid
        else one
        for one in events
    ]


_CAME_OVER: Final = "SELECT decision_id, kind FROM merged_lines WHERE decision_id IN (?*)"


async def came_over(database: Database, event_ids: Sequence[str]) -> set[tuple[str, str]]:
    """The events a merge brought to the one kept, each with the kind of the thing it was of."""
    if not event_ids:
        return set()
    statement, values = in_clause(_CAME_OVER, sorted(set(event_ids)))
    rows = await database.fetch_all(statement, values)
    return {(str(row["decision_id"]), str(row["kind"])) for row in rows}


async def objects_named(database: Database, events: Sequence[LedgerEvent]) -> list[LedgerEvent]:
    """The events, each object named as it is now where it is still there."""
    events = await _tunnels_said(database, list(events))
    over = await came_over(database, [one.id for one in events if one.object is not None])
    asked: dict[str, list[str]] = {}
    for one in events:
        if one.object is not None and not _keeps_its_objects_name(one, over):
            asked.setdefault(one.object.kind, []).append(one.object.id)
    now = await names_now(database, asked) if asked else {}
    return [
        replace(
            one,
            object=replace(
                one.object, name=said_now(one.object.kind, one.object.name, one.object.id, now)
            ),
        )
        if one.object is not None and not _keeps_its_objects_name(one, over)
        else one
        for one in events
    ]


def _keeps_its_objects_name(one: LedgerEvent, over: Collection[tuple[str, str]]) -> bool:
    return one.object is not None and says_its_time(
        one.verb, one.object.name, over=(one.id, one.object.kind) in over
    )


def says_its_time(verb: str | None, stored: str | None, *, over: bool = False) -> bool:
    """Whether a line keeps the name stored with it, where one was: a rename's, and one a merge
    brought over (`came_over`)."""
    return (over or verb == _NAMES_ITS_TIME) and stored is not None
