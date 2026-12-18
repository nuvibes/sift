# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where the names a folder pass gave sit, unscoped, for the console step that takes back the wrong
ones; it runs for nobody and none of it reaches a screen."""

from __future__ import annotations

from collections.abc import Sequence

from sift.kernel.db import Database, Row, in_clause

Archive = tuple[str, str]

_GIVEN_BY = """
SELECT ap.asset_id AS asset_id, ap.person_id AS person_id, l.folder_id AS folder_id,
       l.root_id AS root_id, l.rel_path AS rel_path, l.archive_rel_path AS archive_rel_path
  FROM asset_people ap
  JOIN asset_locations l ON l.asset_id = ap.asset_id
 WHERE ap.source = ?
"""
_ARCHIVES_OF = (
    "SELECT asset_id, root_id, archive_rel_path FROM asset_locations"
    " WHERE archive_rel_path IS NOT NULL AND asset_id IN (?*)"
)
_ARCHIVES_WITH_A_FACE = """
SELECT DISTINCT l.root_id AS root_id, l.archive_rel_path AS archive_rel_path
  FROM face_tracks t
  JOIN asset_locations l ON l.asset_id = t.asset_id
 WHERE t.person_id = ? AND l.archive_rel_path IS NOT NULL
"""
_ROOT_FOLDERS = "SELECT root_id, name FROM folders WHERE parent_id IS NULL"


async def given_by(database: Database, source: str) -> list[Row]:
    """Every copy of every file a name with this source is on, with where the copy sits."""
    return await database.sweep_all(_GIVEN_BY, (source,), what="folder-given names")


async def archives_of(database: Database, asset_ids: Sequence[str]) -> dict[str, set[Archive]]:
    """The archives each of these files sits in, as `(root_id, archive_rel_path)`."""
    query, bound = in_clause(_ARCHIVES_OF, list(asset_ids))
    found: dict[str, set[Archive]] = {}
    for row in await database.fetch_all(query, bound):
        where = (str(row["root_id"]), str(row["archive_rel_path"]))
        found.setdefault(str(row["asset_id"]), set()).add(where)
    return found


async def archives_with_a_face(database: Database, person_id: str) -> set[Archive]:
    """Every archive holding a file with a face put to this person."""
    rows = await database.fetch_all(_ARCHIVES_WITH_A_FACE, (person_id,))
    return {(str(row["root_id"]), str(row["archive_rel_path"])) for row in rows}


async def root_folder_names(database: Database) -> dict[str, str]:
    """Each library's own folder name, which heads every path read in it."""
    rows = await database.sweep_all(_ROOT_FOLDERS, what="library folder names")
    return {str(row["root_id"]): str(row["name"]) for row in rows}
