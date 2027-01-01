# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

from sift.kernel.access.visibility_verdict import (
    PLACE_REACHED_JOIN,
    PLACE_RESTRICTED,
    PLACE_SHARED,
    PLACE_VAULTED,
)
from sift.kernel.db import Database
from sift.kernel.sql_splice import splice

_STORED_TWICE_AFTER = """
SELECT asset_id FROM stored_twice
 WHERE asset_id > :after
 ORDER BY asset_id
 LIMIT :limit
"""

_STORED_TWICE_NEW_AFTER = """
SELECT s.asset_id AS asset_id FROM stored_twice s
 WHERE s.asset_id > :after
   AND EXISTS (SELECT 1 FROM asset_locations l
                WHERE l.asset_id = s.asset_id AND l.status = 'present'
                  AND l.first_seen_at >= :since)
 ORDER BY s.asset_id
 LIMIT :limit
"""

_PLACE_FOR_EVERY_USER = splice(
    """
WITH copies AS MATERIALIZED (
  SELECT id, root_id, folder_id FROM asset_locations
   WHERE id IN (SELECT value FROM json_each(:ids))
),
places AS MATERIALIZED (
  SELECT l.root_id, l.folder_id,
         group_concat(p.user_id || ':'
           || CASE WHEN r.id IS NULL THEN 1 ELSE {{PLACE_RESTRICTED}} END
           || CASE WHEN r.id IS NULL THEN 0 ELSE {{PLACE_SHARED}} END
           || CASE WHEN r.id IS NULL THEN 1 ELSE {{PLACE_VAULTED}} END,
           ',' ORDER BY p.user_id) AS said
    FROM (SELECT DISTINCT root_id, folder_id FROM copies) l
   CROSS JOIN (SELECT id AS user_id FROM users) p
    LEFT JOIN library_roots r ON r.id = l.root_id{{PLACE_REACHED_JOIN}}
   GROUP BY l.root_id, l.folder_id
)
SELECT c.id AS location_id, s.said AS said
  FROM copies c JOIN places s ON s.root_id = c.root_id AND s.folder_id IS c.folder_id
""",
    PLACE_RESTRICTED=PLACE_RESTRICTED,
    PLACE_SHARED=PLACE_SHARED,
    PLACE_VAULTED=PLACE_VAULTED,
    PLACE_REACHED_JOIN=PLACE_REACHED_JOIN,
)

_ROOTS = "SELECT id, abs_path FROM library_roots"

_ANCHORING_A_SET = """
SELECT l.id AS location_id
  FROM asset_locations l
 WHERE l.id IN (SELECT value FROM json_each(:ids))
   AND l.folder_id IS NOT NULL
   AND EXISTS (SELECT 1 FROM photo_sets ps
                 JOIN photo_set_items pi ON pi.photo_set_id = ps.id AND pi.asset_id = l.asset_id
                WHERE ps.folder_id = l.folder_id)
"""


class ExtraCopyReads:
    def __init__(self, database: Database) -> None:
        self._db = database

    async def page(self, *, after: str, limit: int, since: int | None) -> list[str]:
        if since is None:
            rows = await self._db.fetch_all(_STORED_TWICE_AFTER, {"after": after, "limit": limit})
        else:
            rows = await self._db.fetch_all(
                _STORED_TWICE_NEW_AFTER, {"after": after, "limit": limit, "since": since}
            )
        return [str(row["asset_id"]) for row in rows]

    async def roots(self) -> dict[str, Path]:
        rows = await self._db.fetch_all(_ROOTS)
        return {str(row["id"]): Path(str(row["abs_path"])) for row in rows}

    async def sharing(self, location_ids: Sequence[str]) -> dict[str, str]:
        if not location_ids:
            return {}
        rows = await self._db.fetch_all(_PLACE_FOR_EVERY_USER, {"ids": json.dumps(location_ids)})
        return {str(row["location_id"]): str(row["said"]) for row in rows}

    async def anchoring(self, location_ids: Sequence[str]) -> set[str]:
        if not location_ids:
            return set()
        rows = await self._db.fetch_all(_ANCHORING_A_SET, {"ids": json.dumps(location_ids)})
        return {str(row["location_id"]) for row in rows}
