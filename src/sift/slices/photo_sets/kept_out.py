# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import os
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath

from sift.kernel.content import ContentStore, Location
from sift.kernel.content.library import folders_still_here
from sift.kernel.db import Connection, Database

_KEEP = (
    "INSERT INTO photo_set_kept_out (zip_name, folder_id, kept_at, place) VALUES (?, ?, ?, ?)"
    " ON CONFLICT(zip_name, folder_id) DO UPDATE SET"
    " place = COALESCE(excluded.place, place)"
)
_FOUND_AT = (
    "UPDATE OR REPLACE photo_set_kept_out SET folder_id = ?, place = ?"
    " WHERE zip_name = ? AND folder_id = ?"
)
_LET_IN = "DELETE FROM photo_set_kept_out WHERE zip_name = ? AND folder_id = ?"
_FOLDERS_KEEPING = "SELECT folder_id, place FROM photo_set_kept_out WHERE zip_name = ?"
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
    place: str | None = None


async def zip_of_set(
    database: Database, content: ContentStore, photo_set_id: str
) -> ZipFile | None:
    row = await database.fetch_one(_ZIP_OF_SET, (photo_set_id,))
    if row is None:
        return None
    rel_path = str(row["archive_rel_path"])
    for one in await content.archive_members(str(row["archive_root_id"]), rel_path):
        if one.folder_id is not None:
            place = await _place_of(content, one)
            return ZipFile(one.folder_id, PurePosixPath(rel_path).name, place)
    return None


async def _place_of(content: ContentStore, member: Location) -> str:
    return os.path.normcase((await content.container_path_of(member)).parent)


async def is_kept_out(
    database: Database, content: ContentStore, root_id: str, rel_path: str
) -> bool:
    name = PurePosixPath(rel_path).name
    rows = await database.fetch_all(_FOLDERS_KEEPING, (name,))
    if not rows:
        return False
    placed = {str(row["folder_id"]): row["place"] for row in rows}
    members = [
        one for one in await content.archive_members(root_id, rel_path) if one.folder_id is not None
    ]
    if not members:
        return False
    place = await _place_of(content, members[0])
    kept = next((str(one.folder_id) for one in members if one.folder_id in placed), None)
    if kept is None:
        away = [one for one, at in placed.items() if at == place]
        gone = set(away) - await folders_still_here(database, away)
        kept = min(gone, default=None)
        if kept is None:
            return False
        await database.execute(_FOUND_AT, (str(members[0].folder_id), place, name, kept))
    elif placed[kept] != place:
        await database.execute(_FOUND_AT, (kept, place, name, kept))
    return True


async def kept_out_on(connection: Connection, rel_path: str, folder_ids: Sequence[str]) -> bool:
    asked = (PurePosixPath(rel_path).name, json.dumps(list(folder_ids)))
    return bool(list(await connection.execute_fetchall(_KEPT_OUT_OF, asked)))


async def keep_out_on(connection: Connection, zip_file: ZipFile) -> None:
    values = (zip_file.name, zip_file.folder_id, int(time.time()), zip_file.place)
    await connection.execute(_KEEP, values)


async def let_in_on(connection: Connection, zip_file: ZipFile) -> None:
    await connection.execute(_LET_IN, (zip_file.name, zip_file.folder_id))
