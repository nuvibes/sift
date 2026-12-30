# SPDX-License-Identifier: AGPL-3.0-or-later
"""Files that arrived in a span of time, counted as one user may see them now, departed files
included."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, Final

from sift.kernel.access.held_places import gone_file_held
from sift.kernel.db import Row, in_clause
from sift.kernel.ledger import NAME_NOW
from sift.kernel.sql_splice import splice

#: How a reader runs a statement: a `Database.fetch_all` bound method, or what a feature hands in.
Fetch = Callable[[str, Mapping[str, Any]], Awaitable[Sequence[Row]]]

# Whether the user's Hidden held a file of `a` with no place left, which has no row to say so.
_HELD = gone_file_held("a.id").replace(":viewer", ":user")

#: Files that arrived, counted over what this user may see now, with those whose library folder was
#: removed for an admin; no row when none did.
_FILES_ADDED: Final = splice(
    """
SELECT '' AS key, COUNT(*) AS whole, SUM(x.concealed) AS hidden
  FROM (SELECT va.concealed AS concealed
          FROM assets a INDEXED BY ix_assets_added_id
          CROSS JOIN viewer_assets va ON va.user_id = :user AND va.asset_id = a.id
         WHERE a.added_at >= :start AND a.added_at < :end
        UNION ALL
        SELECT {{HELD}}
          FROM assets a INDEXED BY ix_assets_added_id
          CROSS JOIN placeless_assets lone ON lone.asset_id = a.id AND a.stranded_at IS NOT NULL
         WHERE a.added_at >= :start AND a.added_at < :end
           AND EXISTS (SELECT 1 FROM users u WHERE u.id = :user AND u.role = 'admin')
           AND NOT EXISTS (SELECT 1 FROM viewer_assets has
                            WHERE has.user_id = :user AND has.asset_id = a.id)
        UNION ALL
        SELECT COALESCE(v.concealed, 0)
          FROM file_departures f
          LEFT JOIN file_departure_viewers v ON v.user_id = :user AND v.asset_id = f.asset_id
         WHERE f.arrived_at >= :start AND f.arrived_at < :end
           AND (v.user_id IS NOT NULL
                OR (f.viewers_known = 0
                    AND EXISTS (SELECT 1 FROM users u WHERE u.id = :user AND u.role = 'admin')))) x
HAVING COUNT(*) > 0
""",
    HELD=_HELD,
)

#: The same by Site, a hidden Site hiding every file it reaches.
_FILES_ADDED_BY_SITE: Final = splice(
    """
SELECT x.site_id AS key, COUNT(*) AS whole,
       CASE WHEN EXISTS (SELECT 1 FROM site_user_state h
                          WHERE h.user_id = :user AND h.site_id = x.site_id AND h.hidden = 1)
            THEN COUNT(*) ELSE SUM(x.concealed) END AS hidden
  FROM (SELECT DISTINCT a.id, u.site_id, va.concealed
          FROM assets a INDEXED BY ix_assets_added_id
          CROSS JOIN viewer_assets va ON va.user_id = :user AND va.asset_id = a.id
          JOIN asset_usernames au ON au.asset_id = a.id
          JOIN usernames u ON u.id = au.username_id
         WHERE a.added_at >= :start AND a.added_at < :end
        UNION ALL
        SELECT DISTINCT a.id, u.site_id, {{HELD}}
          FROM assets a INDEXED BY ix_assets_added_id
          CROSS JOIN placeless_assets lone ON lone.asset_id = a.id AND a.stranded_at IS NOT NULL
          JOIN asset_usernames au ON au.asset_id = a.id
          JOIN usernames u ON u.id = au.username_id
         WHERE a.added_at >= :start AND a.added_at < :end
           AND EXISTS (SELECT 1 FROM users w WHERE w.id = :user AND w.role = 'admin')
           AND NOT EXISTS (SELECT 1 FROM viewer_assets has
                            WHERE has.user_id = :user AND has.asset_id = a.id)
        UNION ALL
        SELECT f.asset_id, j.value, COALESCE(v.concealed, 0)
          FROM file_departures f
          JOIN json_each(f.site_ids) j
          LEFT JOIN file_departure_viewers v ON v.user_id = :user AND v.asset_id = f.asset_id
         WHERE f.arrived_at >= :start AND f.arrived_at < :end
           AND (v.user_id IS NOT NULL
                OR (f.viewers_known = 0
                    AND EXISTS (SELECT 1 FROM users w WHERE w.id = :user AND w.role = 'admin')))) x
 GROUP BY x.site_id
""",
    HELD=_HELD,
)

#: Downloads that finished in the span, for the user who asked for them.
_DOWNLOADS_FINISHED: Final = """
SELECT '' AS key, COUNT(*) AS whole, SUM(COALESCE(va.concealed, 1)) AS hidden
  FROM downloads d
  LEFT JOIN viewer_assets va ON va.user_id = :user AND va.asset_id = d.asset_id
 WHERE d.state = 'done' AND d.finished_at >= :start AND d.finished_at < :end
   AND (d.requested_by = :user
        OR (d.requested_by IS NULL
            AND EXISTS (SELECT 1 FROM users u WHERE u.id = :user AND u.role = 'admin')))
HAVING COUNT(*) > 0
"""

_DOWNLOAD_BYTES: Final = """
SELECT '' AS key, SUM(a.size_bytes) AS whole,
       SUM(COALESCE(va.concealed, 1) * a.size_bytes) AS hidden
  FROM downloads d
  JOIN assets a ON a.id = d.asset_id
  LEFT JOIN viewer_assets va ON va.user_id = :user AND va.asset_id = a.id
 WHERE d.state = 'done' AND d.finished_at >= :start AND d.finished_at < :end
   AND (d.requested_by = :user
        OR (d.requested_by IS NULL
            AND EXISTS (SELECT 1 FROM users u WHERE u.id = :user AND u.role = 'admin')))
HAVING SUM(a.size_bytes) > 0
"""

#: The statements by name, for a test that holds each to the stored verdict.
STATEMENTS: Final[Mapping[str, str]] = {
    "files_added": _FILES_ADDED,
    "files_added_by_site": _FILES_ADDED_BY_SITE,
    "downloads_finished": _DOWNLOADS_FINISHED,
    "download_bytes": _DOWNLOAD_BYTES,
}


async def files_added(fetch: Fetch, *, user_id: str, start: int, end: int) -> Sequence[Row]:
    """The files that arrived in `[start, end)` this user may see: one row, or none."""
    return await fetch(_FILES_ADDED, {"user": user_id, "start": start, "end": end})


async def files_added_by_site(fetch: Fetch, *, user_id: str, start: int, end: int) -> Sequence[Row]:
    """`files_added`, one row per Site (`key` is the Site's id), for files under a username."""
    return await fetch(_FILES_ADDED_BY_SITE, {"user": user_id, "start": start, "end": end})


async def downloads_finished(fetch: Fetch, *, user_id: str, start: int, end: int) -> Sequence[Row]:
    """The downloads that finished in `[start, end)` for this user: one row, or none."""
    return await fetch(_DOWNLOADS_FINISHED, {"user": user_id, "start": start, "end": end})


async def download_bytes(fetch: Fetch, *, user_id: str, start: int, end: int) -> Sequence[Row]:
    """The bytes of the files those downloads brought that are still here: one row, or none."""
    return await fetch(_DOWNLOAD_BYTES, {"user": user_id, "start": start, "end": end})


# Named as the file's own page names it, else by the last name it had on disk.
_FILE_NAMES = splice(
    """
SELECT n.id AS id, COALESCE(n.name,
       (SELECT l.filename FROM asset_locations l WHERE l.asset_id = n.id
         ORDER BY l.last_seen_at DESC LIMIT 1), 'an unnamed file') AS name
  FROM ({{NAMED}}) n
""",
    NAMED=NAME_NOW["asset"],
)


FetchListed = Callable[[str, Sequence[Any]], Awaitable[Sequence[Row]]]


async def file_names(fetch: FetchListed, ids: Sequence[str]) -> Sequence[Row]:
    """The names of these files, for a card that names one."""
    if not ids:
        return []
    sql, params = in_clause(_FILE_NAMES, list(ids))
    return await fetch(sql, params)


#: Whether a file is still in the library, `{file}` its id, for a reader that keeps its own rows.
STILL_HERE = "EXISTS (SELECT 1 FROM assets still WHERE still.id = {file})"

#: One user's hidden files, the user bound first: the small side to count a table's rows from.
HIDDEN_FILES = (
    "SELECT hid.asset_id FROM viewer_assets hid INDEXED BY ix_viewer_assets_concealed"
    " WHERE hid.user_id = ? AND hid.concealed = 1"
)
