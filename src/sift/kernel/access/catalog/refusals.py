# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from sift.kernel.db import Connection, Database, PointRead, point_read

_KEPT_LOCAL: Mapping[str, PointRead] = {
    "asset": point_read("catalog.asset_kept_local", "SELECT keep_local FROM assets WHERE id = ?"),
    "person": point_read("catalog.person_kept_local", "SELECT keep_local FROM people WHERE id = ?"),
    "site": point_read("catalog.site_kept_local", "SELECT keep_local FROM sites WHERE id = ?"),
    "tag": point_read("catalog.tag_kept_local", "SELECT keep_local FROM tags WHERE id = ?"),
    "folder": point_read(
        "catalog.folder_kept_local", "SELECT keep_local FROM folders WHERE id = ?"
    ),
}

KEPT_LOCAL_KINDS = tuple(_KEPT_LOCAL)

_SET_KEPT_LOCAL: Mapping[str, str] = {
    "asset": "UPDATE assets SET keep_local = ? WHERE id = ?",
    "person": "UPDATE people SET keep_local = ? WHERE id = ?",
    "site": "UPDATE sites SET keep_local = ? WHERE id = ?",
    "tag": "UPDATE tags SET keep_local = ? WHERE id = ?",
    "folder": "UPDATE folders SET keep_local = ? WHERE id = ?",
}


async def kept_local(database: Database, kind: str, local_id: str) -> bool:
    return await refused_here(database, "enrich", kind, local_id)


_KEPT_LOCAL_OVER = point_read(
    "catalog.kept_local_over",
    "SELECT 1 AS refused FROM assets WHERE id = ? AND keep_local = 1"
    " UNION ALL"
    " SELECT 1 FROM asset_people ap JOIN people p ON p.id = ap.person_id"
    " WHERE ap.asset_id = ? AND p.keep_local = 1"
    " UNION ALL"
    " SELECT 1 FROM asset_tags atg JOIN tags t ON t.id = atg.tag_id"
    " WHERE atg.asset_id = ? AND t.keep_local = 1"
    " UNION ALL"
    " SELECT 1 FROM asset_usernames aa JOIN usernames ac ON ac.id = aa.username_id"
    " JOIN ("
    "WITH RECURSIVE reach_up(site_id, ancestor_id) AS ("
    "SELECT id, id FROM sites"
    " UNION SELECT r.site_id, p.parent_id FROM reach_up r"
    " JOIN sites p ON p.id = r.ancestor_id WHERE p.parent_id IS NOT NULL)"
    " SELECT site_id, ancestor_id FROM reach_up"
    ") reach ON reach.site_id = ac.site_id"
    " JOIN sites pl ON pl.id = reach.ancestor_id"
    " WHERE aa.asset_id = ? AND pl.keep_local = 1"
    " UNION ALL"
    " SELECT 1 FROM asset_locations fl"
    " JOIN folder_ancestry fan ON fan.folder_id = fl.folder_id"
    " JOIN folders kf ON kf.id = fan.ancestor_id"
    " WHERE fl.asset_id = ? AND kf.keep_local = 1"
    " LIMIT 1",
)


async def kept_local_over(database: Database, asset_id: str) -> bool:
    if not asset_id:
        return False
    bound = (asset_id, asset_id, asset_id, asset_id, asset_id)
    return await database.fetch_one(_KEPT_LOCAL_OVER, bound) is not None


_KEPT_LOCAL_AMONG = """
SELECT id FROM assets
 WHERE keep_local = 1 AND id IN (SELECT value FROM json_each(?))
"""


async def kept_local_among(database: Database, asset_ids: Sequence[str]) -> set[str]:
    if not asset_ids:
        return set()
    rows = await database.fetch_all(_KEPT_LOCAL_AMONG, (json.dumps(list(asset_ids)),))
    return {str(row["id"]) for row in rows}


async def set_kept_local_on(connection: Connection, kind: str, local_id: str, kept: bool) -> bool:
    return await set_refused_on(connection, "enrich", kind, local_id, kept)


Purpose = Literal["enrich", "swap"]
PURPOSES: tuple[Purpose, ...] = ("enrich", "swap")

_KEPT_FROM_SWAPS: Mapping[str, PointRead] = {
    "asset": point_read(
        "catalog.asset_kept_from_swaps", "SELECT keep_from_swaps FROM assets WHERE id = ?"
    ),
    "person": point_read(
        "catalog.person_kept_from_swaps", "SELECT keep_from_swaps FROM people WHERE id = ?"
    ),
    "site": point_read(
        "catalog.site_kept_from_swaps", "SELECT keep_from_swaps FROM sites WHERE id = ?"
    ),
    "tag": point_read(
        "catalog.tag_kept_from_swaps", "SELECT keep_from_swaps FROM tags WHERE id = ?"
    ),
    "folder": point_read(
        "catalog.folder_kept_from_swaps", "SELECT keep_from_swaps FROM folders WHERE id = ?"
    ),
}

_SET_KEPT_FROM_SWAPS: Mapping[str, str] = {
    "asset": "UPDATE assets SET keep_from_swaps = ? WHERE id = ?",
    "person": "UPDATE people SET keep_from_swaps = ? WHERE id = ?",
    "site": "UPDATE sites SET keep_from_swaps = ? WHERE id = ?",
    "tag": "UPDATE tags SET keep_from_swaps = ? WHERE id = ?",
    "folder": "UPDATE folders SET keep_from_swaps = ? WHERE id = ?",
}

_OWN: Mapping[Purpose, tuple[Mapping[str, PointRead], str, Mapping[str, str]]] = {
    "enrich": (_KEPT_LOCAL, "keep_local", _SET_KEPT_LOCAL),
    "swap": (_KEPT_FROM_SWAPS, "keep_from_swaps", _SET_KEPT_FROM_SWAPS),
}

_ENTITY_KEPT_FROM_SWAPS: Mapping[str, PointRead] = {
    "person": point_read(
        "catalog.person_refused_for_swaps",
        "SELECT 1 AS refused FROM people WHERE id = ? AND (keep_local = 1 OR keep_from_swaps = 1)",
    ),
    "site": point_read(
        "catalog.site_refused_for_swaps",
        "SELECT 1 AS refused FROM sites WHERE id = ? AND (keep_local = 1 OR keep_from_swaps = 1)",
    ),
    "tag": point_read(
        "catalog.tag_refused_for_swaps",
        "SELECT 1 AS refused FROM tags WHERE id = ? AND (keep_local = 1 OR keep_from_swaps = 1)",
    ),
}

_FOLDER_REFUSED_OVER: Mapping[Purpose, PointRead] = {
    "enrich": point_read(
        "catalog.folder_kept_local_over",
        "SELECT 1 AS refused FROM folder_ancestry an JOIN folders f ON f.id = an.ancestor_id"
        " WHERE an.folder_id = ? AND f.keep_local = 1 LIMIT 1",
    ),
    "swap": point_read(
        "catalog.folder_refused_for_swaps",
        "SELECT 1 AS refused FROM folder_ancestry an JOIN folders f ON f.id = an.ancestor_id"
        " WHERE an.folder_id = ? AND (f.keep_local = 1 OR f.keep_from_swaps = 1) LIMIT 1",
    ),
}

_KEPT_FROM_SWAPS_OVER = point_read(
    "catalog.kept_from_swaps_over",
    "SELECT 1 AS refused FROM assets WHERE id = ? AND (keep_local = 1 OR keep_from_swaps = 1)"
    " UNION ALL"
    " SELECT 1 FROM asset_people ap JOIN people p ON p.id = ap.person_id"
    " WHERE ap.asset_id = ? AND (p.keep_local = 1 OR p.keep_from_swaps = 1)"
    " UNION ALL"
    " SELECT 1 FROM asset_tags atg JOIN tags t ON t.id = atg.tag_id"
    " WHERE atg.asset_id = ? AND (t.keep_local = 1 OR t.keep_from_swaps = 1)"
    " UNION ALL"
    " SELECT 1 FROM asset_usernames aa JOIN usernames ac ON ac.id = aa.username_id"
    " JOIN ("
    "WITH RECURSIVE reach_up(site_id, ancestor_id) AS ("
    "SELECT id, id FROM sites"
    " UNION SELECT r.site_id, p.parent_id FROM reach_up r"
    " JOIN sites p ON p.id = r.ancestor_id WHERE p.parent_id IS NOT NULL)"
    " SELECT site_id, ancestor_id FROM reach_up"
    ") reach ON reach.site_id = ac.site_id"
    " JOIN sites pl ON pl.id = reach.ancestor_id"
    " WHERE aa.asset_id = ? AND (pl.keep_local = 1 OR pl.keep_from_swaps = 1)"
    " UNION ALL"
    " SELECT 1 FROM asset_locations fl"
    " JOIN folder_ancestry fan ON fan.folder_id = fl.folder_id"
    " JOIN folders kf ON kf.id = fan.ancestor_id"
    " WHERE fl.asset_id = ? AND (kf.keep_local = 1 OR kf.keep_from_swaps = 1)"
    " LIMIT 1",
)


async def refused_here(database: Database, purpose: Purpose, kind: str, local_id: str) -> bool:
    statements, column, _ = _OWN[purpose]
    statement = statements.get(kind)
    if statement is None or not local_id:
        return False
    row = await database.fetch_one(statement, (local_id,))
    return row is not None and bool(row[column])


_PEOPLE_KEPT_LOCAL_AMONG = (
    "SELECT id FROM people WHERE keep_local = 1 AND id IN (SELECT value FROM json_each(?))"
)


async def people_kept_local_among(database: Database, person_ids: Sequence[str]) -> set[str]:
    if not person_ids:
        return set()
    rows = await database.fetch_all(_PEOPLE_KEPT_LOCAL_AMONG, (json.dumps(list(person_ids)),))
    return {str(row["id"]) for row in rows}


async def refused_over(database: Database, purpose: Purpose, kind: str, local_id: str) -> bool:
    if not local_id:
        return False
    if kind == "folder":
        return await database.fetch_one(_FOLDER_REFUSED_OVER[purpose], (local_id,)) is not None
    if purpose == "enrich":
        if kind == "asset":
            return await kept_local_over(database, local_id)
        return await refused_here(database, "enrich", kind, local_id)
    if kind == "asset":
        bound = (local_id, local_id, local_id, local_id, local_id)
        return await database.fetch_one(_KEPT_FROM_SWAPS_OVER, bound) is not None
    statement = _ENTITY_KEPT_FROM_SWAPS.get(kind)
    if statement is None:
        return False
    return await database.fetch_one(statement, (local_id,)) is not None


async def set_refused_on(
    connection: Connection, purpose: Purpose, kind: str, local_id: str, refused: bool
) -> bool:
    statement = _OWN[purpose][2].get(kind)
    if statement is None or not local_id:
        return False
    return bool((await connection.execute(statement, (1 if refused else 0, local_id))).rowcount)


_FILES_KEPT_FROM_SWAPS = (
    "SELECT id FROM assets WHERE keep_local = 1"
    " UNION SELECT id FROM assets WHERE keep_from_swaps = 1"
    " UNION SELECT ap.asset_id FROM asset_people ap JOIN people p ON p.id = ap.person_id"
    " WHERE p.keep_local = 1 OR p.keep_from_swaps = 1"
    " UNION SELECT atg.asset_id FROM asset_tags atg JOIN tags t ON t.id = atg.tag_id"
    " WHERE t.keep_local = 1 OR t.keep_from_swaps = 1"
    " UNION SELECT aa.asset_id FROM asset_usernames aa JOIN usernames ac ON ac.id = aa.username_id"
    " JOIN ("
    "WITH RECURSIVE reach_up(site_id, ancestor_id) AS ("
    "SELECT id, id FROM sites"
    " UNION SELECT r.site_id, p.parent_id FROM reach_up r"
    " JOIN sites p ON p.id = r.ancestor_id WHERE p.parent_id IS NOT NULL)"
    " SELECT site_id, ancestor_id FROM reach_up"
    ") reach ON reach.site_id = ac.site_id"
    " JOIN sites pl ON pl.id = reach.ancestor_id"
    " WHERE pl.keep_local = 1 OR pl.keep_from_swaps = 1"
    " UNION SELECT fl.asset_id FROM folders kf"
    " CROSS JOIN folder_ancestry fan ON fan.ancestor_id = kf.id"
    " CROSS JOIN asset_locations fl ON fl.folder_id = fan.folder_id"
    " WHERE kf.keep_local = 1"
    " UNION SELECT fl.asset_id FROM folders kf"
    " CROSS JOIN folder_ancestry fan ON fan.ancestor_id = kf.id"
    " CROSS JOIN asset_locations fl ON fl.folder_id = fan.folder_id"
    " WHERE kf.keep_from_swaps = 1"
)


async def files_kept_from_swaps(database: Database) -> set[str]:
    rows = await database.sweep_all(_FILES_KEPT_FROM_SWAPS, what="files kept from swaps")
    return {str(row["id"]) for row in rows}


_REFUSED_FOR_SWAPS_AMONG = (
    "SELECT id FROM assets WHERE id IN (SELECT value FROM json_each(:ids))"
    " AND (keep_local = 1 OR keep_from_swaps = 1)"
    " UNION SELECT ap.asset_id FROM asset_people ap JOIN people p ON p.id = ap.person_id"
    " WHERE ap.asset_id IN (SELECT value FROM json_each(:ids))"
    " AND (p.keep_local = 1 OR p.keep_from_swaps = 1)"
    " UNION SELECT atg.asset_id FROM asset_tags atg JOIN tags t ON t.id = atg.tag_id"
    " WHERE atg.asset_id IN (SELECT value FROM json_each(:ids))"
    " AND (t.keep_local = 1 OR t.keep_from_swaps = 1)"
    " UNION SELECT aa.asset_id FROM asset_usernames aa JOIN usernames ac ON ac.id = aa.username_id"
    " JOIN ("
    "WITH RECURSIVE reach_up(site_id, ancestor_id) AS ("
    "SELECT id, id FROM sites"
    " UNION SELECT r.site_id, p.parent_id FROM reach_up r"
    " JOIN sites p ON p.id = r.ancestor_id WHERE p.parent_id IS NOT NULL)"
    " SELECT site_id, ancestor_id FROM reach_up"
    ") reach ON reach.site_id = ac.site_id"
    " JOIN sites pl ON pl.id = reach.ancestor_id"
    " WHERE aa.asset_id IN (SELECT value FROM json_each(:ids))"
    " AND (pl.keep_local = 1 OR pl.keep_from_swaps = 1)"
    " UNION SELECT fl.asset_id FROM asset_locations fl"
    " JOIN folder_ancestry fan ON fan.folder_id = fl.folder_id"
    " JOIN folders kf ON kf.id = fan.ancestor_id"
    " WHERE fl.asset_id IN (SELECT value FROM json_each(:ids))"
    " AND (kf.keep_local = 1 OR kf.keep_from_swaps = 1)"
)


async def refused_for_swaps_among(database: Database, asset_ids: Sequence[str]) -> set[str]:
    if not asset_ids:
        return set()
    rows = await database.fetch_all(
        _REFUSED_FOR_SWAPS_AMONG, {"ids": json.dumps(list(dict.fromkeys(asset_ids)))}
    )
    return {str(row["id"]) for row in rows}


_REFUSERS_OF_FILE = point_read(
    "catalog.refusers_of_file",
    "SELECT 'person' AS kind, p.id AS id, p.keep_local AS keep_local FROM asset_people ap"
    " JOIN people p ON p.id = ap.person_id"
    " WHERE ap.asset_id = ? AND (p.keep_from_swaps = 1 OR p.keep_local = 1)"
    " UNION SELECT 'tag', t.id, t.keep_local FROM asset_tags atg JOIN tags t ON t.id = atg.tag_id"
    " WHERE atg.asset_id = ? AND (t.keep_local = 1 OR t.keep_from_swaps = 1)"
    " UNION SELECT 'site', pl.id, pl.keep_local FROM asset_usernames aa"
    " JOIN usernames ac ON ac.id = aa.username_id"
    " JOIN ("
    "WITH RECURSIVE reach_up(site_id, ancestor_id) AS ("
    "SELECT id, id FROM sites"
    " UNION SELECT r.site_id, p.parent_id FROM reach_up r"
    " JOIN sites p ON p.id = r.ancestor_id WHERE p.parent_id IS NOT NULL)"
    " SELECT site_id, ancestor_id FROM reach_up"
    ") reach ON reach.site_id = ac.site_id"
    " JOIN sites pl ON pl.id = reach.ancestor_id"
    " WHERE aa.asset_id = ? AND (pl.keep_local = 1 OR pl.keep_from_swaps = 1)"
    " UNION SELECT 'folder', kf.id, kf.keep_local FROM asset_locations fl"
    " JOIN folder_ancestry fan ON fan.folder_id = fl.folder_id"
    " JOIN folders kf ON kf.id = fan.ancestor_id"
    " WHERE fl.asset_id = ? AND (kf.keep_local = 1 OR kf.keep_from_swaps = 1)"
    " ORDER BY 1, 2",
)


@dataclass(frozen=True, slots=True)
class Refuser:
    kind: str
    id: str
    kept_local: bool


async def refusers_of_file(database: Database, asset_id: str) -> list[Refuser]:
    if not asset_id:
        return []
    rows = await database.fetch_all(_REFUSERS_OF_FILE, (asset_id, asset_id, asset_id, asset_id))
    return [
        Refuser(kind=str(row["kind"]), id=str(row["id"]), kept_local=bool(row["keep_local"]))
        for row in rows
    ]


_REFUSERS_AMONG = (
    "SELECT id AS asset_id, 'asset' AS kind, id AS id, keep_local AS keep_local FROM assets"
    " WHERE id IN (SELECT value FROM json_each(:ids)) AND (keep_local = 1 OR keep_from_swaps = 1)"
    " UNION SELECT ap.asset_id, 'person', p.id, p.keep_local FROM asset_people ap"
    " JOIN people p ON p.id = ap.person_id"
    " WHERE ap.asset_id IN (SELECT value FROM json_each(:ids))"
    " AND (p.keep_local = 1 OR p.keep_from_swaps = 1)"
    " UNION SELECT atg.asset_id, 'tag', t.id, t.keep_local FROM asset_tags atg"
    " JOIN tags t ON t.id = atg.tag_id"
    " WHERE atg.asset_id IN (SELECT value FROM json_each(:ids))"
    " AND (t.keep_local = 1 OR t.keep_from_swaps = 1)"
    " UNION SELECT aa.asset_id, 'site', pl.id, pl.keep_local FROM asset_usernames aa"
    " JOIN usernames ac ON ac.id = aa.username_id"
    " JOIN ("
    "WITH RECURSIVE reach_up(site_id, ancestor_id) AS ("
    "SELECT id, id FROM sites"
    " UNION SELECT r.site_id, p.parent_id FROM reach_up r"
    " JOIN sites p ON p.id = r.ancestor_id WHERE p.parent_id IS NOT NULL)"
    " SELECT site_id, ancestor_id FROM reach_up"
    ") reach ON reach.site_id = ac.site_id"
    " JOIN sites pl ON pl.id = reach.ancestor_id"
    " WHERE aa.asset_id IN (SELECT value FROM json_each(:ids))"
    " AND (pl.keep_local = 1 OR pl.keep_from_swaps = 1)"
    " UNION SELECT fl.asset_id, 'folder', kf.id, kf.keep_local FROM asset_locations fl"
    " JOIN folder_ancestry fan ON fan.folder_id = fl.folder_id"
    " JOIN folders kf ON kf.id = fan.ancestor_id"
    " WHERE fl.asset_id IN (SELECT value FROM json_each(:ids))"
    " AND (kf.keep_local = 1 OR kf.keep_from_swaps = 1)"
    " ORDER BY 1, 2, 3"
)


async def refusers_among(database: Database, asset_ids: Sequence[str]) -> dict[str, list[Refuser]]:
    if not asset_ids:
        return {}
    rows = await database.fetch_all(
        _REFUSERS_AMONG, {"ids": json.dumps(list(dict.fromkeys(asset_ids)))}
    )
    found: dict[str, list[Refuser]] = {}
    for row in rows:
        found.setdefault(str(row["asset_id"]), []).append(
            Refuser(kind=str(row["kind"]), id=str(row["id"]), kept_local=bool(row["keep_local"]))
        )
    return found


_REFUSERS_OF_FOLDER = point_read(
    "catalog.refusers_of_folder",
    "SELECT f.id AS id, f.keep_local AS keep_local FROM folder_ancestry an"
    " JOIN folders f ON f.id = an.ancestor_id"
    " WHERE an.folder_id = ? AND an.depth > 0 AND (f.keep_local = 1 OR f.keep_from_swaps = 1)"
    " ORDER BY an.depth",
)


async def refusers_of_folder(database: Database, folder_id: str) -> list[Refuser]:
    if not folder_id:
        return []
    rows = await database.fetch_all(_REFUSERS_OF_FOLDER, (folder_id,))
    return [
        Refuser(kind="folder", id=str(row["id"]), kept_local=bool(row["keep_local"]))
        for row in rows
    ]


_MARKED_FOLDERS = (
    "SELECT id, keep_local, keep_from_swaps FROM folders WHERE keep_local = ?"
    " UNION SELECT id, keep_local, keep_from_swaps FROM folders WHERE keep_from_swaps = ?"
)


async def marked_folders(database: Database) -> dict[str, tuple[bool, bool]]:
    rows = await database.fetch_all(_MARKED_FOLDERS, (1, 1))
    return {str(row["id"]): (bool(row["keep_local"]), bool(row["keep_from_swaps"])) for row in rows}
