# SPDX-License-Identifier: AGPL-3.0-or-later
"""Removing a facial fingerprints file: what it brought comes out, and is kept for its Undo.

What a file brought is its entries with their faces, and each reference its faces became: one
written with the file's id, or one a claim of its entry wrote for that person. A reference somebody
confirmed on a face here (`track_id`) or that another file's entry also gave that person stays; one
still carrying this file's id loses it, so the file's row can go. Everything that went is kept in
`undo_rows` under the History line, its pictures left on disk and named there (`HELD_PICTURES`), so
the Undo puts back the same rows and the tidy leaves those pictures alone.
"""

from __future__ import annotations

import base64
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from sift.kernel.db import Connection, Database, Row

#: The key of a kept row's picture, read by the faces tidy straight from `undo_rows`.
PICTURE = "face_picture"

#: Every picture a removal holds for its Undo.
HELD_PICTURES = (
    "SELECT json_extract(row, '$.face_picture') AS crop_path FROM undo_rows"
    " WHERE json_extract(row, '$.face_picture') IS NOT NULL"
)

#: The files a person can remove: never the standing row folder imports hang off, nor a swap's.
_INSTALLED = """
SELECT p.id AS id, p.version AS version, p.installed_at AS installed_at,
       COALESCE((SELECT e.source FROM pack_entries e
                  WHERE e.pack_id = p.id AND e.source IS NOT NULL LIMIT 1),
                CASE WHEN p.library IS NULL THEN p.name END) AS name,
       (SELECT COUNT(*) FROM pack_entries e
         WHERE e.pack_id = p.id AND e.claimed_person_id IS NULL) AS waiting
  FROM face_packs p
 WHERE p.name <> ? COLLATE NOCASE AND substr(p.name, 1, ?) <> ?
 ORDER BY p.installed_at DESC, p.id
"""

_ONE = (
    "SELECT * FROM face_packs WHERE id = ? AND name <> ? COLLATE NOCASE AND substr(name, 1, ?) <> ?"
)

#: The references this file brought that nothing else holds. `?1` is the file.
_BROUGHT = """
WITH mine AS (
  SELECT r.id AS id, r.person_id AS person_id, r.crop_digest AS crop_digest
    FROM pack_entries e
    JOIN pack_entry_faces f ON f.entry_id = e.id
    JOIN face_references r ON r.person_id = e.claimed_person_id AND r.crop_digest = f.crop_digest
   WHERE e.pack_id = ?1 AND r.pack_id IS NULL
  UNION
  SELECT id, person_id, crop_digest FROM face_references WHERE pack_id = ?1
)
SELECT r.* FROM mine m JOIN face_references r ON r.id = m.id
 WHERE r.origin = 'pack' AND r.track_id IS NULL
   AND NOT EXISTS (SELECT 1 FROM pack_entries e JOIN pack_entry_faces f ON f.entry_id = e.id
                    WHERE e.pack_id <> ?1 AND e.claimed_person_id = m.person_id
                      AND f.crop_digest = m.crop_digest)
 ORDER BY r.id
"""

_ENTRIES = "SELECT * FROM pack_entries WHERE pack_id = ? ORDER BY id"
_ENTRY_FACES = (
    "SELECT f.* FROM pack_entry_faces f JOIN pack_entries e ON e.id = f.entry_id"
    " WHERE e.pack_id = ? ORDER BY f.id"
)
_DROP_REFERENCES = "DELETE FROM face_references WHERE id IN (SELECT value FROM json_each(?))"
#: What stays of this file's references, freed of its id so the row's cascade leaves them.
_UNLINK = (
    "UPDATE face_references SET pack_id = NULL WHERE pack_id = ?"
    " AND id NOT IN (SELECT value FROM json_each(?)) RETURNING id"
)
_DROP_PACK = "DELETE FROM face_packs WHERE id = ?"

_CLASH = (
    "SELECT 1 FROM face_packs WHERE name = ? COLLATE NOCASE"
    " OR (? IS NOT NULL AND library = ?) LIMIT 1"
)
_PUT_PACK = (
    "INSERT INTO face_packs (id, name, version, recognizer, dimension, digest, installed_at,"
    " library) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
)
#: A person deleted since takes back no claim.
_PUT_ENTRY = (
    "INSERT INTO pack_entries (id, pack_id, name, aliases, links, claimed_person_id, created_at,"
    " declined_at, source, confirmed)"
    " VALUES (?, ?, ?, ?, ?, (SELECT id FROM people WHERE id = ?), ?, ?, ?, ?)"
)
_PUT_ENTRY_FACE = (
    "INSERT INTO pack_entry_faces (id, entry_id, crop_path, crop_digest, embedding, quality,"
    " recognizer, turned) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
)
#: Only to a person still here, never over the same picture given to her since, and never from a
#: file taken out since.
_PUT_REFERENCE = (
    "INSERT OR IGNORE INTO face_references (id, person_id, crop_path, crop_digest, embedding,"
    " quality, origin, pack_id, recognizer, pixels, track_id, asset_id, created_at, source,"
    " retired_at) SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?"
    " WHERE EXISTS (SELECT 1 FROM people WHERE id = ?)"
    " AND (? IS NULL OR EXISTS (SELECT 1 FROM face_packs WHERE id = ?))"
)
_RELINK = (
    "UPDATE face_references SET pack_id = ? WHERE pack_id IS NULL"
    " AND id IN (SELECT value FROM json_each(?))"
)

_PACK_COLUMNS = (
    "id",
    "name",
    "version",
    "recognizer",
    "dimension",
    "digest",
    "installed_at",
    "library",
)
_ENTRY_COLUMNS = (
    "id",
    "pack_id",
    "name",
    "aliases",
    "links",
    "claimed_person_id",
    "created_at",
    "declined_at",
    "source",
    "confirmed",
)
_FACE_COLUMNS = (
    "id",
    "entry_id",
    "crop_path",
    "crop_digest",
    "embedding",
    "quality",
    "recognizer",
    "turned",
)
_REFERENCE_COLUMNS = (
    "id",
    "person_id",
    "crop_path",
    "crop_digest",
    "embedding",
    "quality",
    "origin",
    "pack_id",
    "recognizer",
    "pixels",
    "track_id",
    "asset_id",
    "created_at",
    "source",
    "retired_at",
)


@dataclass(frozen=True, slots=True)
class InstalledPack:
    """One facial fingerprints file taken in, as its row in Settings > Faces lists it."""

    id: str
    name: str | None
    version: str
    installed_at: int
    waiting: int
    faces: int


@dataclass
class RemovedPack:
    """What removing one file took out, and what its Undo keeps."""

    name: str | None
    faces: int = 0
    waiting: int = 0
    #: The People who lost a face, each a subject of the line.
    people: list[str] = field(default_factory=list)
    kept: list[dict[str, object]] = field(default_factory=list)
    pictures: list[str] = field(default_factory=list)


def _excluded(folders: str, swapped: str) -> tuple[str, int, str]:
    return (folders, len(swapped), swapped)


async def installed_packs(database: Database, *, folders: str, swapped: str) -> list[InstalledPack]:
    """Every file a person took in, newest first, with how many waiting entries and how many
    faces given to People removing it takes out."""
    rows = await database.fetch_all(_INSTALLED, _excluded(folders, swapped))
    out: list[InstalledPack] = []
    for row in rows:
        brought = await database.fetch_all(_BROUGHT, (str(row["id"]),))
        out.append(
            InstalledPack(
                id=str(row["id"]),
                name=None if row["name"] is None else str(row["name"]),
                version=str(row["version"]),
                installed_at=int(row["installed_at"]),
                waiting=int(row["waiting"]),
                faces=len(brought),
            )
        )
    return out


def _kept(table: str, row: Row, columns: Sequence[str]) -> dict[str, object]:
    """One row as `undo_rows` holds it: bytes as base64, its picture named at the top."""
    values: dict[str, object] = {}
    for column in columns:
        value = row[column]
        values[column] = (
            {"b64": base64.b64encode(value).decode("ascii")} if isinstance(value, bytes) else value
        )
    held: dict[str, object] = {"table": table, "row": values}
    if "crop_path" in columns and row["crop_path"]:
        held[PICTURE] = str(row["crop_path"])
    return held


def kept_reference(row: Row) -> dict[str, object]:
    """One reference as `undo_rows` holds it, for `put_back_references_on`."""
    return _kept("face_references", row, _REFERENCE_COLUMNS)


async def put_back_references_on(
    connection: Connection, rows: Sequence[Mapping[str, object]]
) -> int:
    """Write kept references back as they were, inside the caller's write. How many."""
    cursor = await connection.executemany(
        _PUT_REFERENCE,
        [
            (
                *(_value(row.get(column)) for column in _REFERENCE_COLUMNS),
                row.get("person_id"),
                row.get("pack_id"),
                row.get("pack_id"),
            )
            for row in rows
        ],
    )
    return max(0, int(cursor.rowcount or 0))


async def remove_pack_on(
    connection: Connection, pack_id: str, *, folders: str, swapped: str
) -> RemovedPack | None:
    """Take one file and what it brought out, inside the caller's write. None where it is not a
    file a person can remove (gone, the folder imports' row, or a swap's)."""
    found = list(await connection.execute_fetchall(_ONE, (pack_id, *_excluded(folders, swapped))))
    if not found:
        return None
    pack = found[0]
    entries = list(await connection.execute_fetchall(_ENTRIES, (pack_id,)))
    faces = list(await connection.execute_fetchall(_ENTRY_FACES, (pack_id,)))
    brought = list(await connection.execute_fetchall(_BROUGHT, (pack_id,)))
    taken = json.dumps([str(one["id"]) for one in brought])
    unlinked = [
        str(one["id"]) for one in await connection.execute_fetchall(_UNLINK, (pack_id, taken))
    ]
    await connection.execute(_DROP_REFERENCES, (taken,))
    await connection.execute(_DROP_PACK, (pack_id,))
    source = next((str(one["source"]) for one in entries if one["source"]), None)
    removed = RemovedPack(
        name=source or (None if pack["library"] is not None else str(pack["name"])),
        faces=len(brought),
        waiting=sum(1 for one in entries if one["claimed_person_id"] is None),
        people=list(dict.fromkeys(str(one["person_id"]) for one in brought)),
    )
    removed.kept = [
        _kept("face_packs", pack, _PACK_COLUMNS),
        *(_kept("pack_entries", one, _ENTRY_COLUMNS) for one in entries),
        *(_kept("pack_entry_faces", one, _FACE_COLUMNS) for one in faces),
        *(_kept("face_references", one, _REFERENCE_COLUMNS) for one in brought),
        {"table": "unlinked", "row": {"pack_id": pack_id, "ids": unlinked}},
    ]
    removed.pictures = [str(one[PICTURE]) for one in removed.kept if one.get(PICTURE)]
    return removed


def _value(raw: object) -> object:
    if isinstance(raw, dict) and isinstance(raw.get("b64"), str):
        return base64.b64decode(raw["b64"])
    return raw


async def _put(
    connection: Connection,
    rows: Sequence[tuple[str, Mapping[str, object]]],
    table: str,
    columns: Sequence[str],
    statement: str,
) -> None:
    """Write back every kept row of one table."""
    for kind, row in rows:
        if kind != table:
            continue
        await connection.execute(statement, tuple(_value(row.get(column)) for column in columns))


async def put_back_pack_on(connection: Connection, kept: Sequence[Mapping[str, object]]) -> bool:
    """Write a removed file back from what its removal kept, inside the caller's write. False
    where nothing was kept, or a file of the same name or library has been taken in since: two
    rows cannot share either, and the newer one stands."""
    rows: list[tuple[str, Mapping[str, object]]] = []
    for one in kept:
        row = one.get("row")
        if isinstance(row, dict):
            rows.append((str(one.get("table")), row))
    pack = next((row for table, row in rows if table == "face_packs"), None)
    if pack is None:
        return False
    library = pack.get("library")
    if list(await connection.execute_fetchall(_CLASH, (pack.get("name"), library, library))):
        return False
    # In this order: an entry needs its file, a face its entry.
    await _put(connection, rows, "face_packs", _PACK_COLUMNS, _PUT_PACK)
    await _put(connection, rows, "pack_entries", _ENTRY_COLUMNS, _PUT_ENTRY)
    await _put(connection, rows, "pack_entry_faces", _FACE_COLUMNS, _PUT_ENTRY_FACE)
    await put_back_references_on(
        connection, [row for table, row in rows if table == "face_references"]
    )
    for kind, row in rows:
        if kind == "unlinked":
            ids = row.get("ids")
            await connection.execute(
                _RELINK, (row.get("pack_id"), json.dumps(ids if isinstance(ids, list) else []))
            )
    return True
