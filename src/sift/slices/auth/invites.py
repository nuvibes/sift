# SPDX-License-Identifier: AGPL-3.0-or-later
"""Invite links: a guest chooses their own password from a link that works once, for a week.

Only the token's hash is stored, and a user has one at most: a new link ends the last.
"""

from __future__ import annotations

from dataclasses import dataclass

from sift.kernel.db import Connection, Database
from sift.slices.auth.crypto import hash_token, new_token
from sift.slices.auth.errors import NoSuchInvite
from sift.slices.auth.tuning import INVITE_SECONDS

_KEEP = """
INSERT INTO invites (user_id, token_hash, expires_at) VALUES (?, ?, ?)
ON CONFLICT(user_id) DO UPDATE SET token_hash = excluded.token_hash, expires_at = excluded.expires_at
"""

#: A guest turned off has no working link, whatever was sent before.
_FIND = """
SELECT i.user_id, u.username FROM invites i JOIN users u ON u.id = i.user_id
 WHERE i.token_hash = ? AND i.expires_at > ? AND u.disabled = 0 AND u.role = 'guest'
"""

_SPEND = "DELETE FROM invites WHERE token_hash = ? AND user_id = ?"
_FORGET = "DELETE FROM invites WHERE user_id = ?"
_WAITING = "SELECT user_id, expires_at FROM invites WHERE expires_at > ?"


@dataclass(frozen=True, slots=True)
class Invite:
    """A link's token, in the clear only here, and when it stops working."""

    token: str
    expires_at: int


@dataclass(frozen=True, slots=True)
class Invited:
    user_id: str
    username: str


async def forget_invite(connection: Connection, user_id: str) -> None:
    await connection.execute(_FORGET, (user_id,))


async def waiting_invites(database: Database, *, now: int) -> dict[str, int]:
    """When each user's unused link stops working, for the links that still work."""
    rows = await database.fetch_all(_WAITING, (now,))
    return {str(row["user_id"]): int(row["expires_at"]) for row in rows}


async def make_invite(database: Database, user_id: str, *, now: int) -> Invite:
    made = Invite(token=new_token(), expires_at=now + INVITE_SECONDS)
    await database.execute(_KEEP, (user_id, hash_token(made.token), made.expires_at))
    return made


async def who_is_invited(database: Database, token: str, *, now: int) -> Invited:
    row = await database.fetch_one(_FIND, (hash_token(token), now))
    if row is None:
        raise NoSuchInvite("that link doesn't work")
    return Invited(str(row["user_id"]), str(row["username"]))


async def spend_invite(connection: Connection, token: str, user_id: str) -> None:
    """Use the link up inside the write that sets the password, so it can only be used once."""
    cursor = await connection.execute(_SPEND, (hash_token(token), user_id))
    if cursor.rowcount != 1:
        raise NoSuchInvite("that link doesn't work")
