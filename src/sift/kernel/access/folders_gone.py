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

from sift.kernel.access import groups
from sift.kernel.db import Connection, Database, register_schema_invariant
from sift.kernel.ids import new_id
from sift.kernel.log import get_logger
from sift.kernel.migrations import table_exists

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


# The same of a library folder going: its own hide and its own restrict.
_HIDE_OF_ROOT = """
INSERT INTO asset_user_state (asset_id, user_id, hidden, hidden_at, updated_at)
SELECT DISTINCT l.asset_id, h.user_id, 1, :now, :now
  FROM asset_locations l
  CROSS JOIN root_user_state h ON h.root_id = l.root_id AND h.hidden = 1
 WHERE l.root_id = :root
ON CONFLICT(asset_id, user_id) DO UPDATE SET
  hidden = 1, hidden_at = excluded.hidden_at, updated_at = excluded.updated_at
 WHERE asset_user_state.hidden = 0
"""
_KEPT_FROM_ROOT = """
SELECT DISTINCT l.asset_id AS asset_id, g.subject_user_id AS user_id
  FROM asset_locations l
  CROSS JOIN acl_grants g ON g.object_type = 'root' AND g.object_id = l.root_id
                         AND g.effect = 'restrict'
 WHERE l.root_id = :root
"""

# A grant naming a folder or a library folder with no row: left by a removal that stopped after
# its row went. Nothing reads one, and none is kept.
_OF_NO_PLACE = """
 WHERE (object_type = 'folder' AND NOT EXISTS (SELECT 1 FROM folders f WHERE f.id = object_id))
    OR (object_type = 'root' AND NOT EXISTS (SELECT 1 FROM library_roots r WHERE r.id = object_id))
"""
_FORGET_OF_NO_PLACE = (
    "DELETE FROM acl_group_grants" + _OF_NO_PLACE,  # noqa: S608 (module constants)
    "DELETE FROM acl_grants" + _OF_NO_PLACE,  # noqa: S608 (module constants)
)


async def keep_held(
    database: Database, folder_ids: Sequence[str], *, root_id: str | None = None
) -> None:
    """Called before the rows of these folders go, and before their grants are forgotten; with
    `root_id`, before that library folder goes with them."""
    now = int(time.time())
    folders = json.dumps(list(folder_ids))
    async with database.write() as connection:
        # nosemgrep: sift-no-string-built-sql (module constants)
        made = await connection.execute(_HIDE, {"folders": folders, "now": now})
        hidden = made.rowcount
        # nosemgrep: sift-no-string-built-sql (module constants)
        kept = list(await connection.execute_fetchall(_KEPT_FROM, {"folders": folders}))
        if root_id is not None:
            made = await connection.execute(_HIDE_OF_ROOT, {"root": root_id, "now": now})
            hidden += made.rowcount
            kept += list(await connection.execute_fetchall(_KEPT_FROM_ROOT, {"root": root_id}))
        await connection.executemany(
            _KEEP_FROM,
            [(new_id(), str(row["asset_id"]), str(row["user_id"]), now) for row in kept],
        )
    if hidden or kept:
        log.info("access.folders_gone_kept", folders=len(folder_ids), hidden=hidden, kept=len(kept))


async def forget_grants_of_no_place(connection: Connection) -> None:
    """On every start: the grants a removal left naming a place that is gone."""
    for table in ("acl_grants", "acl_group_grants", "folders", "library_roots"):
        if not await table_exists(connection, table):
            return
    for statement in _FORGET_OF_NO_PLACE:
        # nosemgrep: sift-no-string-built-sql (module constants)
        await connection.execute(statement)


register_schema_invariant("folders_gone", forget_grants_of_no_place, after=[groups.COMPONENT])
