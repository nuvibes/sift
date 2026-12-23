# SPDX-License-Identifier: AGPL-3.0-or-later
"""The ZIP files somebody took the Photo Set away from, which a scan would create one from again.

Every scan offers each ZIP file it meets, unchanged ones too, so a set that went by Undo or Delete
is remembered here as not wanted. A ZIP file is named by its folder's row and its file name, so it
stays out when its folder moves; creating a set from it by hand lets it in again."""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath

from sift.kernel.content import ContentStore
from sift.kernel.db import Connection, Database

_KEEP = (
    "INSERT INTO photo_set_kept_out (zip_name, folder_id, kept_at) VALUES (?, ?, ?)"
    " ON CONFLICT(zip_name, folder_id) DO NOTHING"
)
_LET_IN = "DELETE FROM photo_set_kept_out WHERE zip_name = ? AND folder_id = ?"
_FOLDERS_KEEPING = "SELECT folder_id FROM photo_set_kept_out WHERE zip_name = ?"
_KEPT_OUT_OF = (
    "SELECT 1 FROM photo_set_kept_out"
    " WHERE zip_name = ? AND folder_id IN (SELECT value FROM json_each(?)) LIMIT 1"
)
_ZIP_OF_SET = (
    "SELECT archive_root_id, archive_rel_path FROM photo_sets"
    " WHERE id = ? AND archive_rel_path IS NOT NULL"
)


@dataclass(frozen=True, slots=True)
class ZipFile:
    folder_id: str
    name: str


async def zip_of_set(
    database: Database, content: ContentStore, photo_set_id: str
) -> ZipFile | None:
    """The ZIP file a set is over, or None for a set of anything else."""
    row = await database.fetch_one(_ZIP_OF_SET, (photo_set_id,))
    if row is None:
        return None
    rel_path = str(row["archive_rel_path"])
    for one in await content.archive_members(str(row["archive_root_id"]), rel_path):
        if one.folder_id is not None:
            return ZipFile(one.folder_id, PurePosixPath(rel_path).name)
    return None


async def is_kept_out(
    database: Database, content: ContentStore, root_id: str, rel_path: str
) -> bool:
    """Whether somebody took away the set of the ZIP file at this path."""
    rows = await database.fetch_all(_FOLDERS_KEEPING, (PurePosixPath(rel_path).name,))
    if not rows:
        return False
    folders = {str(row["folder_id"]) for row in rows}
    members = await content.archive_members(root_id, rel_path)
    return any(one.folder_id in folders for one in members)


async def kept_out_on(connection: Connection, rel_path: str, folder_ids: Sequence[str]) -> bool:
    """`is_kept_out` inside the write that would create the set, for a ZIP file in these folders."""
    asked = (PurePosixPath(rel_path).name, json.dumps(list(folder_ids)))
    return bool(list(await connection.execute_fetchall(_KEPT_OUT_OF, asked)))


async def keep_out_on(connection: Connection, zip_file: ZipFile) -> None:
    await connection.execute(_KEEP, (zip_file.name, zip_file.folder_id, int(time.time())))


async def let_in_on(connection: Connection, zip_file: ZipFile) -> None:
    await connection.execute(_LET_IN, (zip_file.name, zip_file.folder_id))
