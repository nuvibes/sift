# SPDX-License-Identifier: AGPL-3.0-or-later
"""A folder's row goes while its files stay on record: what kept them out of sight follows them.

A copy with no folder row is judged by its library folder alone, so a hide or a restrict that
reached a file through a folder would end with the folder's row. Before the row goes, each file
under it is hidden for every User whose Hidden held it through a folder, and kept from every guest
a folder kept it from, by rows of its own. A share through the folder is not carried: it ends."""

from __future__ import annotations

import json
import time
from collections.abc import Sequence

from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.log import get_logger

log = get_logger(__name__)

# Each file with a copy in one of the folders going, and every folder above that copy.
_ABOVE = """
  FROM json_each(:folders) going
  CROSS JOIN asset_locations l ON l.folder_id = going.value
  CROSS JOIN folder_ancestry an ON an.folder_id = l.folder_id"""

_HIDE = f"""
INSERT INTO asset_user_state (asset_id, user_id, hidden, hidden_at, updated_at)
SELECT DISTINCT l.asset_id, h.user_id, 1, :now, :now{_ABOVE}
  CROSS JOIN folder_user_state h ON h.folder_id = an.ancestor_id AND h.hidden = 1
 WHERE true
ON CONFLICT(asset_id, user_id) DO UPDATE SET
  hidden = 1, hidden_at = excluded.hidden_at, updated_at = excluded.updated_at
 WHERE asset_user_state.hidden = 0
"""

_KEPT_FROM = f"""
SELECT DISTINCT l.asset_id AS asset_id, g.subject_user_id AS user_id{_ABOVE}
  CROSS JOIN acl_grants g ON g.object_type = 'folder' AND g.object_id = an.ancestor_id
                         AND g.effect = 'restrict'
"""

_KEEP_FROM = """
INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)
VALUES (?, 'item', ?, ?, 'restrict', ?)
ON CONFLICT(object_type, object_id, subject_user_id, effect) DO NOTHING
"""


async def keep_held(database: Database, folder_ids: Sequence[str]) -> None:
    """Called before the rows of these folders go, and before their grants are forgotten."""
    asked = {"folders": json.dumps(list(folder_ids)), "now": int(time.time())}
    async with database.write() as connection:
        # nosemgrep: sift-no-string-built-sql (module constants)
        hidden = await connection.execute(_HIDE, asked)
        # nosemgrep: sift-no-string-built-sql (module constants)
        kept = list(await connection.execute_fetchall(_KEPT_FROM, {"folders": asked["folders"]}))
        await connection.executemany(
            _KEEP_FROM,
            [(new_id(), str(row["asset_id"]), str(row["user_id"]), asked["now"]) for row in kept],
        )
    if hidden.rowcount or kept:
        log.info(
            "access.folders_gone_kept",
            folders=len(folder_ids),
            hidden=hidden.rowcount,
            kept=len(kept),
        )
