# SPDX-License-Identifier: AGPL-3.0-or-later
"""A guest's request for a swap: files they may see, asked for on this library, opened by an admin.

A request is rows here and nothing else: who asked, when, and the ids of the files asked for. No
address and no device is asked for, and asking sends nothing anywhere. An admin's approval opens an
ordinary swap through `SwapSessions.start`, holding the files of the request; the guest's own Sift
then joins it with the token, through its own tunnel, as any swap is joined.

The files are read again through what that guest may see each time the request is shown and once
more when the swap is opened, so a request never shows or opens a file the guest could not see then.
A file hidden from the guest since they asked is simply left out on their side, and a request with
nothing left reads to them exactly as a declined one.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Final

from sift.kernel import messages
from sift.kernel.access import Concealment, Repository, Viewer
from sift.kernel.access.history_names import names_now
from sift.kernel.audience import EVERY_ADMIN, Audience
from sift.kernel.changes import About, announce
from sift.kernel.db import Database, Row, in_clause
from sift.kernel.ids import new_id
from sift.kernel.log import get_logger
from sift.slices.swap.models import MAX_CHOSEN, Chosen

if TYPE_CHECKING:  # pragma: no cover
    from sift.slices.swap.session import SwapSessions

log = get_logger(__name__)

#: As many files as a wall lets a person select at once, which is as many as a swap offers.
MOST_FILES: Final = MAX_CHOSEN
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
REQUEST_INDEXES = (
    # A guest's own list.
    "CREATE INDEX IF NOT EXISTS ix_swap_requests_user ON swap_requests(user_id, asked_at)",
    # The Swaps page's list, waiting first.
    "CREATE INDEX IF NOT EXISTS ix_swap_requests_state ON swap_requests(state, asked_at)",
)

# The words each refusal says, as they are shown.
NO_REQUEST = "Sift couldn't find that request."
NOT_WAITING = "This request isn't waiting for an answer any more."
NOTHING_TO_ASK = "Choose files to ask for."
ADMINS_START = "You can start a swap yourself, under Swap with another Sift."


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
_ASKED_BY = "SELECT user_id FROM swap_requests WHERE session_id = ?"
_ONE = (
    "SELECT r.id, r.user_id, u.username, u.disabled, r.asked_at, r.expires_at, r.state,"
    " r.answered_at, r.session_id, s.state AS session_state"
    " FROM swap_requests r JOIN users u ON u.id = r.user_id"
    " LEFT JOIN swap_sessions s ON s.id = r.session_id"
    " WHERE r.id = ?"
)
_FILES = "SELECT request_id, asset_id FROM swap_request_files WHERE request_id IN (?*)"
_ANSWER = (
    "UPDATE swap_requests SET state = ?, answered_at = ?, session_id = ?"
    " WHERE id = ? AND state = 'waiting'"
)
_WITHDRAW = (
    "UPDATE swap_requests SET state = 'withdrawn', answered_at = ?"
    " WHERE id = ? AND user_id = ? AND state = 'waiting'"
)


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
    """One file of a request as its reader may see it, and whether its guest still may."""

    id: str
    media_type: str
    name: str | None
    art: str | None
    shared: bool


@dataclass(frozen=True, slots=True)
class ShownRequest:
    """A request for one reader: a page of its files, how many of them this reader may see in all,
    and how many of those its guest may not see any more."""

    request: SwapRequest
    files: tuple[AskedFile, ...]
    total: int
    unshared: int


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


def guest_phase(phase: str) -> str:
    """A request with nothing left to send is declined, as the guest reads it."""
    return "declined" if phase == "emptied" else phase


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


class SwapRequests:
    """Asking, withdrawing, listing and answering requests; opening goes through the sessions."""

    def __init__(
        self,
        database: Database,
        sessions: SwapSessions,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._db = database
        self._sessions = sessions
        # One answer at a time: a swap is opened between reading a request and marking it.
        self._answering = asyncio.Lock()
        self._clock = clock

    def _now(self) -> int:
        return int(self._clock())

    async def ask(self, guest: Viewer, asset_ids: Sequence[str]) -> str:
        """A guest asks for these files; those they may not see now are left out, as missing.
        Answers the new request's id."""
        if guest.is_admin:
            raise RequestRefused(ADMINS_START)
        seen = await seen_by_guest(self._db, guest.id, asset_ids)
        if not seen:
            raise RequestRefused(NOTHING_TO_ASK)
        now = self._now()
        request_id = new_id()
        async with self._db.write() as connection:
            await connection.execute(_INSERT, (request_id, guest.id, now, now + WAITS_SECONDS))
            await connection.execute(_INSERT_FILES, (request_id, json.dumps(sorted(seen))))
            await connection.execute(
                _TRIM, {"guest": guest.id, "expired": now - 86_400, "kept": KEPT}
            )
            await messages.post_to_admins(
                connection, messages.Kind.SWAP_ASKED, messages.Thing(ABOUT, request_id)
            )
            # The asker's own Requests page on another screen follows too.
            announce(Audience.of_user(guest.id), About.MESSAGES)
        log.info("swap.request_asked", request=request_id[-8:], files=len(seen))
        return request_id

    async def withdraw(self, guest: Viewer, request_id: str) -> None:
        """The guest takes back a request of theirs that is still waiting."""
        async with self._answering:
            found = await self._one(request_id)
            if found is None or found.user_id != guest.id:
                raise RequestMissing(request_id)
            async with self._db.write() as connection:
                cursor = await connection.execute(_WITHDRAW, (self._now(), request_id, guest.id))
                if not cursor.rowcount:
                    raise RequestRefused(NOT_WAITING)
                # Every admin's message about it is shown only while it waits.
                announce(EVERY_ADMIN, About.MESSAGES)

    async def decline(self, request_id: str) -> None:
        """An admin declines a waiting request; the guest is told, with no reason."""
        async with self._answering:
            found = await self._waiting(request_id)
            await self._answered(found, "declined", None)

    async def approve(
        self, admin: Viewer, request_id: str, *, tunnel_id: str, master_key: bytes | None
    ) -> None:
        """Open a swap holding the files of the request the guest may still see, or end it as
        emptied when none are left. A refusal to open leaves it waiting."""
        async with self._answering:
            found = await self._waiting(request_id)
            stored = await self._files_of([found.id])
            seen = await seen_by_guest(self._db, found.user_id, stored.get(found.id, ()))
            if not seen:
                await self._answered(found, "emptied", None)
            else:
                started = await self._sessions.start(
                    viewer=admin,
                    chosen=[Chosen(kind="asset", id=one) for one in sorted(seen)],
                    tunnel_id=tunnel_id,
                    share_boxes=True,
                    master_key=master_key,
                )
                await self._answered(found, "approved", started.session_id)

    async def still_asked(self, session_id: str, chosen: Sequence[Chosen]) -> Sequence[Chosen]:
        """The picks of a swap opened for a request that its guest may still see, as the offer
        is made: a file unshared or hidden since Approve does not go. Any other swap's picks
        are answered as they are."""
        row = await self._db.fetch_one(_ASKED_BY, (session_id,))
        if row is None:
            return chosen
        files = [one.id for one in chosen if one.kind == "asset"]
        seen = await seen_by_guest(self._db, str(row["user_id"]), files)
        return [one for one in chosen if one.kind == "asset" and one.id in seen]

    async def _waiting(self, request_id: str) -> SwapRequest:
        found = await self._one(request_id)
        if found is None:
            raise RequestMissing(request_id)
        if phase_of(found, self._now()) != "waiting":
            raise RequestRefused(NOT_WAITING)
        return found

    async def _answered(self, request: SwapRequest, state: str, session_id: str | None) -> None:
        kind = messages.Kind.SWAP_APPROVED if state == "approved" else messages.Kind.SWAP_DECLINED
        async with self._db.write() as connection:
            await connection.execute(_ANSWER, (state, self._now(), session_id, request.id))
            await messages.post_message(
                connection, request.user_id, kind, messages.Thing(ABOUT, request.id)
            )
            announce(EVERY_ADMIN, About.MESSAGES)
        log.info("swap.request_answered", request=request.id[-8:], state=state)

    async def _one(self, request_id: str) -> SwapRequest | None:
        row = await self._db.fetch_one(_ONE, (request_id,))
        return None if row is None else _request(row)

    async def _files_of(self, request_ids: Sequence[str]) -> dict[str, tuple[str, ...]]:
        if not request_ids:
            return {}
        statement, values = in_clause(_FILES, list(request_ids))
        files: dict[str, list[str]] = {}
        for row in await self._db.fetch_all(statement, values):
            files.setdefault(str(row["request_id"]), []).append(str(row["asset_id"]))
        return {key: tuple(sorted(value)) for key, value in files.items()}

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
        """These requests as this reader may be told of them. A file the reader may not see is left
        out unsaid; one the guest may not see any more is said to an admin alone (`own` False)."""
        stored = await self._files_of([one.id for one in requests])
        asked: dict[str, set[str]] = {}
        for one in requests:
            asked.setdefault(one.user_id, set()).update(stored.get(one.id, ()))
        seen = {
            guest_id: await seen_by_guest(self._db, guest_id, sorted(ids))
            for guest_id, ids in asked.items()
        }
        # A card has no locked tile: with Hidden shut, what is in it is left out like the rest.
        reader = replace(viewer, concealment=Concealment.FULLY_GONE)
        readable = await access.visible_of(reader, sorted(set().union(*asked.values())))
        pages: list[tuple[SwapRequest, list[str], int, int]] = []
        for one in requests:
            files = [file for file in stored.get(one.id, ()) if file in readable]
            shared = [file for file in files if file in seen[one.user_id]]
            gone = [] if own else [file for file in files if file not in seen[one.user_id]]
            listed = [*shared, *gone]
            page = listed[start : start + FILES_A_PAGE]
            pages.append((one, page, len(listed), len(gone)))
        named = await self._named(
            access, reader, [file for _, page, _, _ in pages for file in page]
        )
        return [
            ShownRequest(
                request=one,
                files=tuple(
                    replace(named[file], shared=file in seen[one.user_id])
                    for file in page
                    if file in named
                ),
                total=total,
                unshared=gone,
            )
            for one, page, total, gone in pages
        ]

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
        """The token while the swap waits for the guest's Sift, the code once it has joined, and
        when the token runs out: read from the running swap, never from a row."""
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
            return None, facts.code, None
        return None, None, None
