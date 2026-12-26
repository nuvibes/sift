# SPDX-License-Identifier: AGPL-3.0-or-later
"""A guest's request for a swap: files and things they may see, asked for on this library, opened
by an admin.

A request is rows here and nothing else: who asked, when, and what was asked for, a file or a
person, a Site, a tag, a folder, a Collection, a Photo Set or a song by its id. No address and no
device is asked for, and asking sends nothing anywhere. An admin's approval opens an ordinary swap
through `SwapSessions.start`, holding what the guest may still see of the request; the guest's own
Sift then joins it with the token, through its own tunnel, as any swap is joined.

A thing is sent as it is when the admin approves: Approve reads the files of each thing the guest
may see at that moment (`request_things.files_asked`), and the swap is held to those. What was
asked for is read again through what that guest may see each time the request is shown and once
more as the offer is made, so a request never shows or sends what the guest could not see then.
What is hidden from the guest since they asked is left out on their side, and a request with
nothing left is not opened: Approve is refused, and it waits.

Asking, withdrawing, declining and putting back are each written on History, naming what was
asked for (`request_history`).
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Final

from sift.kernel import messages
from sift.kernel.access import AssetFilter, Concealment, Repository, Viewer, Where
from sift.kernel.access.history_names import names_now
from sift.kernel.access.sentences_pieces import Line
from sift.kernel.access.sentences_things import KIND_WORDS
from sift.kernel.audience import EVERY_ADMIN, Audience
from sift.kernel.changes import About, announce
from sift.kernel.db import Database, Row, in_clause
from sift.kernel.ids import new_id
from sift.kernel.log import get_logger
from sift.slices.swap import sent_to_guests
from sift.slices.swap.models import MAX_CHOSEN, MAX_OFFER_FILES, Chosen
from sift.slices.swap.offer import reach_of
from sift.slices.swap.request_history import Asked, asked_line, recorded
from sift.slices.swap.request_things import (
    FILE,
    THING_KINDS,
    Key,
    SeenThing,
    TooManyFiles,
    files_asked,
    seen_things,
)
from sift.slices.swap.store import ASKED_BY

if TYPE_CHECKING:  # pragma: no cover
    from sift.slices.swap.session import SwapSessions

log = get_logger(__name__)

#: As many files as a wall lets a person select at once, which is as many as a swap offers.
MOST_FILES: Final = MAX_CHOSEN
#: The files and things one request can hold: as many picks as a swap an admin starts.
MOST_THINGS: Final = MAX_CHOSEN
#: The finished requests kept for each guest; past it the oldest go when they ask again.
KEPT: Final = 20
#: How long a request waits for an admin.
WAITS_SECONDS: Final = 14 * 24 * 60 * 60
#: The requests on one page of a list, and the files named with each before the next page of them.
LISTED: Final = 20
FILES_A_PAGE: Final = 20

ABOUT: Final = "swap_request"

CREATE_REQUESTS = """
CREATE TABLE IF NOT EXISTS swap_requests (
  id          TEXT PRIMARY KEY,
  user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  asked_at    INTEGER NOT NULL,
  expires_at  INTEGER NOT NULL,
  state       TEXT NOT NULL DEFAULT 'waiting' CHECK (state IN (
    'waiting', 'approved', 'declined', 'withdrawn', 'emptied')),
  answered_at INTEGER,
  session_id  TEXT REFERENCES swap_sessions(id) ON DELETE SET NULL
)
"""
CREATE_REQUEST_FILES = """
CREATE TABLE IF NOT EXISTS swap_request_files (
  request_id TEXT NOT NULL REFERENCES swap_requests(id) ON DELETE CASCADE,
  asset_id   TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  PRIMARY KEY (request_id, asset_id)
) WITHOUT ROWID
"""
# No reference from `thing_id`: it is one of seven tables by `kind`, and a thing deleted since
# is read as one the guest may not see.
CREATE_REQUEST_THINGS = """
CREATE TABLE IF NOT EXISTS swap_request_things (
  request_id TEXT NOT NULL REFERENCES swap_requests(id) ON DELETE CASCADE,
  kind       TEXT NOT NULL CHECK (kind IN (
    'person', 'site', 'tag', 'folder', 'collection', 'photo_set', 'song')),
  thing_id   TEXT NOT NULL,
  PRIMARY KEY (request_id, kind, thing_id)
) WITHOUT ROWID
"""
REQUEST_INDEXES = (
    # A guest's own list.
    "CREATE INDEX IF NOT EXISTS ix_swap_requests_user ON swap_requests(user_id, asked_at)",
    # The Swaps page's list, waiting first.
    "CREATE INDEX IF NOT EXISTS ix_swap_requests_state ON swap_requests(state, asked_at)",
)

# The words each refusal says, as they are shown.
NO_REQUEST = "Sift couldn't find that request."
NOT_WAITING = "This request isn't waiting for an answer any more."
NOT_DECLINED = "This request isn't declined any more."
NO_LONGER_WAITS = "The 14 days for an answer are over, so this request stays declined."
NOTHING_TO_ASK = "Choose what to ask for."
TOO_MANY_THINGS = f"A request can ask for at most {MOST_THINGS:,} things."
ADMINS_START = "You can start a swap yourself. Choose Start a swap on the Swaps page."


def already_waiting(asked: Sequence[Key], name: str | None) -> str:
    """Why a second ask is refused: everything in it waits in a request of the same guest. `name`
    is what the one file or thing asked for is called, where that is one and it has a name."""
    if len(asked) == 1:
        what = f"{KIND_WORDS[asked[0][0]][0]} {name or 'you chose'}"
        return f"You already asked for the {what}, and that request is still waiting for an admin."
    return (
        "You already asked for everything you chose, and those requests are still waiting"
        " for an admin."
    )


def nothing_left(guest: str) -> str:
    """The refusal of Approve where the guest may see nothing of what they asked for now."""
    return (
        f"Nothing {guest} asked for is shared with {guest} now, so there's nothing to send."
        f" Decline the request, or share what {guest} asked for with {guest} again first."
    )


def all_sent_before(guest: str) -> str:
    """The refusal of Approve where every file left was sent before and none is sent again."""
    return (
        f"{guest} was already sent every file this request asks for, so there's nothing new"
        f" to send. To send the files again, tick Send again and approve."
    )


def too_many_files(guest: str) -> str:
    """The refusal of Approve where the things asked for hold more than a swap can offer."""
    return (
        f"This request asks for more than {MAX_OFFER_FILES:,} files, the most a swap can"
        f" offer. Decline the request, and {guest} can ask for less at a time."
    )


class RequestMissing(Exception):
    """No such request for this asker: missing, somebody else's, or gone, alike."""


class RequestRefused(Exception):
    """A press a person can act on, refused; the message is the words to show."""


#: Of these files, the ones this guest may see with Hidden shut. One seek of the stored
#: visibility per id, so an id the guest may not see costs what an id nobody has does.
_SEEN = (
    "SELECT va.asset_id AS asset_id FROM json_each(:ids) j"
    " CROSS JOIN viewer_assets va ON va.user_id = :guest AND va.asset_id = j.value"
    " AND va.concealed = 0"
    " WHERE EXISTS (SELECT 1 FROM users u WHERE u.id = :guest AND u.disabled = 0)"
)
_INSERT = (
    "INSERT INTO swap_requests (id, user_id, asked_at, expires_at, state)"
    " VALUES (?, ?, ?, ?, 'waiting')"
)
_INSERT_FILES = (
    "INSERT OR IGNORE INTO swap_request_files (request_id, asset_id)"
    " SELECT ?, value FROM json_each(?)"
)
_INSERT_THINGS = (
    "INSERT OR IGNORE INTO swap_request_things (request_id, kind, thing_id)"
    " SELECT ?, json_extract(value, '$[0]'), json_extract(value, '$[1]') FROM json_each(?)"
)
# Never one whose swap is still open: `still_asked` reads the request to leave out what its guest
# may no longer see. One that expired goes a day after, so none goes while it is being answered.
_TRIM = (
    "DELETE FROM swap_requests WHERE id IN (SELECT r.id FROM swap_requests r"
    " LEFT JOIN swap_sessions s ON s.id = r.session_id"
    " WHERE r.user_id = :guest AND (r.state != 'waiting' OR r.expires_at < :expired)"
    " AND COALESCE(s.state, 'ended') IN ('done', 'ended', 'failed')"
    " ORDER BY r.asked_at DESC, r.id DESC LIMIT -1 OFFSET :kept)"
)
# A request, who asked, and the state of the swap it opened: one shape, read three ways. A guest's
# own are sought by their id, so others' requests cost them nothing.
_MINE = (
    "SELECT r.id, r.user_id, u.username, u.disabled, r.asked_at, r.expires_at, r.state,"
    " r.answered_at, r.session_id, s.state AS session_state"
    " FROM swap_requests r JOIN users u ON u.id = r.user_id"
    " LEFT JOIN swap_sessions s ON s.id = r.session_id"
    " WHERE r.user_id = :user AND (:only IS NULL OR r.id = :only)"
    " ORDER BY r.asked_at DESC, r.id DESC LIMIT :limit OFFSET :offset"
)
_MINE_TOTAL = "SELECT COUNT(*) AS total FROM swap_requests WHERE user_id = ?"
_EVERY = (
    "SELECT r.id, r.user_id, u.username, u.disabled, r.asked_at, r.expires_at, r.state,"
    " r.answered_at, r.session_id, s.state AS session_state"
    " FROM swap_requests r JOIN users u ON u.id = r.user_id"
    " LEFT JOIN swap_sessions s ON s.id = r.session_id"
    " WHERE (:only IS NULL OR r.id = :only)"
    " ORDER BY (r.state = 'waiting' AND r.expires_at > :now AND u.disabled = 0) DESC,"
    " r.asked_at DESC, r.id DESC LIMIT :limit OFFSET :offset"
)
_EVERY_TOTAL = "SELECT COUNT(*) AS total FROM swap_requests"
_ONE = (
    "SELECT r.id, r.user_id, u.username, u.disabled, r.asked_at, r.expires_at, r.state,"
    " r.answered_at, r.session_id, s.state AS session_state"
    " FROM swap_requests r JOIN users u ON u.id = r.user_id"
    " LEFT JOIN swap_sessions s ON s.id = r.session_id"
    " WHERE r.id = ?"
)
_FILES = "SELECT request_id, asset_id FROM swap_request_files WHERE request_id IN (?*)"
# What one guest has waiting, so one wish never waits twice: their own requests by their id.
_WAITING_FILES = (
    "SELECT 'asset' AS kind, f.asset_id AS id FROM swap_requests r"
    " JOIN swap_request_files f ON f.request_id = r.id"
    " WHERE r.user_id = :guest AND r.state = 'waiting' AND r.expires_at > :now"
)
_WAITING_THINGS = (
    "SELECT t.kind AS kind, t.thing_id AS id FROM swap_requests r"
    " JOIN swap_request_things t ON t.request_id = r.id"
    " WHERE r.user_id = :guest AND r.state = 'waiting' AND r.expires_at > :now"
)
_THINGS = "SELECT request_id, kind, thing_id FROM swap_request_things WHERE request_id IN (?*)"
_ANSWER = (
    "UPDATE swap_requests SET state = ?, answered_at = ?, session_id = ?"
    " WHERE id = ? AND state = 'waiting'"
)
_WITHDRAW = (
    "UPDATE swap_requests SET state = 'withdrawn', answered_at = ?"
    " WHERE id = ? AND user_id = ? AND state = 'waiting'"
)
# Its files, its things and the day it runs out are untouched by a decline. Never one whose guest
# has since asked for any of the same files or things, or one wish would wait twice.
_PUT_BACK = (
    "UPDATE swap_requests SET state = 'waiting', answered_at = NULL"
    " WHERE id = :id AND state = 'declined' AND expires_at > :now AND NOT EXISTS ("
    " SELECT 1 FROM swap_requests later"
    " JOIN swap_request_files theirs ON theirs.request_id = later.id"
    " JOIN swap_request_files own ON own.request_id = :id AND own.asset_id = theirs.asset_id"
    " WHERE later.user_id = swap_requests.user_id AND later.id <> :id"
    " AND later.asked_at >= swap_requests.answered_at)"
    " AND NOT EXISTS ("
    " SELECT 1 FROM swap_requests later"
    " JOIN swap_request_things theirs ON theirs.request_id = later.id"
    " JOIN swap_request_things own ON own.request_id = :id AND own.kind = theirs.kind"
    " AND own.thing_id = theirs.thing_id"
    " WHERE later.user_id = swap_requests.user_id AND later.id <> :id"
    " AND later.asked_at >= swap_requests.answered_at)"
)
# Who declined is what History recorded, newest last. One declined before History kept it, or whose
# admin has gone, answers nobody.
_DECLINED_BY = (
    "SELECT r.id AS request_id, u.id AS id, u.username AS name"
    " FROM swap_requests r"
    " JOIN workbench_decisions d ON d.object_kind = 'login' AND d.object_id = r.user_id"
    " AND d.verb = 'swap_declined'"
    " AND CASE WHEN json_valid(d.payload) THEN json_extract(d.payload, '$.request') END = r.id"
    " JOIN users u ON u.id = d.actor_id"
    " WHERE r.id IN (?*) ORDER BY d.decided_at, d.id"
)
_GUESTS_OF = (
    "SELECT r.session_id AS session_id, u.id AS id, u.username AS name"
    " FROM swap_requests r JOIN users u ON u.id = r.user_id WHERE r.session_id IN (?*)"
)


@dataclass(frozen=True, slots=True)
class Named:
    """A User a request names: their id and their Username now."""

    id: str
    name: str


@dataclass(frozen=True, slots=True)
class SwapRequest:
    """One request as kept, with the state of the swap it opened."""

    id: str
    user_id: str
    username: str
    disabled: bool
    asked_at: int
    expires_at: int
    state: str
    answered_at: int | None
    session_id: str | None
    session_state: str | None


@dataclass(frozen=True, slots=True)
class AskedFile:
    """One file or thing of a request as its reader may see it, and whether its guest still may.
    `files` is how many files of a thing the guest may see now; a file has no kind of media
    missing and no count."""

    id: str
    media_type: str | None
    name: str | None
    art: str | None
    shared: bool
    kind: str = FILE
    files: int | None = None


@dataclass(frozen=True, slots=True)
class ShownRequest:
    """A request for one reader: a page of what it asks for, how much of that this reader may see
    in all, how much of it the guest may not see any more, and how many of its files the guest
    was sent before (an admin's alone)."""

    request: SwapRequest
    files: tuple[AskedFile, ...]
    total: int
    unshared: int
    sent: int = 0
    #: The things asked for that are in the library no more (an admin's alone).
    deleted: int = 0
    #: To an admin, who declined it, where History says.
    declined_by: Named | None = None


@dataclass(frozen=True, slots=True)
class SentFile:
    """A file a guest was sent before, as its reader may see it, and when."""

    file: AskedFile
    sent_at: int


def phase_of(request: SwapRequest, now: int) -> str:
    """Where a request is: its stored state, read with the time and its swap's state now."""
    if request.state == "waiting":
        if request.disabled:
            return "withdrawn"
        return "expired" if request.expires_at <= now else "waiting"
    if request.state != "approved":
        return request.state
    session = request.session_state
    if session == "waiting":
        return "open"
    if session in ("connected", "offered", "transferring"):
        return "moving"
    return "done" if session == "done" else "ended"


def _request(row: Row) -> SwapRequest:
    return SwapRequest(
        id=str(row["id"]),
        user_id=str(row["user_id"]),
        username=str(row["username"]),
        disabled=bool(row["disabled"]),
        asked_at=int(row["asked_at"]),
        expires_at=int(row["expires_at"]),
        state=str(row["state"]),
        answered_at=None if row["answered_at"] is None else int(row["answered_at"]),
        session_id=None if row["session_id"] is None else str(row["session_id"]),
        session_state=None if row["session_state"] is None else str(row["session_state"]),
    )


async def seen_by_guest(database: Database, guest_id: str, asset_ids: Sequence[str]) -> set[str]:
    """Which of these files this guest may see now, with Hidden shut."""
    wanted = sorted(set(asset_ids))
    if not wanted:
        return set()
    rows = await database.fetch_all(_SEEN, {"ids": json.dumps(wanted), "guest": guest_id})
    return {str(row["asset_id"]) for row in rows}


def asked_again(guest: str) -> str:
    """Why a decline cannot be undone once its guest has asked for any of it in a newer request."""
    return (
        f"{guest} has asked again since for something this request asks for, so this request"
        " stays declined."
    )


def turned_off(guest: str) -> str:
    """Why a decline cannot be undone while its guest cannot sign in."""
    return f"Sign-in is turned off for {guest}, so this request stays declined."


def _by_kind(asked: Collection[Key]) -> dict[str, list[str]]:
    """The things among these, files left out, as a read of names takes them."""
    wanted: dict[str, list[str]] = {}
    for kind, one in asked:
        if kind != FILE:
            wanted.setdefault(kind, []).append(one)
    return wanted


class SwapRequests:
    """Asking, withdrawing, listing and answering requests; opening goes through the sessions."""

    def __init__(
        self,
        database: Database,
        sessions: SwapSessions,
        access: Repository,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._db = database
        self._sessions = sessions
        self._access = access
        # The files each open swap was approved to send, by session: a swap does not outlive
        # the process, so neither does this.
        self._approved: dict[str, frozenset[str]] = {}
        # One answer at a time: a swap is opened between reading a request and marking it.
        self._answering = asyncio.Lock()
        self._clock = clock

    def _now(self) -> int:
        return int(self._clock())

    async def ask(
        self, guest: Viewer, asset_ids: Sequence[str], things: Sequence[Key] = ()
    ) -> tuple[str, int]:
        """A guest asks for these files and things; what they may not see now is left out, as
        missing, and so is what already waits in a request of theirs, said by its count. Answers
        the new request's id and that count; all of it waiting already is refused."""
        if guest.is_admin:
            raise RequestRefused(ADMINS_START)
        if len(asset_ids) + len(things) > MOST_THINGS:
            raise RequestRefused(TOO_MANY_THINGS)
        seen = await seen_by_guest(self._db, guest.id, asset_ids)
        names = await self._things_found(guest.id, things)
        asked: list[Key] = [*sorted(names)]
        asked += [(FILE, one) for one in sorted(seen)]
        if not asked:
            raise RequestRefused(NOTHING_TO_ASK)
        now = self._now()
        request_id = new_id()
        async with self._db.write() as connection:
            # Read inside the write, so two asks at once cannot both find nothing waiting.
            waiting: set[Key] = set()
            for statement in (_WAITING_FILES, _WAITING_THINGS):
                rows = await connection.execute_fetchall(statement, {"guest": guest.id, "now": now})
                waiting.update((str(row["kind"]), str(row["id"])) for row in rows)
            fresh = [one for one in asked if one not in waiting]
            if not fresh:
                raise RequestRefused(await self._already_waiting(asked, names))
            files = [one for kind, one in fresh if kind == FILE]
            known = [one for one in fresh if one[0] != FILE]
            await connection.execute(_INSERT, (request_id, guest.id, now, now + WAITS_SECONDS))
            await connection.execute(_INSERT_FILES, (request_id, json.dumps(files)))
            await connection.execute(_INSERT_THINGS, (request_id, json.dumps(known)))
            await connection.execute(
                _TRIM, {"guest": guest.id, "expired": now - 86_400, "kept": KEPT}
            )
            what = Asked(files, [(*one, names[one].name) for one in known])
            await recorded(connection, guest.id, "swap_asked", request_id, guest.id, what)
            await messages.post_to_admins(
                connection, messages.Kind.SWAP_ASKED, messages.Thing(ABOUT, request_id)
            )
            # The asker's own Requests page on another screen follows too.
            announce(Audience.of_user(guest.id), About.MESSAGES)
        log.info("swap.request_asked", request=request_id[-8:], files=len(files), things=len(known))
        return request_id, len(asked) - len(fresh)

    async def _already_waiting(self, asked: Sequence[Key], names: Mapping[Key, SeenThing]) -> str:
        """The refusal of an ask that waits already, the one thing asked for called by its name."""
        name = None
        if len(asked) == 1:
            kind, one = asked[0]
            files = await names_now(self._db, {FILE: [one]}) if kind == FILE else {}
            name = files.get(asked[0]) if kind == FILE else names[asked[0]].name
        return already_waiting(asked, name)

    async def _things_found(
        self, guest_id: str, things: Collection[Key]
    ) -> Mapping[Key, SeenThing]:
        """Which of these things this guest may see now, with Hidden shut, each as they see it."""
        wanted = [one for one in things if one[0] in THING_KINDS]
        if not wanted:
            return {}
        asker = await self._access.load_viewer(guest_id)
        return await seen_things(self._access, asker, wanted)

    async def _things_seen(self, guest_id: str, things: Collection[Key]) -> Mapping[Key, int]:
        """Those things, and how many files of each this guest may see."""
        found = await self._things_found(guest_id, things)
        return {key: one.files for key, one in found.items()}

    async def _asked_now(self, request_id: str) -> Asked:
        """What a request asks for that is still in the library, as History records it."""
        stored = (await self._asked_of([request_id])).get(request_id, ())
        named = await names_now(self._db, _by_kind(stored))
        return Asked(
            [one for kind, one in stored if kind == FILE],
            [(kind, one, named[kind, one]) for kind, one in stored if (kind, one) in named],
        )

    async def _seen_by(self, guest_id: str, asked: Collection[Key]) -> Mapping[Key, int | None]:
        """What of a request this guest may see now: each file, and each thing with its count."""
        files = await seen_by_guest(
            self._db, guest_id, [one for kind, one in asked if kind == FILE]
        )
        things = await self._things_seen(guest_id, asked)
        return {**{(FILE, one): None for one in files}, **things}

    async def withdraw(self, guest: Viewer, request_id: str) -> None:
        """The guest takes back a request of theirs that is still waiting."""
        async with self._answering:
            found = await self._one(request_id)
            if found is None or found.user_id != guest.id:
                raise RequestMissing(request_id)
            what = await self._asked_now(found.id)
            async with self._db.write() as connection:
                cursor = await connection.execute(_WITHDRAW, (self._now(), request_id, guest.id))
                if not cursor.rowcount:
                    raise RequestRefused(NOT_WAITING)
                await recorded(connection, guest.id, "swap_withdrawn", found.id, guest.id, what)
                # Every admin's message about it is shown only while it waits.
                announce(EVERY_ADMIN, About.MESSAGES)

    async def decline(self, admin: Viewer, request_id: str) -> None:
        """An admin declines a waiting request; the guest is told, with no reason."""
        async with self._answering:
            found = await self._waiting(request_id)
            what = await self._asked_now(found.id)
            await self._answered(found, "declined", None, by=admin, what=what)

    async def put_back(self, admin: Viewer, request_id: str) -> None:
        """Undo of a decline: the request waits again with what it asked for and the last day it
        had, and the guest's message that it was declined goes."""
        async with self._answering:
            found = await self._one(request_id)
            if found is None:
                raise RequestMissing(request_id)
            if found.state != "declined":
                raise RequestRefused(NOT_DECLINED)
            if found.disabled:
                raise RequestRefused(turned_off(found.username))
            if found.expires_at <= self._now():
                raise RequestRefused(NO_LONGER_WAITS)
            what = await self._asked_now(found.id)
            async with self._db.write() as connection:
                cursor = await connection.execute(_PUT_BACK, {"id": found.id, "now": self._now()})
                if not cursor.rowcount:
                    raise RequestRefused(asked_again(found.username))
                await recorded(connection, admin.id, "swap_put_back", found.id, found.user_id, what)
                await messages.take_back_on(
                    connection, found.user_id, messages.Thing(ABOUT, found.id)
                )
                # Every admin's message about it is shown again while it waits.
                announce(EVERY_ADMIN, About.MESSAGES)
                announce(Audience.of_user(found.user_id), About.MESSAGES)
            log.info("swap.request_put_back", request=found.id[-8:])

    async def guests_of(self, session_ids: Sequence[str]) -> dict[str, Named]:
        """The guest whose request opened each of these swaps, by the swap's id."""
        if not session_ids:
            return {}
        statement, values = in_clause(_GUESTS_OF, list(session_ids))
        return {
            str(row["session_id"]): Named(str(row["id"]), str(row["name"]))
            for row in await self._db.fetch_all(statement, values)
        }

    async def approve(
        self,
        admin: Viewer,
        request_id: str,
        *,
        tunnel_id: str,
        master_key: bytes | None,
        send_again: bool = False,
    ) -> None:
        """Open a swap holding what the guest may still see of the request, as each thing is
        now. The files the guest was sent before are left out unless `send_again`. Nothing left
        to send, or a refusal to open, leaves it waiting."""
        async with self._answering:
            found = await self._waiting(request_id)
            stored = (await self._asked_of([found.id])).get(found.id, ())
            seen = await self._seen_by(found.user_id, stored)
            going = [one for one in stored if one in seen]
            asker = await self._access.load_viewer(found.user_id)
            try:
                files = await files_asked(self._access, asker, going)
            except TooManyFiles:
                raise RequestRefused(too_many_files(found.username)) from None
            if not files:
                raise RequestRefused(nothing_left(found.username))
            if not send_again:
                files -= await sent_to_guests.sent_to(self._db, found.user_id)
                if not files:
                    raise RequestRefused(all_sent_before(found.username))
            started = await self._sessions.start(
                viewer=admin,
                chosen=[Chosen.model_validate({"kind": kind, "id": one}) for kind, one in going],
                tunnel_id=tunnel_id,
                share_boxes=True,
                master_key=master_key,
            )
            self._approved = {
                session: held
                for session, held in self._approved.items()
                if self._sessions.facts(session) is not None
            }
            self._approved[started.session_id] = frozenset(files)
            await self._answered(found, "approved", started.session_id)

    async def still_asked(
        self, session_id: str, chosen: Sequence[Chosen]
    ) -> tuple[Sequence[Chosen], Collection[str] | None]:
        """The picks of a swap, and for one opened for a request the only files that may go as the
        offer is made: those approved that its guest may still see, so a file unshared or hidden
        since Approve does not go and one added to a thing since does not either. Any other
        swap's picks go as they are."""
        row = await self._db.fetch_one(ASKED_BY, (session_id,))
        if row is None:
            return chosen, None
        approved = sorted(self._approved.get(session_id, ()))
        return chosen, await seen_by_guest(self._db, str(row["user_id"]), approved)

    async def sent_whole(self, session_id: str, asset_ids: Sequence[str]) -> None:
        """Keep the files a swap opened for a request sent whole, for the guest who asked. A swap
        nobody asked for has no guest, and keeps nothing."""
        row = await self._db.fetch_one(ASKED_BY, (session_id,))
        if row is not None:
            await sent_to_guests.keep(
                self._db, str(row["user_id"]), session_id, list(asset_ids), self._now()
            )

    async def _waiting(self, request_id: str) -> SwapRequest:
        found = await self._one(request_id)
        if found is None:
            raise RequestMissing(request_id)
        if phase_of(found, self._now()) != "waiting":
            raise RequestRefused(NOT_WAITING)
        return found

    async def _answered(
        self,
        request: SwapRequest,
        state: str,
        session_id: str | None,
        *,
        by: Viewer | None = None,
        what: Asked | None = None,
    ) -> None:
        """Marks a request answered and tells its guest; a decline `by` an admin is recorded."""
        kind = messages.Kind.SWAP_APPROVED if state == "approved" else messages.Kind.SWAP_DECLINED
        async with self._db.write() as connection:
            await connection.execute(_ANSWER, (state, self._now(), session_id, request.id))
            if by is not None and what is not None:
                await recorded(
                    connection, by.id, "swap_declined", request.id, request.user_id, what
                )
            await messages.post_message(
                connection, request.user_id, kind, messages.Thing(ABOUT, request.id)
            )
            announce(EVERY_ADMIN, About.MESSAGES)
        log.info("swap.request_answered", request=request.id[-8:], state=state)

    async def _one(self, request_id: str) -> SwapRequest | None:
        row = await self._db.fetch_one(_ONE, (request_id,))
        return None if row is None else _request(row)

    async def _files_of(self, request_ids: Sequence[str]) -> dict[str, tuple[str, ...]]:
        """The files each of these requests names; at least one request is asked about."""
        statement, values = in_clause(_FILES, list(request_ids))
        files: dict[str, list[str]] = {}
        for row in await self._db.fetch_all(statement, values):
            files.setdefault(str(row["request_id"]), []).append(str(row["asset_id"]))
        return {key: tuple(sorted(value)) for key, value in files.items()}

    async def _asked_of(self, request_ids: Sequence[str]) -> dict[str, tuple[Key, ...]]:
        """What each request asks for: its things by kind in a card's order, then its files."""
        if not request_ids:
            return {}
        asked: dict[str, list[Key]] = {}
        statement, values = in_clause(_THINGS, list(request_ids))
        for row in await self._db.fetch_all(statement, values):
            asked.setdefault(str(row["request_id"]), []).append(
                (str(row["kind"]), str(row["thing_id"]))
            )
        for request_id, files in (await self._files_of(request_ids)).items():
            asked.setdefault(request_id, []).extend((FILE, one) for one in files)
        order = {kind: place for place, kind in enumerate((*THING_KINDS, FILE))}
        return {
            key: tuple(sorted(value, key=lambda one: (order[one[0]], one[1])))
            for key, value in asked.items()
        }

    async def mine(
        self,
        access: Repository,
        guest: Viewer,
        *,
        only: str | None = None,
        limit: int = LISTED,
        offset: int = 0,
    ) -> tuple[list[ShownRequest], int]:
        """A page of a User's own requests, newest first, and how many they have; with `only`, the
        one of that id."""
        rows = await self._db.fetch_all(
            _MINE, {"user": guest.id, "only": only, "limit": limit, "offset": offset}
        )
        (counted,) = await self._db.fetch_all(_MINE_TOTAL, (guest.id,))
        shown = await self._shown(access, guest, [_request(row) for row in rows], own=True)
        return shown, int(counted["total"])

    async def every(
        self,
        access: Repository,
        admin: Viewer,
        *,
        only: str | None = None,
        limit: int = LISTED,
        offset: int = 0,
    ) -> tuple[list[ShownRequest], int]:
        """A page of every guest's requests, waiting first, and how many there are; with `only`, the
        one of that id."""
        page = {"only": only, "now": self._now(), "limit": limit, "offset": offset}
        rows = await self._db.fetch_all(_EVERY, page)
        (counted,) = await self._db.fetch_all(_EVERY_TOTAL)
        shown = await self._shown(access, admin, [_request(row) for row in rows], own=False)
        return shown, int(counted["total"])

    async def files(
        self, access: Repository, viewer: Viewer, request_id: str, offset: int
    ) -> ShownRequest:
        """A request with a later page of its files: anybody's for an admin, their own for a guest."""
        found = await self._one(request_id)
        if found is None or not (viewer.is_admin or found.user_id == viewer.id):
            raise RequestMissing(request_id)
        own = not viewer.is_admin
        (shown,) = await self._shown(access, viewer, [found], own=own, start=offset)
        return shown

    async def _shown(
        self,
        access: Repository,
        viewer: Viewer,
        requests: Sequence[SwapRequest],
        *,
        own: bool,
        start: int = 0,
    ) -> list[ShownRequest]:
        """These requests as this reader may be told of them. What the reader may not see is left
        out unsaid; what the guest may not see any more is said to an admin alone (`own` False),
        and so is how many of the files asked for the guest was sent before."""
        stored = await self._asked_of([one.id for one in requests])
        asked: dict[str, set[Key]] = {}
        for one in requests:
            asked.setdefault(one.user_id, set()).update(stored.get(one.id, ()))
        seen = {guest_id: await self._seen_by(guest_id, keys) for guest_id, keys in asked.items()}
        # A card has no locked tile: with Hidden shut, what is in it is left out like the rest.
        reader = replace(viewer, concealment=Concealment.FULLY_GONE)
        readable = await self._readable(access, reader, set().union(*asked.values()))
        sent = (
            {}
            if own
            else {guest_id: await sent_to_guests.sent_to(self._db, guest_id) for guest_id in asked}
        )
        there = set() if own else await self._there(set().union(*asked.values()))
        pages: list[tuple[SwapRequest, list[Key], int, int, int]] = []
        deleted: dict[str, int] = {}
        for one in requests:
            things = [key for key in stored.get(one.id, ()) if key[0] != FILE]
            deleted[one.id] = 0 if own else sum(1 for key in things if key not in there)
            keys = [key for key in stored.get(one.id, ()) if key in readable]
            shared = [key for key in keys if key in seen[one.user_id]]
            gone = [] if own else [key for key in keys if key not in seen[one.user_id]]
            listed = [*shared, *gone]
            before = await self._sent_of(access, reader, listed, sent.get(one.user_id))
            page = listed[start : start + FILES_A_PAGE]
            pages.append((one, page, len(listed), len(gone), before))
        named = await self._named(
            access, reader, [key[1] for _, page, _, _, _ in pages for key in page if key[0] == FILE]
        )
        declined = {} if own else await self._declined_by(requests)
        return [
            ShownRequest(
                request=one,
                files=tuple(
                    self._said(key, named, readable, seen[one.user_id])
                    for key in page
                    if key[0] != FILE or key[1] in named
                ),
                total=total,
                unshared=gone,
                declined_by=declined.get(one.id),
                sent=before,
                deleted=deleted[one.id],
            )
            for one, page, total, gone, before in pages
        ]

    async def _declined_by(self, requests: Sequence[SwapRequest]) -> dict[str, Named]:
        """Who declined each of these that is declined, where History says."""
        ids = [one.id for one in requests if one.state == "declined"]
        if not ids:
            return {}
        statement, values = in_clause(_DECLINED_BY, ids)
        return {
            str(row["request_id"]): Named(str(row["id"]), str(row["name"]))
            for row in await self._db.fetch_all(statement, values)
        }

    async def _there(self, asked: Collection[Key]) -> set[Key]:
        """Which of the things asked for are still in the library, whoever may see them."""
        return set(await names_now(self._db, _by_kind(asked)))

    async def asked_said(self, reader: Viewer, request_ids: Sequence[str]) -> Mapping[str, Line]:
        """What each of these requests asks for, in words for this reader: the one file or thing
        by its kind and name, or how many of each kind. A request with nothing this reader may
        see is left out."""
        stored = await self._asked_of(list(request_ids))
        reader = replace(reader, concealment=Concealment.FULLY_GONE)
        every = set().union(*stored.values()) if stored else set()
        readable = await self._readable(self._access, reader, every)
        ones: list[str] = []
        pages: dict[str, list[Key]] = {}
        for request_id, keys in stored.items():
            pages[request_id] = [key for key in keys if key in readable]
            files = [one for kind, one in pages[request_id] if kind == FILE]
            ones += files if len(files) == 1 else []
        named = await self._named(self._access, reader, ones)
        names = {**readable, **{(FILE, one): file.name for one, file in named.items()}}
        said = {key: asked_line(seen, names) for key, seen in pages.items() if seen}
        return said

    @staticmethod
    def _said(
        key: Key,
        named: Mapping[str, AskedFile],
        readable: Mapping[Key, str | None],
        seen: Mapping[Key, int | None],
    ) -> AskedFile:
        """One file or thing of a page, with whether its guest may still see it."""
        kind, one = key
        if kind == FILE:
            return replace(named[one], shared=key in seen)
        return AskedFile(
            id=one,
            media_type=None,
            name=readable[key],
            art=None,
            shared=key in seen,
            kind=kind,
            files=seen.get(key),
        )

    async def _readable(
        self, access: Repository, reader: Viewer, asked: Collection[Key]
    ) -> Mapping[Key, str | None]:
        """What of these this reader may see: each file, and each thing with its name."""
        files = await access.visible_of(reader, [one for kind, one in asked if kind == FILE])
        things = await seen_things(access, reader, [one for one in asked if one[0] != FILE])
        return {**{(FILE, one): None for one in files}, **{k: v.name for k, v in things.items()}}

    async def _sent_of(
        self,
        access: Repository,
        reader: Viewer,
        listed: Sequence[Key],
        sent: Collection[str] | None,
    ) -> int:
        """How many of the files this request stands for its guest was sent before, as this
        reader may see them: the files asked for by a look, the files of things by one count."""
        if not sent or not listed:
            return 0
        if all(kind == FILE for kind, _one in listed):
            return sum(1 for _kind, one in listed if one in sent)
        return await access.count_visible(reader, self._sent_within(listed, sent))

    @staticmethod
    def _sent_within(listed: Sequence[Key], sent: Collection[str]) -> AssetFilter:
        """The files these things and files stand for that are among `sent`."""
        reach = reach_of([Chosen.model_validate({"kind": kind, "id": one}) for kind, one in listed])
        if reach is None:  # pragma: no cover (a caller hands at least one)
            raise ValueError("nothing asked for")
        return reach.also(Where("assets", tuple(sent)))

    async def sent_before(
        self, access: Repository, admin: Viewer, request_id: str, offset: int
    ) -> tuple[list[SentFile], int]:
        """A page of the files of a request its guest was sent before, and how many there are, as
        this admin may see them."""
        found = await self._one(request_id)
        if found is None:
            raise RequestMissing(request_id)
        reader = replace(admin, concealment=Concealment.FULLY_GONE)
        stored = (await self._asked_of([found.id])).get(found.id, ())
        readable = await self._readable(access, reader, stored)
        listed = [key for key in stored if key in readable]
        sent = await sent_to_guests.sent_to(self._db, found.user_id)
        if not sent or not listed:
            return [], 0
        page = await access.visible_assets(
            reader,
            limit=FILES_A_PAGE,
            offset=offset,
            asset_filter=self._sent_within(listed, sent),
            sort="oldest",
        )
        ids = [item.asset.id for item in page.items]
        return await self._with_dates(access, reader, found.user_id, ids), page.total

    async def guests_sent(
        self, admin: Viewer, *, limit: int, offset: int
    ) -> tuple[list[sent_to_guests.SentGuest], int]:
        """A page of the guests who were sent files this admin may see, and how many guests."""
        return await sent_to_guests.guests(self._db, admin, limit=limit, offset=offset)

    async def sent_to_guest(
        self, access: Repository, admin: Viewer, guest_id: str, offset: int
    ) -> tuple[list[SentFile], int]:
        """A page of everything one guest was sent that this admin may see now, newest first, and
        how many files that is."""
        reader = replace(admin, concealment=Concealment.FULLY_GONE)
        rows, total = await sent_to_guests.page_of(self._db, admin, guest_id, offset=offset)
        files = await self._with_dates(access, reader, guest_id, [one for one, _at in rows])
        return files, total

    async def _with_dates(
        self, access: Repository, reader: Viewer, guest_id: str, ids: Sequence[str]
    ) -> list[SentFile]:
        named = await self._named(access, reader, ids)
        when = await sent_to_guests.when_sent(self._db, guest_id, ids)
        said = [SentFile(named[one], when[one]) for one in ids if one in named and one in when]
        return sorted(said, key=lambda one: (-one.sent_at, one.file.id))

    async def _named(
        self, access: Repository, viewer: Viewer, asset_ids: Sequence[str]
    ) -> Mapping[str, AskedFile]:
        """These files by id, called what History calls them now."""
        views = await access.assets_of(viewer, asset_ids)
        names = await names_now(self._db, {"asset": list(views)})
        return {
            one: AskedFile(
                id=one,
                media_type=view.asset.media_type,
                name=names.get(("asset", one)),
                art=view.art_version,
                shared=True,
            )
            for one, view in views.items()
        }

    def now(self) -> int:
        """The clock the phases are read with."""
        return self._now()

    def handed(self, request: SwapRequest) -> tuple[str | None, str | None, int | None]:
        """The token while the swap waits for the guest's Sift and once a cut-off swap has a new one,
        the code while it is joined, and when the token runs out: read from the running swap, never
        from a row."""
        if request.session_id is None:
            return None, None, None
        facts = self._sessions.facts(request.session_id)
        if facts is None:
            return None, None, None
        extras = self._sessions.extras(request.session_id)
        expires = None if extras is None else extras.token_expires
        phase = phase_of(request, self._now())
        if phase == "open":
            return facts.token, None, expires
        if phase == "moving":
            if facts.token is not None:
                return facts.token, None, expires
            return None, facts.code, None
        return None, None, None
