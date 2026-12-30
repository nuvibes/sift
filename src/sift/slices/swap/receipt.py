# SPDX-License-Identifier: AGPL-3.0-or-later
"""The receipt each side keeps when a swap ends, and the Undo that takes the landing back.

## The receipt

Written once, as the session ends (`keep`), from what the session held in memory: per group what
landed or was sent and how it was filed here (a person created or added to, the Site, the
usernames, the faces held), what was offered and not taken, how many were refused and how many
were already here, and how often a tunnel cut it off. The session's own row keeps the counts, the
times, the rate and the reason; the receipt is the two read together (`view`). A session a restart
cut short ended before anything was kept, and its receipt is the row alone.

## The Undo

Takes back every file the swap landed: the files it put in its own folder (`Swap-<short id>`) go
from the disk and from the library through the one remover (`Remover`, the delete feature's,
reached by its part's name). Which files those are is read from the ledger, never from the folder
alone: the swap's `added` lines (each naming the session's short id) name every file it landed,
so a file somebody else put in that folder stays. A file the swap found already here was never
copied, and stays. Then the folder's emptied directories, and the People, Sites and Usernames this
swap made and nothing else holds, a paced page per write. The press writes down what the swap made
before anything goes (`begin`, `undo_plan`), and a task carries it out (`undo_task`), so a stop
takes up where it ended; the receipt then says undone, with the counts.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from itertools import islice
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol

from sift.kernel import lanes
from sift.kernel.access import Repository, Viewer, gone_from_hidden
from sift.kernel.access.catalog import held_among, remove_shells_on, tables_here
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling
from sift.kernel.content import ContentStore, FolderRow, LibraryStore
from sift.kernel.db import Connection, Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.ledger import Actor, record_event
from sift.kernel.log import get_logger
from sift.kernel.long_paths import system_path
from sift.kernel.vocabulary import VIA_SWAP, Subject
from sift.kernel.wiring import Part
from sift.slices.swap import receipt_lists, undo_plan
from sift.slices.swap.manifest import (
    Grouping,
    Progress,
    kind_of,
    manifest_of,
    name_of,
    person_key,
)
from sift.slices.swap.models import (
    MAX_REFUSED_NAMED,
    Offer,
    ReceiptFolder,
    ReceiptGroup,
    ReceiptSkipped,
    ReceiptUndo,
    RefusedFile,
    RefusedWhy,
    SwapReceipt,
)
from sift.slices.swap.receipt_lists import Lists, read_json
from sift.slices.swap.store import SessionRow

if TYPE_CHECKING:
    from sift.slices.swap.live import _Figures, _Live
    from sift.slices.swap.receiving import _Receiving
    from sift.slices.swap.sending import _Sending

log = get_logger(__name__)

# ================================================================================================
# THE RECEIPT
# ================================================================================================

_READ = "SELECT body, undone_at, undo FROM swap_receipts WHERE session_id = ?"
_KEEP = (
    "INSERT INTO swap_receipts (session_id, body, written_at) VALUES (?, ?, ?)"
    " ON CONFLICT(session_id) DO UPDATE SET body = excluded.body, written_at = excluded.written_at"
)
# Once, unless the last Undo left files another program held open: a second Undo of a swap
# undone whole finds it undone and writes nothing.
_UNDONE = (
    "INSERT INTO swap_receipts (session_id, body, written_at, undone_at, undo)"
    " VALUES (?, '{}', ?, ?, ?) ON CONFLICT(session_id) DO UPDATE SET"
    " undone_at = excluded.undone_at, undo = excluded.undo WHERE swap_receipts.undone_at IS NULL"
    " OR CASE WHEN json_valid(swap_receipts.undo)"
    " THEN json_extract(swap_receipts.undo, '$.in_use') END > 0"
)


@dataclass(frozen=True, slots=True)
class Kept:
    """A receipt as its row holds it."""

    body: Mapping[str, Any]
    undo: ReceiptUndo | None = None
    lists: Lists = field(default_factory=Lists)


async def read(database: Database, session_id: str) -> Kept | None:
    row = await database.fetch_one(_READ, (session_id,))
    if row is None:
        return None
    body, said = read_json(row["body"]), read_json(row["undo"])
    undo = None
    if row["undone_at"] is not None:
        undo = ReceiptUndo(
            at=int(row["undone_at"]),
            files=int(said.get("files", 0)),
            from_disk=bool(said.get("from_disk", False)),
            people=int(said.get("people", 0)),
            sites=int(said.get("sites", 0)),
            in_use=int(said.get("in_use", 0)),
            kept=int(said.get("kept", 0)),
            changed=int(said.get("changed", 0)),
        )
    return Kept(body=body, undo=undo, lists=receipt_lists.lists_of(body, said))


async def keep(database: Database, session_id: str, body: Mapping[str, Any], now: int) -> None:
    """Write the receipt, as the session ends. Told, so a receipt open on a screen is re-read."""
    async with telling(database, EVERY_ADMIN, About.JOBS) as connection:
        await connection.execute(_KEEP, (session_id, json.dumps(body), now))


async def mark_undone(database: Database, session_id: str, undo: ReceiptUndo) -> bool:
    """Say the swap was undone, once, or again over an Undo that left files in use. False when
    it already was."""
    async with telling(database, EVERY_ADMIN, About.JOBS) as connection:
        return await _undone_on(connection, session_id, undo)


async def _undone_on(connection: Connection, session_id: str, undo: ReceiptUndo) -> bool:
    said = undo.model_dump(exclude={"at"}) | await receipt_lists.finished_on(connection, session_id)
    cursor = await connection.execute(_UNDONE, (session_id, undo.at, undo.at, json.dumps(said)))
    return bool(cursor.rowcount)


def refused_files(
    offer: Offer, refusals: Mapping[int, RefusedWhy], *, offset: int, limit: int
) -> list[RefusedFile]:
    """The files of the offer that came and were not let in, with why, in the order they were
    refused."""
    page = islice(refusals.items(), offset, offset + limit)
    return [RefusedFile(title=offer.files[index].title, reason=why) for index, why in page]


def body_of(live: _Live) -> dict[str, Any]:
    """What the receipt keeps of a session that is ending, read from its memory."""
    groups: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    said: dict[str, Any] = {}
    refused = held = not_kept = 0
    receiving, sending = live.receiving_half(), live.sending_half()
    if receiving is not None:
        # Received whole and checked, and the end came before they were filed: they go with it.
        not_kept = len(
            receiving.verified
            - receiving.done_files
            - receiving.failed_files
            - set(receiving.refusals)
        )
    if receiving is not None and receiving.offer is not None and receiving.groups is not None:
        landed, passed = _landed(receiving, receiving.offer, receiving.groups)
        groups.extend(one.model_dump(mode="json") for one in landed)
        skipped.extend(one.model_dump(mode="json") for one in passed)
        refused = len(receiving.refusals)
        if refused:
            named = refused_files(
                receiving.offer, receiving.refusals, offset=0, limit=MAX_REFUSED_NAMED
            )
            said["refused_files"] = [[one.title, one.reason] for one in named]
        held = 0 if receiving.screen is None else len(receiving.screen.held)
    if sending is not None and sending.offer is not None and sending.groups is not None:
        sent, passed = _sent(sending, sending.offer, sending.groups)
        groups.extend(one.model_dump(mode="json") for one in sent)
        if receiving is None:
            skipped.extend(one.model_dump(mode="json") for one in passed)
    if sending is not None and sending.peer_added is not None:
        said["added"] = sending.peer_added
    return {
        **said,
        "groups": groups,
        "skipped": skipped,
        "refused": refused,
        "held": held,
        "cut_offs": live.cut_offs,
        "moving_since": live.moving_since,
        "not_kept": not_kept,
        **_clock(live),
    }


def _clock(live: _Live) -> dict[str, int | None]:
    """How long each direction moved and how long the session sat cut off: the receipt's one
    clock. A direction moved from its first byte to its last, less the cuts inside that span; a
    session ended while cut off stopped moving when it was cut."""
    now = live.owner.now()
    spans = [(int(a), int(b)) for a, b in getattr(live, "cut_spans", ())]
    if live.cut_at is not None:
        spans.append((live.cut_at, now))
    said: dict[str, int | None] = {
        "moving_seconds": None,
        "back_moving_seconds": None,
        "cut_seconds": sum(max(0, b - a) for a, b in spans),
    }
    for flow in live.flows():
        key = "back_moving_seconds" if flow.back else "moving_seconds"
        said[key] = _moved_for(live, flow, spans, now)
    return said


def _moved_for(
    live: _Live, flow: _Figures, spans: Sequence[tuple[int, int]], now: int
) -> int | None:
    first = getattr(flow, "first_moved_at", None) or live.moving_since
    if flow.moved_bytes <= 0 or first is None:
        return None
    last = getattr(flow, "last_moved_at", None)
    if last is None:
        last = live.cut_at if live.cut_at is not None else now
    cut = sum(max(0, min(b, last) - max(a, first)) for a, b in spans)
    # A file moved inside one second still took a second.
    return max(1, last - first - cut)


def _bytes_of(sizes: Sequence[int], members: Iterable[int], done: set[int]) -> tuple[int, int]:
    files = [n for n in members if n in done]
    return len(files), sum(sizes[n] for n in files)


def _landed(
    receiving: _Receiving, offer: Offer, groups: Grouping
) -> tuple[list[ReceiptGroup], list[ReceiptSkipped]]:
    local, created, faces = filed_here(receiving, offer, groups)
    answered = receiving.diff is not None
    rows = manifest_of(
        offer,
        groups,
        Progress(answered=answered, wanted=receiving.wanted, done=receiving.done_files),
        held={one.key: "same" for one in (receiving.screen.held if receiving.screen else [])},
    )
    sizes = [one.size for one in offer.files]
    out: list[ReceiptGroup] = []
    passed: list[ReceiptSkipped] = []
    for row in rows:
        files, size = _bytes_of(sizes, groups.members[row.key], receiving.done_files)
        local_id = local.get(row.key)
        if files:
            done_here = [n for n in groups.members[row.key] if n in receiving.done_files]
            out.append(
                ReceiptGroup(
                    way="landed",
                    kind=row.kind,
                    id=local_id,
                    name=row.name,
                    files=files,
                    bytes=size,
                    filed=_filed_as(row.kind, local_id, created),
                    faces=faces.get(local_id or "", 0),
                    usernames=len(
                        {offer.files[n].username for n in done_here if offer.files[n].username}
                    ),
                )
            )
        elif answered and row.state == "skipped":
            passed.append(
                ReceiptSkipped(kind=row.kind, id=local_id, name=row.name, files=row.files)
            )
    return out, passed


def _filed_as(
    kind: str, local_id: str | None, created: set[str]
) -> Literal["created", "added"] | None:
    if kind != "person" or local_id is None:
        return None
    return "created" if local_id in created else "added"


def filed_here(
    receiving: _Receiving, offer: Offer, groups: Grouping
) -> tuple[dict[str, str], set[str], dict[str, int]]:
    """What each group was filed as here: its person or Site id by group key, the people this swap
    created, and the faces held for each person."""
    by_name: dict[str, int] = {}
    for number, person in enumerate(offer.people):
        by_name.setdefault(person.name, number)
    local: dict[str, str] = {}
    created: set[str] = set()
    faces: dict[str, int] = {}
    for number, landed in receiving.landed.items():
        for name, person_id, made in landed.named:
            if name in by_name:
                local.setdefault(person_key(by_name[name]), person_id)
            if made:
                created.add(person_id)
        for person_id, count in landed.faces_by_person:
            faces[person_id] = faces.get(person_id, 0) + count
        if landed.site_id is not None:
            for key in groups.of_file[number]:
                if kind_of(key) == "site":
                    local.setdefault(key, landed.site_id)
    return local, created, faces


def _sent(
    sending: _Sending, offer: Offer, groups: Grouping
) -> tuple[list[ReceiptGroup], list[ReceiptSkipped]]:
    sizes = [one.size for one in offer.files]
    wanted = set(sending.wanted)
    out: list[ReceiptGroup] = []
    passed: list[ReceiptSkipped] = []
    for key in groups.keys:
        files, size = _bytes_of(sizes, groups.members[key], sending.done_files)
        if files:
            out.append(
                ReceiptGroup(
                    way="sent", kind=kind_of(key), name=name_of(offer, key), files=files, bytes=size
                )
            )
        elif sending.answered and not any(n in wanted for n in groups.members[key]):
            passed.append(
                ReceiptSkipped(
                    kind=kind_of(key), name=name_of(offer, key), files=len(groups.members[key])
                )
            )
    return out, passed


def view(
    row: SessionRow,
    kept: Kept | None,
    *,
    folder: ReceiptFolder | None,
    tunnel: str | None,
    device_name: str | None = None,
    undoing: bool = False,
) -> SwapReceipt:
    """The receipt: the session's row and what was kept of it read together."""
    body = kept.body if kept is not None else {}
    moving_since = body.get("moving_since")
    seconds = None if row.ended_at is None else max(0, row.ended_at - row.started_at)
    moving, back_moving = _seconds(body, "moving_seconds"), _seconds(body, "back_moving_seconds")
    if "moving_seconds" not in body and row.ended_at is not None and isinstance(moving_since, int):
        # A receipt kept before each direction's clock: from the first byte to the end.
        moving = max(0, row.ended_at - moving_since)
    # The rate is what crossed the wire over the time it moved; the size is the files'.
    rate: float | None = None
    if moving:
        rate = round(row.sent_bytes / moving, 1)
    elif row.rate_bps:
        rate = round(row.rate_bps / 8, 1)
    back_rate = round(row.back_bytes / back_moving, 1) if back_moving else None
    groups = [ReceiptGroup.model_validate(one) for one in body.get("groups", [])]
    size, back_size = row.sent_bytes, row.back_bytes
    if "groups" in body:
        here = "landed" if row.role == "guest" else "sent"
        size = sum(one.bytes for one in groups if one.way == here)
        back_size = sum(one.bytes for one in groups if one.way != here)
    undo = kept.undo if kept is not None else None
    landed_here = row.sent_files if row.role == "guest" else row.back_files
    cut_offs = max(
        int(body.get("cut_offs", 0) or 0),
        int(getattr(row, "cut_offs", 0) or 0),
        int(row.cut_off_at is not None),
    )
    return SwapReceipt(
        session_id=row.id,
        role="host" if row.role == "host" else "guest",
        two_way=row.two_way,
        device=row.peer_device,
        device_name=device_name,
        started_at=row.started_at,
        ended_at=row.ended_at,
        seconds=seconds,
        reason=row.end_reason,
        files=row.sent_files,
        bytes=size,
        back_files=row.back_files,
        back_bytes=back_size,
        rate=rate,
        back_rate=back_rate,
        moving=moving,
        back_moving=back_moving,
        waited=max(0, moving_since - row.started_at) if isinstance(moving_since, int) else None,
        tunnel=tunnel,
        cut_offs=cut_offs,
        cut_seconds=int(body.get("cut_seconds", 0) or 0),
        not_kept=int(body.get("not_kept", 0) or 0),
        folder=folder,
        groups=groups,
        skipped=[ReceiptSkipped.model_validate(one) for one in body.get("skipped", [])],
        refused=int(body.get("refused", 0) or 0),
        held=int(body.get("held", 0) or 0),
        undo=undo,
        undoing=undoing,
        can_undo=(undo is None or undo.in_use > 0)
        and not undoing
        and not row.live
        and landed_here > 0
        and row.folder_id is not None,
        added=_count(body.get("added")),
    )


def _count(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _seconds(body: Mapping[str, Any], key: str) -> int | None:
    value = body.get(key)
    return value if isinstance(value, int) and value > 0 else None


def undone_of(row: SessionRow, before: ReceiptUndo | None, undone: Undone, at: int) -> ReceiptUndo:
    """What the receipt says after an Undo, counting an earlier Undo that left files in use: the
    files the swap landed that neither removed nor in use were already in the library."""
    landed_here = row.sent_files if row.role == "guest" else row.back_files
    files = undone.files + (0 if before is None else before.files)
    people = undone.people + (0 if before is None else before.people)
    sites = undone.sites + (0 if before is None else before.sites)
    return ReceiptUndo(
        at=at,
        files=files,
        from_disk=True,
        people=people,
        sites=sites,
        in_use=undone.in_use,
        kept=max(0, landed_here - files - undone.in_use - undone.changed),
        changed=undone.changed,
    )


# ================================================================================================
# THE UNDO
# ================================================================================================

Mode = Literal["sift", "disk"]


class Remover(Protocol):
    """The delete feature's remover (`slices/delete`): the one thing in Sift that removes a file."""

    async def remove(
        self, asset_id: str, *, mode: Mode, actor: Viewer, location_id: str | None = None
    ) -> None: ...

    async def remove_many(self, asset_ids: Sequence[str], *, mode: Mode, actor: Viewer) -> Any: ...

    async def remove_folder(self, folder_id: str, *, actor: Viewer) -> Any: ...


#: The remover, by the name its feature publishes it under: parts compare by name.
REMOVER: Part[Remover] = Part("deleter")

#: Files removed together: one remover call, one write of its bookkeeping.
UNDO_BATCH = 50

#: Rows the first write of a let-go weighs and removes. Later writes are sized by `PagePacer`.
LET_GO_FIRST = 20
LET_GO_MOST = 2_000

#: The swap's `added` lines, each naming the session and the device: read on the ledger's index of
#: who acted and when, from the session's start. No end bound: a file received whole is added
#: after the end is pressed, and a line put right at the next start is written then.
_LANDED_BY = (
    "SELECT DISTINCT s.subject_id AS asset_id FROM workbench_decisions d"
    " JOIN workbench_decision_subjects s ON s.decision_id = d.id"
    " WHERE d.actor_id = ? AND d.decided_at >= ?"
    " AND d.actor_kind = 'sift' AND d.verb = 'added' AND s.kind = 'asset'"
    " AND CASE WHEN json_valid(d.payload) THEN json_extract(d.payload, '$.session') END = ?"
    " AND (? IS NULL OR CASE WHEN json_valid(d.payload)"
    " THEN json_extract(d.payload, '$.device') END = ?)"
)

#: The people the swap filed on these files that it made, read before the files go.
_PEOPLE_MADE = (
    "SELECT DISTINCT p.id AS id FROM asset_people ap JOIN people p ON p.id = ap.person_id"
    " WHERE ap.asset_id IN (SELECT value FROM json_each(?)) AND ap.source = ?"
    " AND p.created_by_kind = 'sift' AND p.created_by_via = ? AND p.created_at >= ?"
)
#: The usernames and Sites the swap filed these files under, with whether it made each.
_FILED_UNDER = (
    "SELECT DISTINCT u.id AS username_id, u.name AS name, u.created_at AS username_made,"
    " s.id AS site_id, s.created_by_kind AS kind, s.created_by_via AS via, s.created_at AS site_made"
    " FROM asset_usernames au JOIN usernames u ON u.id = au.username_id"
    " JOIN sites s ON s.id = u.site_id"
    " WHERE au.asset_id IN (SELECT value FROM json_each(?)) AND au.source = ?"
)

#: The swap's own, in the catalog's one question of what holds a row: the faces it held for a
#: person it created go with her, and a file of theirs the Undo deleted names them on the ledger
#: without being an act on them.
_GOES_WITH_IT = frozenset({"pack_entries", "face_references"})
_NOT_AN_ACT = frozenset({"deleted"})


@dataclass(frozen=True, slots=True)
class _Made:
    people: tuple[str, ...] = ()
    usernames: tuple[str, ...] = ()
    sites: tuple[str, ...] = ()

    def by_kind(self) -> dict[str, tuple[str, ...]]:
        return {"username": self.usernames, "person": self.people, "site": self.sites}

    def rows(self) -> list[tuple[str, str]]:
        """Each row, in the order they go (`undo_plan.KINDS`)."""
        made = self.by_kind()
        return [(kind, row_id) for kind in undo_plan.KINDS for row_id in made[kind]]


#: Run between two writes of an Undo; raises to stop it there.
Between = Callable[[], Awaitable[None]]


async def _go_on() -> None:
    return None


async def _landed_assets(database: Database, row: SessionRow) -> set[str]:
    device = row.peer_device
    found = await database.fetch_all(
        _LANDED_BY, (VIA_SWAP, row.started_at, row.short_id, device, device)
    )
    return {str(one["asset_id"]) for one in found}


async def _made_by(database: Database, row: SessionRow, asset_ids: Sequence[str]) -> _Made:
    """What this swap made on these files, read before they go: the links go with them."""
    if not asset_ids:
        return _Made()
    wanted = json.dumps(list(asset_ids))
    people = await database.fetch_all(_PEOPLE_MADE, (wanted, VIA_SWAP, VIA_SWAP, row.started_at))
    usernames: list[str] = []
    sites: list[str] = []
    for one in await database.fetch_all(_FILED_UNDER, (wanted, VIA_SWAP)):
        if one["name"] and int(one["username_made"] or 0) >= row.started_at:
            usernames.append(str(one["username_id"]))
        if (
            one["kind"] == "sift"
            and one["via"] == VIA_SWAP
            and int(one["site_made"] or 0) >= row.started_at
        ):
            sites.append(str(one["site_id"]))
    return _Made(
        people=tuple(str(one["id"]) for one in people),
        usernames=tuple(dict.fromkeys(usernames)),
        sites=tuple(dict.fromkeys(sites)),
    )


async def _let_go_page_on(
    connection: Connection, page: Sequence[tuple[str, str]], session_id: str | None = None
) -> dict[str, int]:
    """Weigh a page and remove what nothing holds, a kind at a time in the order they go: a few
    statements a kind, whatever the page's size. With `session_id`, named on its receipt first."""
    here = await tables_here(connection)
    went = dict.fromkeys(undo_plan.KINDS, 0)
    for kind in undo_plan.KINDS:
        ids = [row_id for one, row_id in page if one == kind]
        held = await held_among(
            connection, kind, ids, goes_with=_GOES_WITH_IT, not_acts=_NOT_AN_ACT, here=here
        )
        going = [one for one in ids if one not in held]
        if session_id is not None:
            await receipt_lists.deleting_on(connection, session_id, kind, going)
        went[kind] = await remove_shells_on(connection, kind, going)
    return went


async def _let_go(
    database: Database,
    made: _Made,
    *,
    session_id: str | None = None,
    between: Between = _go_on,
) -> tuple[int, int]:
    """Remove what the swap made and nothing holds now, a paced page a write, so a stop between
    two leaves only rows that hold nothing. With `session_id` each page also strikes its rows off
    the Undo's plan and counts them on its mark, in its own write. The people and Sites removed."""
    rows = made.rows()
    people = sites = done = 0
    pacer = PagePacer(LET_GO_FIRST, most=LET_GO_MOST)
    while done < len(rows):
        page = rows[done : done + pacer.size]
        done += len(page)
        async with telling(database, EVERY_ADMIN, About.LIBRARY) as connection:
            began = time.monotonic()
            went = await _let_go_page_on(connection, page, session_id)
            if session_id is not None:
                await undo_plan.struck_on(connection, session_id, page, went)
        pacer.held((time.monotonic() - began) * 1000)
        people += went["person"]
        sites += went["site"]
        if done < len(rows):
            await between()
            await asyncio.sleep(pacer.pause)
    return people, sites


async def begin(
    database: Database, row: SessionRow, *, actor_id: str, content: ContentStore | None = None
) -> bool:
    """The press of an Undo: what the swap made is written down before anything goes, and History
    says the Undo once, with the files of the swap still here, in one short write. False where an
    Undo of it is under way already."""
    ours = sorted(await _landed_assets(database, row))
    made = await _made_by(database, row, ours)
    hidden = await receipt_lists.hidden_from(database, made.by_kind())
    files = len(ours) if content is None else len(await content.existing_ids(ours))
    async with telling(database, EVERY_ADMIN, About.LIBRARY) as connection:
        if not await undo_plan.begin_on(
            connection, row.id, actor_id=actor_id, now=int(time.time()), made=made.by_kind()
        ):
            return False
        await receipt_lists.open_on(connection, row.id, hidden)
        await gone_from_hidden.keep(connection, "person", *made.people)
        await gone_from_hidden.keep(connection, "site", *made.sites)
        await record_event(
            connection,
            actor=Actor.sift(VIA_SWAP),
            verb="swap_undone",
            subject=Subject(kind="swap", id=row.id),
            payload=json.dumps({"device": row.peer_device, "files": files}),
        )
    log.info("swap.undo_begun", swap=row.short_id, files=files, made=len(made.rows()))
    return True


async def finish(database: Database, session_id: str, undo: ReceiptUndo) -> None:
    """The Undo is over: the receipt says so, and its mark and plan go, in one write."""
    async with telling(database, EVERY_ADMIN, About.JOBS) as connection:
        await _undone_on(connection, session_id, undo)
        await undo_plan.finish_on(connection, session_id)


async def _clear_emptied(
    library: LibraryStore,
    remover: Remover,
    inside: Sequence[FolderRow],
    *,
    actor: Viewer,
    short_id: str,
) -> int:
    """Remove every folder of the swap's that the Undo emptied, the widest first, through the
    remover (which takes only empty directories off the disk). How many files are left in them."""
    counts = {one.id: len(await library.locations_in_folder(one.id)) for one in inside}
    left = sum(counts.values())

    def holds(folder: FolderRow) -> bool:
        prefix = f"{folder.rel_path}/"
        return any(
            counts[one.id]
            for one in inside
            if one.id == folder.id or one.rel_path.startswith(prefix)
        )

    gone: list[str] = []
    for folder in sorted(inside, key=lambda one: one.rel_path.count("/")):
        if holds(folder) or any(folder.rel_path.startswith(f"{one}/") for one in gone):
            continue
        try:
            await remover.remove_folder(folder.id, actor=actor)
            gone.append(folder.rel_path)
        except Exception as error:
            log.warning("swap.undo_folder_kept", swap=short_id, error=type(error).__name__)
    return left


#: Calls off Sift's own tasks on these files: what is waiting for them is called off, and what is
#: running on them is told to stop (`SwapSessions.release_files`).
Release = Callable[[Sequence[str]], Awaitable[object]]
#: Queues again what was asked off the files that stayed (the first list) of those asked about.
Restore = Callable[[Sequence[str], Sequence[str]], Awaitable[object]]

#: How long an Undo keeps trying files Sift's tasks held open, and how long between tries.
UNDO_RETRY_SECONDS = 10.0
UNDO_RETRY_PAUSE = 0.5


async def _ask_off(release: Release | None, asset_ids: Sequence[str], short_id: str) -> None:
    if release is None or not asset_ids:
        return
    try:
        await release(asset_ids)
    except Exception as error:
        # Asking is a courtesy to the delete: one that fails leaves the files to be tried as
        # they are, and said in use if they still are.
        log.warning("swap.undo_ask_off_failed", swap=short_id, error=type(error).__name__)


class _Taking:
    """The Undo's removals and what they came to: removed, and the files still held open, by id
    where the remover names them, to be tried again."""

    def __init__(
        self,
        remover: Remover,
        actor: Viewer,
        short_id: str,
        removed: Callable[[int], Awaitable[None]],
    ) -> None:
        self._remover = remover
        self._actor = actor
        self._short_id = short_id
        #: Told how many each call took, between two of them: counted on the mark, and a stop.
        self._said = removed
        self.removed = 0
        #: Held open and not named (a remover that says only how many): counted, not tried again.
        self._unnamed = 0
        self._held: list[str] = []
        self._held_copies: list[tuple[str, str]] = []
        #: The files the remover kept for a reason of its own, by id where it names them.
        self.stuck: set[str] = set()

    @property
    def actor(self) -> Viewer:
        return self._actor

    @property
    def remover(self) -> Remover:
        return self._remover

    @property
    def held(self) -> bool:
        return bool(self._held or self._held_copies)

    @property
    def in_use(self) -> int:
        return self._unnamed + len(self._held) + len(self._held_copies)

    @property
    def held_files(self) -> set[str]:
        return {*self._held, *(one for one, _ in self._held_copies)}

    def retry(self) -> tuple[list[str], list[tuple[str, str]]]:
        """The files and copies held open, taken out to be tried again."""
        held, copies = self._held, self._held_copies
        self._held, self._held_copies = [], []
        return held, copies

    async def files(self, asset_ids: Sequence[str]) -> None:
        for start in range(0, len(asset_ids), UNDO_BATCH):
            batch = asset_ids[start : start + UNDO_BATCH]
            result = await self._remover.remove_many(batch, mode="disk", actor=self._actor)
            took = int(getattr(result, "removed", len(batch)))
            self.removed += took
            named = [str(one) for one in getattr(result, "held", ())]
            self._held.extend(named)
            self._unnamed += max(0, int(getattr(result, "in_use", 0)) - len(named))
            why = getattr(result, "why", {})
            self.stuck.update(one for one, reason in why.items() if reason != "in_use")
            await self._said(took)

    async def copies(self, copies: Sequence[tuple[str, str]]) -> None:
        for asset_id, location_id in copies:
            try:
                await self._remover.remove(
                    asset_id, mode="disk", actor=self._actor, location_id=location_id
                )
                self.removed += 1
                await self._said(1)
            except PermissionError:
                self._held_copies.append((asset_id, location_id))
            except Exception as error:
                self.stuck.add(asset_id)
                log.warning("swap.undo_kept", swap=self._short_id, error=type(error).__name__)


@dataclass(frozen=True, slots=True)
class Undone:
    """What an Undo took back."""

    files: int
    people: int
    sites: int
    left: int
    #: Files another program held open: they stay for a later Undo.
    in_use: int = 0
    #: Files changed on the disk since they landed: somebody's work now, so they stay.
    changed: int = 0


def _changed(root: str, location: Any) -> bool:
    """Whether a file's size or time on the disk differs from what the library recorded when it
    was copied in. One that is not there is the delete's to find, as any file moved is."""
    if location.archive_rel_path is not None or location.size_bytes is None:
        return False
    try:
        now = os.stat(system_path(Path(root) / location.rel_path))
    except OSError:
        return False
    return now.st_size != location.size_bytes or (
        location.mtime is not None and int(now.st_mtime) != location.mtime
    )


async def _by_place(
    access: Repository,
    actor: Viewer,
    in_folder: dict[str, list[str]],
    here: set[str],
    changed: set[str],
) -> tuple[list[str], list[tuple[str, str]]]:
    """The landed files whose every copy is in the swap's folders, and the copies of the rest: a
    file with a copy changed since it landed keeps that copy, so only its others go."""
    whole: list[str] = []
    partly: list[tuple[str, str]] = []
    for asset_id, locations in in_folder.items():
        everywhere = await access.locations(actor, asset_id)
        if asset_id not in changed and all(one.folder_id in here for one in everywhere):
            whole.append(asset_id)
        else:
            partly.extend((asset_id, location_id) for location_id in locations)
    return whole, partly


async def _put_back(
    restore: Restore | None, access: Repository, actor: Viewer, asked: list[str], short_id: str
) -> None:
    """The files the Undo asked Sift's tasks off and that are still here (held open, kept, or
    with a copy elsewhere) get those tasks back."""
    if restore is None or not asked:
        return
    try:
        stayed = [one for one in asked if await access.locations(actor, one)]
        await restore(stayed, asked)
    except Exception as error:
        log.warning("swap.undo_put_back_failed", swap=short_id, error=type(error).__name__)


async def undo(
    row: SessionRow,
    *,
    database: Database,
    library: LibraryStore,
    access: Repository,
    remover: Remover,
    actor: Viewer,
    release: Release | None = None,
    restore: Restore | None = None,
    retry_seconds: float = UNDO_RETRY_SECONDS,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    clock: Callable[[], float] = time.monotonic,
    between: Between = _go_on,
) -> Undone:
    """Take back every file the swap landed in its own folder, then what it made; what this run
    took back. Begun here where no press began it; taken up where a stop left it, the files from
    the ledger and the folder and what it made from the plan. `between` runs between two writes
    and may raise to stop there. See the module docstring."""
    nothing = Undone(files=0, people=0, sites=0, left=0)
    if row.folder_id is None:
        return nothing
    folder = await library.get_folder(row.folder_id)
    begun = await undo_plan.mark_of(database, row.id)
    if folder is None and begun is None:
        return nothing
    if begun is None:
        await begin(database, row, actor_id=actor.id)
    taken = nothing
    if folder is not None:
        taken = await _take_files(
            row,
            folder,
            database=database,
            library=library,
            access=access,
            taking=_Taking(remover, actor, row.short_id, _counted(database, row.id, between)),
            release=release,
            restore=restore,
            retry=(retry_seconds, sleep, clock),
        )
    made = _Made(**_named(await undo_plan.planned(database, row.id)))
    # After the folders: a folder read as somebody's holds them while it stands.
    people, sites = await _let_go(database, made, session_id=row.id, between=between)
    log.info(
        "swap.undone",
        swap=row.short_id,
        files=taken.files,
        people=people,
        sites=sites,
        left=taken.left,
        in_use=taken.in_use,
    )
    return dataclasses.replace(taken, people=people, sites=sites)


def _named(planned: Mapping[str, tuple[str, ...]]) -> dict[str, tuple[str, ...]]:
    return {"usernames": planned["username"], "people": planned["person"], "sites": planned["site"]}


def _counted(
    database: Database, session_id: str, between: Between
) -> Callable[[int], Awaitable[None]]:
    """Each call of the remover counted on the Undo's mark, then the pause for a stop."""

    async def removed(files: int) -> None:
        async with database.write() as connection:
            await undo_plan.count_files_on(connection, session_id, files)
        await between()

    return removed


async def _take_files(
    row: SessionRow,
    folder: FolderRow,
    *,
    database: Database,
    library: LibraryStore,
    access: Repository,
    taking: _Taking,
    release: Release | None,
    restore: Restore | None,
    retry: tuple[float, Callable[[float], Awaitable[None]], Callable[[], float]],
) -> Undone:
    """The files the swap landed and that are still in its folders, removed; the folders it
    emptied after them. What is still in use and what changed since is said on the mark."""
    retry_seconds, sleep, clock = retry
    ours = await _landed_assets(database, row)
    inside = [folder, *await library.folders_in_subtree(folder.root_id, folder.rel_path)]
    here = {one.id for one in inside}
    root = await library.get_root(folder.root_id)
    in_folder: dict[str, list[str]] = {}
    changed: set[str] = set()
    for one in inside:
        for location in await library.locations_in_folder(one.id):
            if location.asset_id not in ours:
                continue
            if root is not None and await lanes.ask(
                Path(root.abs_path) / location.rel_path, partial(_changed, root.abs_path, location)
            ):
                # Changed on the disk since it landed: somebody's work now, and it stays.
                changed.add(location.asset_id)
                continue
            in_folder.setdefault(location.asset_id, []).append(location.id)
    elsewhere = ours - in_folder.keys() - changed
    await receipt_lists.note_elsewhere(
        database, access, taking.actor, row.id, elsewhere, since=row.started_at
    )
    whole, partly = await _by_place(access, taking.actor, in_folder, here, changed)
    # Sift's own tasks are asked off these files first: a thumbnail or a read under way holds a
    # file open, and the delete would find it in use.
    await _ask_off(release, list(in_folder), row.short_id)
    await taking.files(whole)
    await taking.copies(partly)
    deadline = clock() + retry_seconds
    while taking.held and clock() < deadline:
        # A task asked off lets go at its next step: a short wait, asked again, and again.
        await sleep(UNDO_RETRY_PAUSE)
        held, held_copies = taking.retry()
        await _ask_off(release, [*held, *(one for one, _ in held_copies)], row.short_id)
        await taking.files(held)
        await taking.copies(held_copies)
    await _put_back(restore, access, taking.actor, list(in_folder), row.short_id)
    # Before the folders go: a stop after them finds no folder to read these from.
    async with database.write() as connection:
        await undo_plan.count_files_on(
            connection, row.id, 0, in_use=taking.in_use, changed=len(changed)
        )
        await receipt_lists.left_on(
            connection,
            row.id,
            {"in_use": taking.held_files, "stuck": taking.stuck, "changed": changed},
        )
    left = await _clear_emptied(
        library, taking.remover, inside, actor=taking.actor, short_id=row.short_id
    )
    return Undone(
        files=taking.removed,
        people=0,
        sites=0,
        left=left,
        in_use=taking.in_use,
        changed=len(changed),
    )
