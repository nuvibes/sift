# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence

from sift.kernel.db import Database, in_clause

_ASSET_NAMES = """
SELECT a.id,
       COALESCE(
         (SELECT l.filename FROM asset_locations l
           WHERE l.asset_id = a.id AND l.status = 'present'
           ORDER BY l.first_seen_at LIMIT 1),
         a.original_filename
       )
  FROM assets a
 WHERE a.id IN (?*)
"""

_ROOT_NAMES = "SELECT id, name FROM library_roots WHERE id IN (?*)"


async def names_for_assets(database: Database, asset_ids: Sequence[str]) -> dict[str, str]:
    if not asset_ids:
        return {}
    query, params = in_clause(_ASSET_NAMES, list(asset_ids))
    return {str(row[0]): str(row[1]) for row in await database.fetch_all(query, params) if row[1]}


async def names_for_roots(database: Database, root_ids: Sequence[str]) -> dict[str, str]:
    if not root_ids:
        return {}
    query, params = in_clause(_ROOT_NAMES, list(root_ids))
    return {str(row[0]): str(row[1]) for row in await database.fetch_all(query, params) if row[1]}
