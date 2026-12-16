# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where a user is signed in: the live sessions, named by kind of window, and ending them."""

from __future__ import annotations

from dataclasses import dataclass

from sift.kernel.db import Database

# No address is stored with a session, so none can be shown.
_LIVE = """
SELECT id, token_hash, client_kind, created_at, last_seen_at, outside
  FROM sessions WHERE user_id = ? AND expires_at > ?
 ORDER BY last_seen_at DESC, id DESC LIMIT 200
"""

_COUNTS = "SELECT user_id, COUNT(*) AS n FROM sessions WHERE expires_at > ? GROUP BY user_id"

#: The user is part of the question, so an id guessed or copied ends nobody else's session.
_END = "DELETE FROM sessions WHERE id = ? AND user_id = ? RETURNING token_hash"


@dataclass(frozen=True, slots=True)
class SignedIn:
    """One live session; `current` is the one asking."""

    id: str
    kind: str
    since: int
    last_seen: int
    current: bool
    #: Begun from outside the local network.
    outside: bool = False


async def live_sessions(
    database: Database, user_id: str, *, now: int, current: str
) -> list[SignedIn]:
    return [
        SignedIn(
            id=str(row["id"]),
            kind=str(row["client_kind"] or "unknown"),
            since=int(row["created_at"]),
            last_seen=int(row["last_seen_at"]),
            current=row["token_hash"] == current,
            outside=bool(row["outside"]),
        )
        for row in await database.fetch_all(_LIVE, (user_id, now))
    ]


async def sessions_per_user(database: Database, *, now: int) -> dict[str, int]:
    return {str(r["user_id"]): int(r["n"]) for r in await database.fetch_all(_COUNTS, (now,))}


async def end_session(database: Database, user_id: str, session_id: str) -> str | None:
    """End one of this user's sessions; its token hash, or None where they have no such one."""
    async with database.write() as connection:
        ended = list(await connection.execute_fetchall(_END, (session_id, user_id)))
    return str(ended[0]["token_hash"]) if ended else None
