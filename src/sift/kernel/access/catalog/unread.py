# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence

from sift.kernel.access.merging import staying
from sift.kernel.db import Database, in_clause
from sift.kernel.sql_splice import splice

_NAMELESS_USERNAME_FILENAMES = splice(
    """
SELECT a.id AS id, a.name AS name, l.filename AS filename
FROM usernames a
JOIN asset_locations l
  ON lower(l.filename) > lower(a.name)
 AND lower(l.filename) < lower(a.name) || char(1114111)
WHERE a.number IS NULL AND a.name <> '' AND {{STAYS}}
LIMIT ?
""",
    STAYS=staying("'username'", "a.id"),
)


async def filenames_for_nameless_usernames(db: Database, limit: int) -> list[tuple[str, str, str]]:
    rows = await db.fetch_all(_NAMELESS_USERNAME_FILENAMES, (limit,))
    return [(str(row["id"]), str(row["name"]), str(row["filename"])) for row in rows]


_UNFILED_FILENAMES = """
SELECT l.asset_id AS asset_id, l.filename AS filename
  FROM asset_locations l
 WHERE l.status = 'present'
   AND NOT EXISTS (SELECT 1 FROM asset_usernames f WHERE f.asset_id = l.asset_id)
"""

_UNREAD_BY_PICTURE = """
SELECT a.id AS asset_id
  FROM assets a
  JOIN asset_locations l ON l.asset_id = a.id AND l.status = 'present'
 WHERE a.width IS NOT NULL AND a.height IS NOT NULL
   AND (NOT EXISTS (SELECT 1 FROM watermark_scans s
                     WHERE s.asset_id = a.id AND s.revision = ? AND s.identity = a.identity)
        OR EXISTS (SELECT 1 FROM watermark_reads m
                    WHERE m.asset_id = a.id AND m.matcher_version IS NOT ?))
   AND NOT EXISTS (SELECT 1 FROM watermark_refusals r WHERE r.asset_id = a.id)
 GROUP BY a.id
 ORDER BY a.id
 LIMIT ?
"""

_COUNT_UNREAD_BY_PICTURE = """
SELECT COUNT(*) AS total FROM (
SELECT a.id AS asset_id
  FROM assets a
  JOIN asset_locations l ON l.asset_id = a.id AND l.status = 'present'
 WHERE a.width IS NOT NULL AND a.height IS NOT NULL
   AND (NOT EXISTS (SELECT 1 FROM watermark_scans s
                     WHERE s.asset_id = a.id AND s.revision = ? AND s.identity = a.identity)
        OR EXISTS (SELECT 1 FROM watermark_reads m
                    WHERE m.asset_id = a.id AND m.matcher_version IS NOT ?))
   AND NOT EXISTS (SELECT 1 FROM watermark_refusals r WHERE r.asset_id = a.id)
 GROUP BY a.id
 ORDER BY a.id
 LIMIT ?
)
"""

_UNREAD_BY_PICTURE_AMONG = """
SELECT a.id AS asset_id
  FROM assets a
  JOIN asset_locations l ON l.asset_id = a.id AND l.status = 'present'
 WHERE a.id IN (?*)
   AND a.width IS NOT NULL AND a.height IS NOT NULL
   AND (NOT EXISTS (SELECT 1 FROM watermark_scans s
                     WHERE s.asset_id = a.id AND s.revision = ? AND s.identity = a.identity)
        OR EXISTS (SELECT 1 FROM watermark_reads m
                    WHERE m.asset_id = a.id AND m.matcher_version IS NOT ?))
   AND NOT EXISTS (SELECT 1 FROM watermark_refusals r WHERE r.asset_id = a.id)
 GROUP BY a.id
"""

_PICTURE_READER_TABLES = (
    "SELECT name FROM sqlite_master WHERE type = 'table' AND name IN "
    "('watermark_scans', 'watermark_reads', 'watermark_refusals')"
)


async def filenames_of_unfiled_files(db: Database) -> list[tuple[str, str]]:
    rows = await db.sweep_all(_UNFILED_FILENAMES, what="unfiled filenames")
    return [(str(row["asset_id"]), str(row["filename"])) for row in rows]


async def _picture_reader_installed(db: Database) -> bool:
    rows = await db.fetch_all(_PICTURE_READER_TABLES)
    return len(rows) == 3


async def unread_by_picture(db: Database, revision: str, *, matcher: int, limit: int) -> list[str]:
    if not await _picture_reader_installed(db):
        return []
    rows = await db.fetch_all(_UNREAD_BY_PICTURE, (revision, matcher, limit))
    return [str(row["asset_id"]) for row in rows]


async def unread_by_picture_among(
    db: Database, revision: str, asset_ids: Sequence[str], *, matcher: int
) -> set[str]:
    wanted = list(asset_ids)
    if not wanted or not await _picture_reader_installed(db):
        return set()
    statement, bound = in_clause(_UNREAD_BY_PICTURE_AMONG, wanted)
    rows = await db.fetch_all(statement, [*bound, revision, matcher])
    return {str(row["asset_id"]) for row in rows}


async def count_unread_by_picture(db: Database, revision: str, *, matcher: int, limit: int) -> int:
    if not await _picture_reader_installed(db):
        return 0
    row = await db.fetch_one(_COUNT_UNREAD_BY_PICTURE, (revision, matcher, limit))
    return 0 if row is None else int(row["total"])
