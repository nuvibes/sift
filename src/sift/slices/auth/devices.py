# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where a user is signed in: the live sessions, named by kind of window, and ending them."""

from __future__ import annotations

import re
from dataclasses import dataclass

from sift.kernel.client import Client
from sift.kernel.db import Connection, Database

# No address is stored with a session, so none can be shown.
_LIVE = """
SELECT id, token_hash, client_kind, device_name, created_at, last_seen_at, outside
  FROM sessions WHERE user_id = ? AND expires_at > ?
 ORDER BY last_seen_at DESC, id DESC LIMIT 200
"""

_NOTE = """
UPDATE sessions SET device_id = ?, client_kind = ?, device_name = ?
 WHERE token_hash = ? RETURNING user_id
"""

#: Only the same user's sessions on the same device: a device id is the browser's to send, so
#: matching it alone would let anybody end anybody's session.
_REPLACED = """
DELETE FROM sessions
 WHERE user_id = ? AND device_id = ? AND token_hash != ?
 RETURNING token_hash
"""

_SWEEP = "DELETE FROM sessions WHERE expires_at <= ?"

# First match wins, so a browser that names another in its own string is found first.
_BROWSERS: tuple[tuple[str, str], ...] = (
    ("Electron/", "Sift"),
    ("Edg", "Edge"),
    ("OPR/", "Opera"),
    ("SamsungBrowser/", "Samsung Internet"),
    ("Firefox/", "Firefox"),
    ("FxiOS/", "Firefox"),
    ("CriOS/", "Chrome"),
    ("Chrome/", "Chrome"),
    ("Safari/", "Safari"),
)

_SYSTEMS: tuple[tuple[str, str], ...] = (
    ("iPhone", "iPhone"),
    ("iPad", "iPad"),
    ("Android", "Android"),
    ("CrOS", "ChromeOS"),
    ("Windows", "Windows"),
    ("Macintosh", "Mac"),
    ("Linux", "Linux"),
)

_EDGE = re.compile(r"Edg(e|A|iOS)?/")


def device_name(said: str | None, kind: str) -> str | None:
    """A device's name from what its browser says, in words from the two lists above only, so
    nothing the browser sent is kept; None where neither part is known."""
    text = said or ""
    browser = "Sift" if kind == "app" else None
    for mark, name in _BROWSERS:
        if browser is not None:
            break
        if mark == "Edg" and not _EDGE.search(text):
            continue
        if mark in text:
            browser = name
    system = next((name for mark, name in _SYSTEMS if mark in text), None)
    if browser is None:
        return None if system is None else f"Browser on {system}"
    return browser if system is None else f"{browser} on {system}"


async def note_sign_in(
    connection: Connection, token_hash: str, client: Client, name: str | None, *, now: int
) -> list[str]:
    """Write the device on a session just begun, end that user's older sessions on the same
    device, and clear every expired session; the token hashes of the ones ended."""
    noted = list(
        await connection.execute_fetchall(_NOTE, (client.device, client.kind, name, token_hash))
    )
    ended: list[str] = []
    if noted and client.device is not None:
        rows = await connection.execute_fetchall(
            _REPLACED, (noted[0]["user_id"], client.device, token_hash)
        )
        ended = [str(row["token_hash"]) for row in rows]
    await connection.execute(_SWEEP, (now,))
    return ended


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
    #: "Chrome on Windows", or None where the browser did not say.
    name: str | None = None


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
            name=None if row["device_name"] is None else str(row["device_name"]),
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
