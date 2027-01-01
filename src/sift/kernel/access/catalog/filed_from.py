# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence

from sift.kernel.access.default_covers import ART_MARKS
from sift.kernel.access.merging import staying
from sift.kernel.access.viewer import Viewer
from sift.kernel.access.visibility_verdict import FILE_SEEN_BY_VIEWER, seen_by
from sift.kernel.db import Database, in_clause, point_read
from sift.kernel.serving import art_version
from sift.kernel.sql_splice import splice

_FILED_FROM = splice(
    "SELECT COUNT(DISTINCT link.asset_id) AS total FROM asset_usernames link"
    " WHERE link.source IN (:first, :second) AND {{SEEN}}",
    SEEN=FILE_SEEN_BY_VIEWER,
)


async def count_files_filed_from(db: Database, viewer: Viewer, sources: tuple[str, str]) -> int:
    row = await db.fetch_one(_FILED_FROM, _filed_by(viewer, sources))
    return 0 if row is None else int(row["total"])


_FILING_USERNAMES = splice(
    """
SELECT COUNT(*) AS total
  FROM (SELECT 1 FROM asset_usernames link
         WHERE link.source IN (:first, :second) AND {{SEEN}}
         GROUP BY link.username_id)
""",
    SEEN=FILE_SEEN_BY_VIEWER,
)

_FILING_GROUPS = splice(
    """
SELECT link.username_id AS username_id, a.name AS name, p.name AS site,
       a.person_id AS person_id, COUNT(DISTINCT link.asset_id) AS files
  FROM asset_usernames link
  JOIN usernames a ON a.id = link.username_id
  LEFT JOIN sites p ON p.id = a.site_id
 WHERE link.source IN (:first, :second) AND {{SEEN}} AND {{STAYS}}
 GROUP BY link.username_id, a.name, p.name, a.person_id
 ORDER BY files DESC, link.username_id
 LIMIT :limit OFFSET :offset
""",
    SEEN=FILE_SEEN_BY_VIEWER,
    STAYS=staying("'username'", "a.id"),
)

_FILING_POSITION = splice(
    """
WITH filed AS (
  SELECT link.username_id AS username_id, COUNT(DISTINCT link.asset_id) AS files
    FROM asset_usernames link
    JOIN usernames a ON a.id = link.username_id
   WHERE link.source IN (:first, :second) AND {{SEEN}} AND {{STAYS}}
   GROUP BY link.username_id
)
SELECT (SELECT COUNT(*) FROM filed o
         WHERE o.files > t.files
            OR (o.files = t.files AND o.username_id < t.username_id)) AS at
  FROM filed t
 WHERE t.username_id = :username
""",
    SEEN=FILE_SEEN_BY_VIEWER,
    STAYS=staying("'username'", "a.id"),
)

_FILES_FILED_UNDER = point_read(
    "catalog.files_filed_under",
    splice(
        """
SELECT f.asset_id AS asset_id, MIN(l.filename) AS filename,
       {{ART_MARKS}} AS art_marks
  FROM asset_usernames f
  JOIN asset_locations l ON l.asset_id = f.asset_id
 WHERE f.username_id = ? AND f.source IN (?, ?)
 GROUP BY f.asset_id
 ORDER BY f.asset_id
 LIMIT ?
""",
        ART_MARKS=ART_MARKS.format(asset="f.asset_id"),
    ),
)

_ART_OF_FILES = splice(
    """
SELECT a.id AS asset_id,
       {{ART_MARKS}} AS art_marks
  FROM assets a
 WHERE a.id IN (?*)
""",
    ART_MARKS=ART_MARKS.format(asset="a.id"),
)


async def art_of_files(
    db: Database, asset_ids: Sequence[str], *, stamp: int
) -> dict[str, str | None]:
    if not asset_ids:
        return {}
    query, params = in_clause(_ART_OF_FILES, list(dict.fromkeys(asset_ids)))
    rows = await db.fetch_all(query, params)
    found: dict[str, str | None] = {}
    for row in rows:
        version = art_version(row["art_marks"], stamp)
        if version is not None:
            found[str(row["asset_id"])] = version
    return found


# quirk: SQLite honours CROSS JOIN as an order to walk the left table first
_DECISIONS_FOR_FILES = """
SELECT s.subject_id AS asset_id, d.id AS decision_id, d.decided_at AS decided_at
  FROM workbench_decision_subjects s
  CROSS JOIN workbench_decisions d ON d.id = s.decision_id
 WHERE s.kind = 'asset' AND s.subject_id IN (?*)
   AND d.queue = ? AND d.reversed_at IS NULL
 ORDER BY d.decided_at ASC, d.id ASC
"""

_DECISION_TABLES = (
    "SELECT name FROM sqlite_master WHERE type = 'table' AND name IN "
    "('workbench_decisions', 'workbench_decision_subjects')"
)


def _filed_by(viewer: Viewer, sources: tuple[str, str]) -> dict[str, object]:
    return {**seen_by(viewer), "first": sources[0], "second": sources[1]}


async def count_usernames_filed_from(db: Database, viewer: Viewer, sources: tuple[str, str]) -> int:
    row = await db.fetch_one(_FILING_USERNAMES, _filed_by(viewer, sources))
    return 0 if row is None else int(row["total"])


async def usernames_filed_from(
    db: Database, viewer: Viewer, sources: tuple[str, str], *, limit: int, offset: int
) -> list[tuple[str, str, str | None, str | None, int]]:
    rows = await db.fetch_all(
        _FILING_GROUPS, {**_filed_by(viewer, sources), "limit": limit, "offset": offset}
    )
    return [
        (
            str(row["username_id"]),
            str(row["name"]),
            None if row["site"] is None else str(row["site"]),
            None if row["person_id"] is None else str(row["person_id"]),
            int(row["files"]),
        )
        for row in rows
    ]


async def position_filed_from(
    db: Database, viewer: Viewer, sources: tuple[str, str], username_id: str
) -> int | None:
    row = await db.fetch_one(
        _FILING_POSITION, {**_filed_by(viewer, sources), "username": username_id}
    )
    return None if row is None else int(row["at"])


async def files_filed_under(
    db: Database, *, username_id: str, sources: tuple[str, str], limit: int, stamp: int
) -> list[tuple[str, str, str | None]]:
    # nosemgrep: sift-no-string-built-sql
    rows = await db.fetch_all(_FILES_FILED_UNDER, (username_id, *sources, limit))
    return [
        (str(row["asset_id"]), str(row["filename"]), art_version(row["art_marks"], stamp))
        for row in rows
    ]


async def decisions_for_files(
    db: Database, asset_ids: Sequence[str], *, queue: str
) -> dict[str, str]:
    if not asset_ids:
        return {}
    present = {str(row["name"]) for row in await db.fetch_all(_DECISION_TABLES)}
    if {"workbench_decisions", "workbench_decision_subjects"} - present:
        return {}
    query, params = in_clause(_DECISIONS_FOR_FILES, list(asset_ids))
    rows = await db.fetch_all(query, [*params, queue])
    found: dict[str, str] = {}
    for row in rows:
        found[str(row["asset_id"])] = str(row["decision_id"])
    return found
