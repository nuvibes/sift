# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whether forgetting a place a file was at would show the file to somebody it is kept from.

A file is restricted and Hidden by every place it is recorded at. Unscoped: a scan's question. Kept
out of the package's own imports, since it reads the access layer's fragments."""

from __future__ import annotations

import json
from collections.abc import Sequence

from sift.kernel.access.visibility_verdict import (
    PLACE_REACHED_JOIN,
    PLACE_RESTRICTED,
    PLACE_VAULTED,
)
from sift.kernel.db import Connection
from sift.kernel.sql_splice import splice

#: Of these places, the ones that restrict or hide the file for a user whom the folder `:folder`
#: of `:root` does not, by the verdict's own fragments.
_KEPT_FROM_SOMEBODY = splice(
    """
WITH places(id, root_id, folder_id) AS (
  SELECT id, root_id, folder_id FROM asset_locations WHERE id IN (SELECT value FROM json_each(:ids))
  UNION ALL SELECT '', :root, :folder),
said AS (
  SELECT l.id AS id, p.user_id AS user_id,
         CASE WHEN r.id IS NULL THEN 1 ELSE {{PLACE_RESTRICTED}} END AS restricted,
         CASE WHEN r.id IS NULL THEN 1 ELSE {{PLACE_VAULTED}} END AS vaulted
    FROM places l
   CROSS JOIN (SELECT id AS user_id FROM users) p
    LEFT JOIN library_roots r ON r.id = l.root_id{{PLACE_REACHED_JOIN}})
SELECT DISTINCT was.id AS id
  FROM said was JOIN said now ON now.id = '' AND now.user_id = was.user_id
 WHERE was.id <> '' AND (was.restricted > now.restricted OR was.vaulted > now.vaulted)
""",
    PLACE_RESTRICTED=PLACE_RESTRICTED,
    PLACE_VAULTED=PLACE_VAULTED,
    PLACE_REACHED_JOIN=PLACE_REACHED_JOIN,
)


async def kept_from_somebody(
    connection: Connection, location_ids: Sequence[str], *, root_id: str, folder_id: str | None
) -> set[str]:
    """Which of these places keep their file from a user this folder does not keep it from, asked in
    the write that forgets them."""
    rows = await connection.execute_fetchall(
        _KEPT_FROM_SOMEBODY,
        {"ids": json.dumps(list(location_ids)), "root": root_id, "folder": folder_id},
    )
    return {str(row["id"]) for row in rows}
