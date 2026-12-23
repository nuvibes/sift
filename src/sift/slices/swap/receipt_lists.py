# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which things a receipt's counts stand for: the files refused, the People and Sites its Undo
deleted, and the files the Undo left, each by name for whoever reads it.

They are kept in the receipt's own JSON, capped, with how many there were. A deleted thing has no
row left to ask, so its name is written down in the write that deletes it, with whose Hidden it was
in; a file still here is called what it is called now. What a reader may not be shown is counted and
never named. A receipt from before these were kept has none of them and says its counts alone.
"""

from __future__ import annotations

import json
import time
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, Literal, cast

from sift.kernel.access import Repository, Viewer
from sift.kernel.access.group_things import holders_of
from sift.kernel.access.history_events import subjects_present
from sift.kernel.db import Connection, Database, in_clause
from sift.kernel.jobs.run_failures import files_as_kept
from sift.kernel.ledger import NAME_NOW
from sift.slices.swap.models import (
    ReceiptListed,
    ReceiptThing,
    ReceiptThings,
    ReceiptUndo,
    ReceiptWhich,
    RefusedWhy,
)
from sift.slices.swap.weight import names_shown

#: The most of one count that is kept by name; the count itself is always whole.
MOST_LISTED: Final = 500

#: The deleted things, by the list each kind is in.
DELETED: Final[Mapping[str, ReceiptWhich]] = {"person": "people", "site": "sites"}
_Kind = Literal["asset", "person", "site"]
_KIND: Final[Mapping[str, _Kind]] = {"people": "person", "sites": "site"}
#: The files an Undo left where they were in the swap's folder: each pass finds them afresh.
_LEFT: Final = ("in_use", "stuck", "changed")

_READ = "SELECT undone_at, undo FROM swap_receipts WHERE session_id = ?"
_WRITE = (
    "INSERT INTO swap_receipts (session_id, body, written_at, undo) VALUES (?, '{}', ?, ?)"
    " ON CONFLICT(session_id) DO UPDATE SET undo = excluded.undo"
)


@dataclass(frozen=True, slots=True)
class Lists:
    """The lists a receipt's JSON holds, by the count each stands for."""

    rows: Mapping[str, Sequence[Any]] = field(default_factory=dict)
    totals: Mapping[str, int] = field(default_factory=dict)


def read_json(text: object) -> dict[str, Any]:
    """A receipt's JSON; nothing where it cannot be read."""
    try:
        value = json.loads(str(text or "{}"))
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def lists_of(body: Mapping[str, Any], undo: Mapping[str, Any]) -> Lists:
    """The lists in a receipt's body and in its Undo."""
    rows: dict[str, Sequence[Any]] = {}
    totals: dict[str, int] = {}
    if isinstance(body.get("refused_files"), list):
        rows["refused"] = body["refused_files"]
        totals["refused"] = int(body.get("refused", 0) or 0)
    held = undo.get("lists")
    for which, one in (held if isinstance(held, dict) else {}).items():
        if isinstance(one, dict) and isinstance(one.get("rows"), list):
            rows[which] = one["rows"]
            totals[which] = int(one.get("total", 0) or 0)
    return Lists(rows, totals)


# --- kept while the Undo runs ------------------------------------------------------------------


async def hidden_from(
    database: Database, made: Mapping[str, Sequence[str]]
) -> dict[str, dict[str, list[str]]]:
    """For each of these People and Sites, the Users whose Hidden it is in now, by kind and id: asked before the
    files go, since a thing with no files left is in nobody's."""
    things = [(kind, one) for kind in DELETED for one in made.get(kind, ())]
    found: dict[str, dict[str, list[str]]] = {}
    for (kind, one), readers in (await holders_of(database, things)).items():
        found.setdefault(kind, {})[one] = readers
    return found


async def _undo_on(connection: Connection, session_id: str) -> tuple[bool, dict[str, Any]]:
    """Whether the receipt says undone already, and its Undo as kept so far."""
    rows = list(await connection.execute_fetchall(_READ, (session_id,)))
    if not rows:
        return False, {}
    return rows[0]["undone_at"] is not None, read_json(rows[0]["undo"])


async def _keep_on(connection: Connection, session_id: str, undo: Mapping[str, Any]) -> None:
    await connection.execute(_WRITE, (session_id, int(time.time()), json.dumps(undo)))


async def open_on(
    connection: Connection, session_id: str, hidden: Mapping[str, Mapping[str, Sequence[str]]]
) -> None:
    """An Undo begins: its lists are kept from here on, over those of an earlier Undo. One begun
    before lists were kept has none opened, and stays counts alone."""
    _undone, undo = await _undo_on(connection, session_id)
    await _keep_on(
        connection, session_id, {**undo, "lists": undo.get("lists") or {}, "hidden": hidden}
    )


async def deleting_on(
    connection: Connection, session_id: str, kind: str, ids: Sequence[str]
) -> None:
    """Name these People or Sites on the receipt, in the write about to delete them."""
    which = DELETED.get(kind)
    if which is None or not ids:
        return
    _undone, undo = await _undo_on(connection, session_id)
    if "lists" not in undo:
        return
    before = undo["lists"].get(which) or {"rows": [], "total": 0}
    hidden = (undo.get("hidden") or {}).get(kind) or {}
    named = list(ids[: max(0, MOST_LISTED - len(before["rows"]))])
    names: dict[str, str] = {}
    if named:
        asked, values = in_clause(NAME_NOW[kind], named)
        found = await connection.execute_fetchall(asked, values)
        names = {str(row["id"]): str(row["name"]) for row in found}
    undo["lists"][which] = {
        "rows": [*before["rows"], *([one, names.get(one), hidden.get(one, [])] for one in named)],
        "total": before["total"] + len(ids),
    }
    await _keep_on(connection, session_id, undo)


async def left_on(
    connection: Connection, session_id: str, left: Mapping[str, Collection[str]]
) -> None:
    """The files a pass over the swap's folder left there, by why, in place of the last pass's."""
    _undone, undo = await _undo_on(connection, session_id)
    if "lists" not in undo:
        return
    for which, ids in left.items():
        rows = await files_as_kept(connection, sorted(ids)[:MOST_LISTED])
        undo["lists"][which] = {"rows": rows, "total": len(ids)}
    await _keep_on(connection, session_id, undo)


async def note_elsewhere(
    database: Database,
    access: Repository,
    actor: Viewer,
    session_id: str,
    elsewhere: Collection[str],
    *,
    since: int,
) -> None:
    """The swap's files that are in the library and not in its folder, before anything is removed:
    `kept` where the library had the file before the swap, `moved` where the file has left the
    folder since. Asked once: after a removal, a file whose other copy stays reads the same. A
    later pass adds only what an earlier one left in the folder."""
    row = await database.fetch_one(_READ, (session_id,))
    undo = {} if row is None else read_json(row["undo"])
    lists = undo.get("lists")
    if lists is None or row is None:
        return
    if "kept" in lists:
        left = {
            str(one[0]) for which in _LEFT for one in (lists.get(which) or {"rows": []})["rows"]
        }
        elsewhere = left & set(elsewhere)
    elif row["undone_at"] is not None:
        return
    views = await access.assets_of(actor, sorted(elsewhere)) if elsewhere else {}
    found: dict[str, list[str]] = {"kept": [], "moved": []}
    for asset_id, view in views.items():
        found["kept" if view.asset.added_at < since else "moved"].append(asset_id)
    async with database.write() as connection:
        await _add_on(connection, session_id, found)


async def _add_on(
    connection: Connection, session_id: str, found: Mapping[str, Sequence[str]]
) -> None:
    """These files after the ones already in their lists, as far as each list keeps names."""
    _undone, undo = await _undo_on(connection, session_id)
    for which, ids in found.items():
        before = undo["lists"].get(which) or {"rows": [], "total": 0}
        room = max(0, MOST_LISTED - len(before["rows"]))
        rows = await files_as_kept(connection, sorted(ids)[:room])
        undo["lists"][which] = {
            "rows": [*before["rows"], *rows],
            "total": before["total"] + len(ids),
        }
    await _keep_on(connection, session_id, undo)


async def finished_on(connection: Connection, session_id: str) -> dict[str, Any]:
    """What of the Undo's JSON stays once it is over: the lists, beside the counts."""
    _undone, undo = await _undo_on(connection, session_id)
    return {"lists": undo["lists"]} if "lists" in undo else {}


# --- read for whoever opens the receipt --------------------------------------------------------


def _counts(refused: int, undo: ReceiptUndo | None, lists: Lists) -> dict[ReceiptWhich, int]:
    """How many each list stands for, for the lists this receipt kept."""
    counts: dict[ReceiptWhich, int] = {"refused": refused}
    if undo is not None:
        stayed = {one: lists.totals.get(one, 0) for one in ("kept", "moved", "stuck")}
        counts |= {
            "people": undo.people,
            "sites": undo.sites,
            "in_use": undo.in_use,
            "changed": undo.changed,
        }
        counts |= cast("dict[ReceiptWhich, int]", stayed)
        if "kept" in lists.rows:
            counts["gone"] = undo.kept - sum(stayed.values())
    return {one: n for one, n in counts.items() if n > 0 and (one in lists.rows or one == "gone")}


async def heads(
    database: Database,
    access: Repository,
    viewer: Viewer,
    lists: Lists,
    *,
    refused: int,
    undo: ReceiptUndo | None,
) -> list[ReceiptListed]:
    """Each count this receipt kept the things of: the one by name where it is one, and whether
    there is a list to open where it is more."""
    counts = _counts(refused, undo, lists)
    ones: list[tuple[ReceiptWhich, Any]] = [
        (which, lists.rows[which][0])
        for which, n in counts.items()
        if n == 1 and lists.rows.get(which)
    ]
    shown = dict(
        zip([one for one, _ in ones], await _told(database, access, viewer, ones), strict=True)
    )
    return [
        ReceiptListed(which=which, count=n, opens=bool(lists.rows.get(which)), one=shown.get(which))
        for which, n in counts.items()
    ]


async def page(
    database: Database,
    access: Repository,
    viewer: Viewer,
    lists: Lists,
    which: ReceiptWhich,
    *,
    refused: int,
    undo: ReceiptUndo | None,
    offset: int,
    limit: int,
) -> ReceiptThings:
    """A page of what one count stands for, as this reader may be told it."""
    count = _counts(refused, undo, lists).get(which, 0)
    rows = lists.rows.get(which, ()) if count else ()
    told = await _told(database, access, viewer, [(which, one) for one in rows])
    named = [one for one in told if one.name is not None]
    return ReceiptThings(
        things=named[offset : offset + limit],
        total=len(named),
        withheld=len(told) - len(named),
        unlisted=max(0, count - len(told)),
    )


async def _told(
    database: Database,
    access: Repository,
    viewer: Viewer,
    rows: Sequence[tuple[ReceiptWhich, Any]],
) -> list[ReceiptThing]:
    """Each row for this reader, its name left off where they may not be told it."""
    files = [str(one[0]) for which, one in rows if which not in _KIND and which != "refused"]
    names: Mapping[str, str | None] = {}
    there: Iterable[str] = ()
    if files:
        names = await names_shown(access, viewer, files)
        there = {key for _kind, key in await subjects_present(database, {"asset": files})}
    said: list[ReceiptThing] = []
    for which, row in rows:
        if which == "refused":
            why = cast(RefusedWhy, row[1])
            said.append(ReceiptThing(kind="received", name=str(row[0]), reason=why))
            continue
        kind: _Kind = _KIND.get(which, "asset")
        key = str(row[0])
        if names.get(key):
            said.append(ReceiptThing(kind=kind, id=key, name=names[key]))
        else:
            gone = key not in there
            name = _kept_name(row, viewer) if gone else None
            said.append(ReceiptThing(kind=kind, name=name, gone=gone and name is not None))
    return said


def _kept_name(row: Sequence[Any], viewer: Viewer) -> str | None:
    """What a deleted thing was called, unless it was in this reader's Hidden and that is locked."""
    if row[1] is None or not (viewer.show_hidden or viewer.id not in row[2]):
        return None
    return str(row[1])
