# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time

from sift.kernel.db import Connection, Database

_LINK_ASSET_USERNAME_IN_POST = (
    "INSERT INTO asset_usernames (asset_id, username_id, source, decided_at, post_id) "
    "VALUES (?, ?, ?, ?, ?) ON CONFLICT(asset_id, username_id) DO NOTHING"
)

_FILES_IN_POST = (
    "SELECT asset_id FROM asset_usernames WHERE username_id = ? AND post_id = ? ORDER BY asset_id"
)


async def link_username_to_asset_in_post_on(
    connection: Connection,
    *,
    asset_id: str,
    username_id: str,
    post_id: str,
    source: str | None = None,
) -> bool:
    cursor = await connection.execute(
        _LINK_ASSET_USERNAME_IN_POST, (asset_id, username_id, source, int(time.time()), post_id)
    )
    return bool(cursor.rowcount)


async def files_in_post(db: Database, *, username_id: str, post_id: str) -> list[str]:
    rows = await db.fetch_all(_FILES_IN_POST, (username_id, post_id))
    return [str(row["asset_id"]) for row in rows]


_FILINGS_WITHOUT_A_POST = """
SELECT f.asset_id AS asset_id, f.username_id AS username_id, MIN(l.filename) AS filename
  FROM asset_usernames f
  JOIN asset_locations l ON l.asset_id = f.asset_id AND l.status = 'present'
 WHERE f.source IN (?, ?) AND f.post_id IS NULL
 GROUP BY f.asset_id, f.username_id
"""

_SET_FILING_POST = (
    "UPDATE asset_usernames SET post_id = ?"
    " WHERE asset_id = ? AND username_id = ? AND post_id IS NULL"
)


async def filings_without_a_post(
    db: Database, sources: tuple[str, str]
) -> list[tuple[str, str, str]]:
    rows = await db.fetch_all(_FILINGS_WITHOUT_A_POST, sources)
    return [(str(row["asset_id"]), str(row["username_id"]), str(row["filename"])) for row in rows]


async def set_filing_post_on(
    connection: Connection, *, asset_id: str, username_id: str, post_id: str
) -> bool:
    cursor = await connection.execute(_SET_FILING_POST, (post_id, asset_id, username_id))
    return bool(cursor.rowcount)
