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
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from sift.kernel import messages
from sift.kernel.access import Viewer
from sift.kernel.audience import EVERY_ADMIN, Audience
from sift.kernel.changes import About, announce
from sift.kernel.db import Connection, Database, Row, in_clause
from sift.kernel.ids import new_id
from sift.kernel.log import get_logger
from sift.slices.swap.models import MAX_CHOSEN, Chosen

if TYPE_CHECKING:  # pragma: no cover
    from sift.slices.swap.session import SwapSessions

log = get_logger(__name__)

#: As many files as a wall lets a person select at once, which is as many as a swap offers.
MOST_FILES: Final = MAX_CHOSEN
#: Requests one guest may have waiting at once, and may send in a day.
MOST_WAITING: Final = 3
MOST_A_DAY: Final = 10
#: The answered requests one guest keeps; past it the oldest go when they ask again.
KEPT: Final = 20
#: How long a request waits for an admin.
WAITS_SECONDS: Final = 14 * 24 * 60 * 60
#: The most requests the Swaps page lists.
MOST_LISTED: Final = 100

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
    # A guest's own list, and their counts of waiting and of today's.
    "CREATE INDEX IF NOT EXISTS ix_swap_requests_user ON swap_requests(user_id, asked_at)",
    # The Swaps page's list, waiting first.
    "CREATE INDEX IF NOT EXISTS ix_swap_requests_state ON swap_requests(state, asked_at)",
)

# The words each refusal says, as they are shown.
NO_REQUEST = "Sift couldn't find that request."
NOT_WAITING = "This request isn't waiting for an answer any more."
NOTHING_TO_ASK = "Choose files to ask for."
ADMINS_START = "You can start a swap yourself, under Swap with another Sift."
TOO_MANY_WAITING = (
    f"You have {MOST_WAITING} requests waiting. Withdraw one or wait for an answer, then ask again."
)
TOO_MANY_TODAY = "That's as many requests as one day allows. Try again tomorrow."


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
_COUNTS = (
    "SELECT COALESCE(SUM(state = 'waiting' AND expires_at > :now), 0) AS waiting,"
    " COALESCE(SUM(asked_at > :day), 0) AS today"
    " FROM swap_requests WHERE user_id = :guest"
)
_INSERT = (
    "INSERT INTO swap_requests (id, user_id, asked_at, expires_at, state)"
    " VALUES (?, ?, ?, ?, 'waiting')"
)
_INSERT_FILES = (
    "INSERT OR IGNORE INTO swap_request_files (request_id, asset_id)"
    " SELECT ?, value FROM json_each(?)"
)
_TRIM = (
    "DELETE FROM swap_requests WHERE id IN (SELECT id FROM swap_requests"
    " WHERE user_id = ? AND state != 'waiting' ORDER BY asked_at DESC, id DESC"
    " LIMIT -1 OFFSET ?)"
)
# A request, who asked, and the state of the swap it opened: one shape, read three ways. A guest's
# own are sought by their id, so others' requests cost them nothing.
_MINE = (
    "SELECT r.id, r.user_id, u.username, u.disabled, r.asked_at, r.expires_at, r.state,"
    " r.answered_at, r.session_id, s.state AS session_state"
    " FROM swap_requests r JOIN users u ON u.id = r.user_id"
    " LEFT JOIN swap_sessions s ON s.id = r.session_id"
    " WHERE r.user_id = :user AND (:only IS NULL OR r.id = :only)"
    " ORDER BY r.asked_at DESC, r.id DESC LIMIT :limit"
)
_EVERY = (
    "SELECT r.id, r.user_id, u.username, u.disabled, r.asked_at, r.expires_at, r.state,"
    " r.answered_at, r.session_id, s.state AS session_state"
    " FROM swap_requests r JOIN users u ON u.id = r.user_id"
    " LEFT JOIN swap_sessions s ON s.id = r.session_id"
    " WHERE (:only IS NULL OR r.id = :only)"
    " ORDER BY r.state = 'waiting' DESC, r.asked_at DESC, r.id DESC LIMIT :limit"
)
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
    files: tuple[str, ...] = ()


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
            await self._charge(connection, guest.id, now)
            await connection.execute(_INSERT, (request_id, guest.id, now, now + WAITS_SECONDS))
            await connection.execute(_INSERT_FILES, (request_id, json.dumps(sorted(seen))))
            await connection.execute(_TRIM, (guest.id, KEPT))
            await messages.post_to_admins(
                connection, messages.Kind.SWAP_ASKED, messages.Thing(ABOUT, request_id)
            )
            # The asker's own Requests page on another screen follows too.
            announce(Audience.of_user(guest.id), About.MESSAGES)
        log.info("swap.request_asked", request=request_id[-8:], files=len(seen))
        return request_id

    async def _charge(self, connection: Connection, guest_id: str, now: int) -> None:
        rows = list(
            await connection.execute_fetchall(
                _COUNTS, {"guest": guest_id, "now": now, "day": now - 86_400}
            )
        )
        if int(rows[0]["waiting"]) >= MOST_WAITING:
            raise RequestRefused(TOO_MANY_WAITING)
        if int(rows[0]["today"]) >= MOST_A_DAY:
            raise RequestRefused(TOO_MANY_TODAY)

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

    async def mine(self, guest: Viewer, only: str | None = None) -> list[tuple[SwapRequest, int]]:
        """A User's own requests, newest first, each with how many of its files they may see;
        with `only`, the one of that id."""
        rows = [
            _request(row)
            for row in await self._db.fetch_all(
                _MINE, {"user": guest.id, "only": only, "limit": KEPT}
            )
        ]
        stored = await self._files_of([one.id for one in rows])
        out = []
        for one in rows:
            seen = await seen_by_guest(self._db, guest.id, stored.get(one.id, ()))
            out.append((one, len(seen)))
        return out

    async def every(
        self, only: str | None = None
    ) -> list[tuple[SwapRequest, tuple[str, ...], int]]:
        """Every request for the Swaps page, waiting first: each with the files its guest may see
        now, and how many asked for they may not see any more; with `only`, the one of that id."""
        rows = [
            _request(row)
            for row in await self._db.fetch_all(_EVERY, {"only": only, "limit": MOST_LISTED})
        ]
        stored = await self._files_of([one.id for one in rows])
        out = []
        for one in rows:
            asked = stored.get(one.id, ())
            seen = await seen_by_guest(self._db, one.user_id, asked)
            shown = tuple(file for file in asked if file in seen)
            out.append((one, shown, len(asked) - len(shown)))
        return out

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
