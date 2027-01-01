# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from sift.kernel.db import Connection, Database, in_clause

SEPARATOR = "\n"

_FOLDER_TREE = """
WITH RECURSIVE
chain(id, root_id, rel_path, name, names) AS (
  SELECT f.id, f.root_id, f.rel_path, f.name, f.name
    FROM folders f
   WHERE f.parent_id IS NULL
  UNION ALL
  SELECT f.id, f.root_id, f.rel_path, f.name, c.names || char(10) || f.name
    FROM chain c
    JOIN folders f ON f.parent_id = c.id AND f.root_id = c.root_id
),
held(folder_id, files, newest) AS (
  SELECT l.folder_id, COUNT(DISTINCT l.asset_id), MAX(a.added_at)
    FROM asset_locations l
    JOIN assets a ON a.id = l.asset_id
   WHERE l.folder_id IS NOT NULL
   GROUP BY l.folder_id
)
SELECT c.id, c.root_id, c.rel_path, c.names,
       h.files AS files, COALESCE(h.newest, 0) AS newest
  FROM chain c
  JOIN held h ON h.folder_id = c.id
"""

_ASSETS_UNDER = """
SELECT DISTINCT l.asset_id AS id
  FROM folder_ancestry an
  JOIN asset_locations l ON l.folder_id = an.folder_id
 WHERE an.ancestor_id = :folder_id
"""

_ASSETS_PRESENT_UNDER = """
SELECT DISTINCT l.asset_id AS id
  FROM folder_ancestry an
  JOIN asset_locations l ON l.folder_id = an.folder_id
 WHERE an.ancestor_id = :folder_id AND l.status = 'present'
"""

_ASSETS_UNDER_MANY = """
SELECT DISTINCT an.ancestor_id AS folder, l.asset_id AS id
  FROM folder_ancestry an
  JOIN asset_locations l ON l.folder_id = an.folder_id
 WHERE an.ancestor_id IN (?*)
"""

_FOLDERS_PER_ASK = 500

_FOLDERS_HOLDING = """
SELECT l.asset_id AS id, l.folder_id AS folder
  FROM json_each(?) AS wanted
  CROSS JOIN asset_locations AS l ON l.asset_id = wanted.value
 WHERE l.folder_id IS NOT NULL
"""

_FILENAMES_IN = """
SELECT a.original_filename AS name
  FROM asset_locations l
  JOIN assets a ON a.id = l.asset_id
 WHERE l.folder_id = ?
   AND a.original_filename IS NOT NULL
"""

_FILENAMES_IN_MANY = """
SELECT l.folder_id AS folder_id, a.original_filename AS name
  FROM asset_locations l
  JOIN assets a ON a.id = l.asset_id
 WHERE l.folder_id IN (?*)
   AND a.original_filename IS NOT NULL
"""

_FILES_IN = """
SELECT a.id AS id, a.original_filename AS name
  FROM asset_locations l
  JOIN assets a ON a.id = l.asset_id
 WHERE l.folder_id = ?
   AND a.original_filename IS NOT NULL
"""

_FIRST_SEEN_IN = "SELECT asset_id FROM asset_locations WHERE folder_id = ? AND first_seen_at >= ?"

_FOLDER_PLACE = "SELECT root_id, rel_path FROM folders WHERE id = ?"

_FOLDER_SAID = "SELECT rel_path, name FROM folders WHERE id = ?"

_NAMES_ABOVE = """
SELECT f.name AS name
  FROM folder_ancestry an
  JOIN folders f ON f.id = an.ancestor_id
 WHERE an.folder_id = ?
"""

_FOLDERS_INSIDE = (
    "SELECT id, rel_path FROM folders WHERE root_id = ? AND rel_path > ? AND rel_path < ?"
)

_FOLD_INPUT = """
CREATE TEMP TABLE IF NOT EXISTS fold_input (
  asset_id TEXT PRIMARY KEY,
  value    INTEGER NOT NULL,
  stamp    INTEGER NOT NULL,
  counted  INTEGER NOT NULL
)
"""

_EMPTY_FOLD_INPUT = "DELETE FROM fold_input"

_ADD_TO_FOLD = (
    "INSERT OR REPLACE INTO fold_input (asset_id, value, stamp, counted) VALUES (?,?,?,?)"
)

_FOLD_BY_FOLDER = """
SELECT l.folder_id                     AS folder_id,
       COALESCE(SUM(f.value), 0)       AS summed,
       COALESCE(MAX(f.stamp), 0)       AS newest,
       COALESCE(SUM(f.counted), 0)     AS counted
  FROM asset_locations l
  LEFT JOIN fold_input f ON f.asset_id = l.asset_id
 WHERE l.folder_id IS NOT NULL
 GROUP BY l.folder_id
"""

_EVERY_FOLDER = "SELECT id, root_id, rel_path FROM folders"


_CHUNK = 500


def _batched(ids: Sequence[str]) -> list[list[str]]:
    return [list(ids[start : start + _CHUNK]) for start in range(0, len(ids), _CHUNK)]


@dataclass(frozen=True, slots=True)
class FolderTotals:
    summed: int
    newest: int
    counted: int


@dataclass(frozen=True, slots=True)
class FolderNode:
    id: str
    root_id: str
    rel_path: str
    name: str
    chain: tuple[str, ...]
    files: int
    newest: int


class TreeReads:
    def __init__(self, database: Database) -> None:
        self._db = database

    async def folders_with_files(self) -> list[FolderNode]:
        rows = await self._db.sweep_all(_FOLDER_TREE, what="folder tree")
        found = []
        for row in rows:
            chain = tuple(str(row["names"]).split(SEPARATOR))
            found.append(
                FolderNode(
                    id=str(row["id"]),
                    root_id=str(row["root_id"]),
                    rel_path=str(row["rel_path"]),
                    name=chain[-1],
                    chain=chain,
                    files=int(row["files"]),
                    newest=int(row["newest"]),
                )
            )
        return found

    async def assets_under(self, folder_id: str) -> list[str]:
        rows = await self._db.fetch_all(_ASSETS_UNDER, {"folder_id": folder_id})
        return [str(row["id"]) for row in rows]

    async def assets_present_under(self, folder_id: str) -> list[str]:
        rows = await self._db.fetch_all(_ASSETS_PRESENT_UNDER, {"folder_id": folder_id})
        return [str(row["id"]) for row in rows]

    async def assets_under_many(self, folder_ids: Sequence[str]) -> dict[str, list[str]]:
        wanted = list(dict.fromkeys(folder_ids))
        under: dict[str, list[str]] = {one: [] for one in wanted}
        for start in range(0, len(wanted), _FOLDERS_PER_ASK):
            sql, params = in_clause(_ASSETS_UNDER_MANY, wanted[start : start + _FOLDERS_PER_ASK])
            for row in await self._db.fetch_all(sql, params):
                under[str(row["folder"])].append(str(row["id"]))
        return under

    async def folders_holding(self, asset_ids: Sequence[str]) -> dict[str, set[str]]:
        found: dict[str, set[str]] = {}
        wanted = list(dict.fromkeys(asset_ids))
        if not wanted:
            return found
        for row in await self._db.fetch_all(_FOLDERS_HOLDING, (json.dumps(wanted),)):
            found.setdefault(str(row["id"]), set()).add(str(row["folder"]))
        return found

    async def filenames_in(self, folder_id: str) -> list[str]:
        rows = await self._db.fetch_all(_FILENAMES_IN, (folder_id,))
        return [str(row["name"]) for row in rows]

    async def filenames_by_folder(self, folder_ids: Sequence[str]) -> dict[str, list[str]]:
        found: dict[str, list[str]] = {}
        for batch in _batched(folder_ids):
            query, bound = in_clause(_FILENAMES_IN_MANY, batch)
            for row in await self._db.fetch_all(query, bound):
                found.setdefault(str(row["folder_id"]), []).append(str(row["name"]))
        return found

    async def files_in(self, folder_id: str) -> list[tuple[str, str]]:
        rows = await self._db.fetch_all(_FILES_IN, (folder_id,))
        return [(str(row["id"]), str(row["name"])) for row in rows]

    async def files_in_on(self, connection: Connection, folder_id: str) -> list[tuple[str, str]]:
        rows = await (await connection.execute(_FILES_IN, (folder_id,))).fetchall()
        return [(str(row["id"]), str(row["name"])) for row in rows]

    async def files_first_seen_in(self, folder_id: str, *, since: int) -> set[str]:
        rows = await self._db.fetch_all(_FIRST_SEEN_IN, (folder_id, since))
        return {str(row["asset_id"]) for row in rows}

    async def place_of(self, folder_id: str) -> tuple[str, str] | None:
        row = await self._db.fetch_one(_FOLDER_PLACE, (folder_id,))
        return None if row is None else (str(row["root_id"]), str(row["rel_path"]))

    async def said_on(self, connection: Connection, folder_id: str) -> str | None:
        row = await (await connection.execute(_FOLDER_SAID, (folder_id,))).fetchone()
        return None if row is None else str(row["rel_path"]) or str(row["name"])

    async def names_on_the_path(self, folder_id: str) -> list[str]:
        rows = await self._db.fetch_all(_NAMES_ABOVE, (folder_id,))
        return [str(row["name"]) for row in rows]

    async def folders_inside(self, root_id: str, rel_path: str) -> list[tuple[str, str]]:
        if not rel_path:
            return []
        rows = await self._db.fetch_all(_FOLDERS_INSIDE, (root_id, f"{rel_path}/", f"{rel_path}0"))
        return [(str(row["id"]), str(row["rel_path"])) for row in rows]

    async def folder_ids(self) -> dict[tuple[str, str], str]:
        rows = await self._db.sweep_all(_EVERY_FOLDER, what="every folder")
        return {(str(row["root_id"]), str(row["rel_path"])): str(row["id"]) for row in rows}

    async def totals_by_folder(
        self, values: Mapping[str, tuple[int, int]], counted: Collection[str]
    ) -> dict[str, FolderTotals]:
        marked = set(counted)
        rows: list[tuple[str, int, int, int]] = [
            (asset_id, value, stamp, 1 if asset_id in marked else 0)
            for asset_id, (value, stamp) in values.items()
        ]
        rows.extend((asset_id, 0, 0, 1) for asset_id in marked if asset_id not in values)

        async with self._db.sweep("totals per folder") as connection:
            await connection.execute(_FOLD_INPUT)
            await connection.execute(_EMPTY_FOLD_INPUT)
            if rows:
                await connection.executemany(_ADD_TO_FOLD, rows)
            found = await connection.execute_fetchall(_FOLD_BY_FOLDER)

        return {
            str(row["folder_id"]): FolderTotals(
                summed=int(row["summed"]),
                newest=int(row["newest"]),
                counted=int(row["counted"]),
            )
            for row in found
        }
