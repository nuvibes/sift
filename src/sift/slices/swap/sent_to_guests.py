# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files each guest was sent in the swaps their requests opened, kept so a later request can
say which of its files that guest was sent before.

A row is a file this side sent whole in a swap opened by approving that guest's request, kept by
the identity of its bytes: a file deleted and imported again is a new row of the library with the
same identity, and is still one the guest was sent. It says sent, never received: the other Sift
answers with a count of what it added and names no file. A swap an admin started by hand has no
guest on record and writes nothing here.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from sift.kernel.access import Viewer
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling
from sift.kernel.db import Database
from sift.kernel.sql_splice import splice

# No reference from `identity`: the row outlives the file, for the same bytes imported again.
CREATE_SENT = """
CREATE TABLE IF NOT EXISTS swap_sent (
  user_id    TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  identity   TEXT NOT NULL,
  session_id TEXT REFERENCES swap_sessions(id) ON DELETE SET NULL,
  sent_at    INTEGER NOT NULL,
  PRIMARY KEY (user_id, identity)
) WITHOUT ROWID
"""
SENT_INDEXES = (
    # A guest's files, newest first: read off this alone.
    "CREATE INDEX IF NOT EXISTS ix_swap_sent_newest ON swap_sent(user_id, sent_at)",
)

#: The guests on one page, and the files named under each before the next page of them.
GUESTS_A_PAGE: Final = 20
SENT_A_PAGE: Final = 20

# A file sent again keeps the day it was first sent: sent is a fact, not a count.
_KEEP = (
    "INSERT INTO swap_sent (user_id, identity, session_id, sent_at)"
    " SELECT :guest, a.identity, :session, :now FROM json_each(:ids) j"
    " JOIN assets a ON a.id = j.value"  # nosemgrep: sift-no-asset-sql-outside-kernel
    " WHERE true ON CONFLICT(user_id, identity) DO NOTHING"
)
# The file each row is now: the one row of the library with those bytes, by its unique identity.
_IDS = (
    "SELECT a.id AS asset_id FROM swap_sent s"
    " JOIN assets a ON a.identity = s.identity"  # nosemgrep: sift-no-asset-sql-outside-kernel
    " WHERE s.user_id = ?"
)
_WHEN = (
    "SELECT a.id AS asset_id, s.sent_at FROM json_each(:ids) j"
    " JOIN assets a ON a.id = j.value"  # nosemgrep: sift-no-asset-sql-outside-kernel
    " JOIN swap_sent s ON s.user_id = :guest AND s.identity = a.identity"
)
# What one reader may be told was sent: a file there now that they may see, with Hidden shut
# unless theirs is open. A file deleted, or hidden from them, is neither named nor counted. The
# joins keep their order: led by what the reader may see, SQLite reads the whole library.
_SEEN_SENT = (
    "FROM swap_sent s"
    " CROSS JOIN assets a ON a.identity = s.identity"  # nosemgrep: sift-no-asset-sql-outside-kernel
    " CROSS JOIN viewer_assets v ON v.user_id = :viewer AND v.asset_id = a.id"
    " AND (:reveal = 1 OR v.concealed = 0)"
)
_PAGE = splice(
    "SELECT a.id AS asset_id, s.sent_at {{SEEN}}"
    " WHERE s.user_id = :guest ORDER BY s.sent_at DESC, a.id LIMIT :limit OFFSET :offset",
    SEEN=_SEEN_SENT,
)
_OF_GUEST = splice("SELECT COUNT(*) AS total {{SEEN}} WHERE s.user_id = :guest", SEEN=_SEEN_SENT)
# The requests are counted for the page alone: beside the grouping, they are counted for every file.
_GUESTS = splice(
    "SELECT u.id, u.username, g.files, g.newest,"
    " (SELECT COUNT(*) FROM swap_requests r WHERE r.user_id = u.id) AS requests"
    " FROM (SELECT s.user_id, COUNT(*) AS files, MAX(s.sent_at) AS newest {{SEEN}}"
    " GROUP BY s.user_id ORDER BY newest DESC, s.user_id LIMIT :limit OFFSET :offset) g"
    " JOIN users u ON u.id = g.user_id ORDER BY g.newest DESC, u.id",
    SEEN=_SEEN_SENT,
)
_GUESTS_TOTAL = splice("SELECT COUNT(DISTINCT s.user_id) AS total {{SEEN}}", SEEN=_SEEN_SENT)


def _reader(reader: Viewer) -> dict[str, object]:
    return {"viewer": reader.id, "reveal": 1 if reader.show_hidden else 0}


@dataclass(frozen=True, slots=True)
class SentGuest:
    """A guest who was sent files: how many of them the reader may see, when the last of those
    was sent, and how many requests the guest has kept."""

    id: str
    username: str
    files: int
    newest: int
    requests: int


async def keep(
    database: Database, guest_id: str, session_id: str, asset_ids: Sequence[str], now: int
) -> None:
    """Write down that this guest was sent these files in this swap; a file sent again keeps the
    day and the swap it was first sent in. Told, so the Swaps page an admin has open reads what
    was sent again."""
    async with telling(database, EVERY_ADMIN, About.JOBS) as connection:
        await connection.execute(
            _KEEP,
            {"guest": guest_id, "session": session_id, "now": now, "ids": json.dumps(asset_ids)},
        )


async def sent_to(database: Database, guest_id: str) -> frozenset[str]:
    """Every file in the library now that this guest was sent: one range of the table's key,
    and a seek of the library per row."""
    rows = await database.fetch_all(_IDS, (guest_id,))
    return frozenset(str(row["asset_id"]) for row in rows)


async def when_sent(
    database: Database, guest_id: str, asset_ids: Sequence[str]
) -> Mapping[str, int]:
    """When each of these files was last sent to this guest: a seek per id."""
    if not asset_ids:
        return {}
    rows = await database.fetch_all(_WHEN, {"guest": guest_id, "ids": json.dumps(asset_ids)})
    return {str(row["asset_id"]): int(row["sent_at"]) for row in rows}


async def page_of(
    database: Database, reader: Viewer, guest_id: str, *, limit: int = SENT_A_PAGE, offset: int = 0
) -> tuple[list[tuple[str, int]], int]:
    """A page of the files this guest was sent that this reader may see, newest first, and how
    many of those there are."""
    seen = {**_reader(reader), "guest": guest_id}
    rows = await database.fetch_all(_PAGE, {**seen, "limit": limit, "offset": offset})
    (counted,) = await database.fetch_all(_OF_GUEST, seen)
    return [(str(row["asset_id"]), int(row["sent_at"])) for row in rows], int(counted["total"])


async def guests(
    database: Database, reader: Viewer, *, limit: int = GUESTS_A_PAGE, offset: int = 0
) -> tuple[list[SentGuest], int]:
    """A page of the guests who were sent files this reader may see, the newest sending first,
    and how many guests that is. Each guest's count is of those files alone."""
    seen = _reader(reader)
    rows = await database.fetch_all(_GUESTS, {**seen, "limit": limit, "offset": offset})
    (counted,) = await database.fetch_all(_GUESTS_TOTAL, seen)
    found = [
        SentGuest(
            id=str(row["id"]),
            username=str(row["username"]),
            files=int(row["files"]),
            newest=int(row["newest"]),
            requests=int(row["requests"]),
        )
        for row in rows
    ]
    return found, int(counted["total"])
