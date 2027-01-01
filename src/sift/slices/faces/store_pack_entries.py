# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence

from sift.kernel.db import Connection, Row, in_clause
from sift.kernel.ids import new_id
from sift.kernel.sorting import sort_key
from sift.kernel.sql_splice import splice
from sift.slices.faces import recognize
from sift.slices.faces.models import Vector
from sift.slices.faces.store_pictures import PicturesStore, _write_pictures
from sift.slices.faces.store_records import now_ms

_LIBRARY_FACES = (
    "SELECT t.id AS track_id, t.asset_id AS asset_id, t.person_id AS person_id, "
    "t.attribution AS attribution, t.pile_id AS pile_id, d.embedding AS embedding "
    "FROM face_tracks AS t "
    "JOIN face_scans AS s ON s.asset_id = t.asset_id AND s.recognizer = ? "
    "JOIN face_detections AS d ON d.id = ("
    "  SELECT best.id FROM face_detections AS best "
    "   WHERE best.track_id = t.id "
    "   ORDER BY best.quality DESC, best.id LIMIT 1"
    ") {{SCOPE}}ORDER BY t.id"
)
_LIBRARY_FACES_ALL = splice(_LIBRARY_FACES, SCOPE="")
_LIBRARY_FACES_OF_FILE = splice(_LIBRARY_FACES, SCOPE="WHERE t.asset_id = ? ")


class PackEntriesStore(PicturesStore):
    async def keep_pack_entry(
        self,
        *,
        pack_id: str,
        name: str,
        aliases: Sequence[str],
        links: Sequence[str],
        source: str | None = None,
        confirmed: int | None = None,
    ) -> str:
        entry_id = new_id()
        await self._db.execute(
            "INSERT INTO pack_entries"
            " (id, pack_id, name, aliases, links, created_at, source, confirmed)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(pack_id, name COLLATE NOCASE)"
            " DO UPDATE SET source = COALESCE(pack_entries.source, excluded.source)",
            (
                entry_id,
                pack_id,
                name,
                json.dumps(list(aliases)),
                json.dumps(list(links)),
                now_ms(),
                source,
                confirmed,
            ),
        )
        row = await self._db.fetch_one(
            "SELECT id FROM pack_entries WHERE pack_id = ? AND name = ? COLLATE NOCASE",
            (pack_id, name),
        )
        return str(row["id"]) if row is not None else entry_id

    async def keep_entry_face(
        self,
        entry_id: str,
        *,
        vector: Vector,
        quality: float,
        crop: bytes | None,
        digest: str,
        recognizer: str,
        turned: bool = False,
    ) -> str | None:
        face_id = new_id()
        path = self.crop_path(self.reference_root, face_id)
        held = await self._db.fetch_one(
            "SELECT id FROM pack_entry_faces WHERE entry_id = ? AND crop_digest = ?",
            (entry_id, digest),
        )
        if held is not None:
            return None
        if crop is not None:
            await asyncio.to_thread(_write_pictures, [(path, crop)])
        await self._db.execute(
            "INSERT INTO pack_entry_faces "
            "(id, entry_id, crop_path, crop_digest, embedding, quality, recognizer, turned) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                face_id,
                entry_id,
                self.relative(self.reference_root, face_id) if crop is not None else None,
                digest,
                recognize.pack(vector),
                quality,
                recognizer,
                int(turned),
            ),
        )
        return face_id

    async def unclaimed_entries(self, name: str | None = None) -> list[Row]:
        if name is None:
            return await self._db.fetch_all(
                "SELECT * FROM pack_entries WHERE claimed_person_id IS NULL "
                "ORDER BY name COLLATE NOCASE"
            )
        rows = await self._db.fetch_all(
            "SELECT * FROM pack_entries WHERE claimed_person_id IS NULL "
            "AND (name = ? COLLATE NOCASE OR EXISTS ("
            "  SELECT 1 FROM json_each(pack_entries.aliases) WHERE value = ? COLLATE NOCASE"
            ")) ORDER BY name COLLATE NOCASE",
            (name, name),
        )
        return rows

    SWAPPED_PACKS = "swap "

    async def fingerprints_held(self, recognizer: str) -> list[tuple[str, bytes]]:
        rows = await self._db.fetch_all(
            "SELECT e.id AS entry_id, f.embedding AS embedding FROM pack_entries e"
            " JOIN face_packs p ON p.id = e.pack_id"
            " JOIN pack_entry_faces f ON f.entry_id = e.id"
            " WHERE e.claimed_person_id IS NULL AND e.declined_at IS NULL AND f.turned = 0"
            " AND substr(p.name, 1, ?) != ? AND f.recognizer = ? ORDER BY e.id, f.id",
            (len(self.SWAPPED_PACKS), self.SWAPPED_PACKS, recognizer),
        )
        return [(str(row["entry_id"]), bytes(row["embedding"])) for row in rows]

    async def held_for_export(self, recognizer: str) -> list[Row]:
        rows = await self._db.fetch_all(
            "SELECT e.id AS entry_id, e.name AS name, e.aliases AS aliases, e.links AS links,"
            " e.confirmed AS confirmed FROM pack_entries e JOIN face_packs p ON p.id = e.pack_id"
            " WHERE e.claimed_person_id IS NULL AND substr(p.name, 1, ?) != ?"
            " AND EXISTS (SELECT 1 FROM pack_entry_faces f"
            "  WHERE f.entry_id = e.id AND f.recognizer = ?)",
            (len(self.SWAPPED_PACKS), self.SWAPPED_PACKS, recognizer),
        )
        return sorted(rows, key=lambda row: (sort_key(str(row["name"])), str(row["entry_id"])))

    async def people_named(self, names: Sequence[str]) -> dict[str, list[str]]:
        if not names:
            return {}
        sql, params = in_clause(
            "SELECT id, name FROM people WHERE name COLLATE NOCASE IN (?*) ORDER BY id", names
        )
        found: dict[str, list[str]] = {}
        for row in await self._db.fetch_all(sql, tuple(params)):
            found.setdefault(str(row["name"]).casefold(), []).append(str(row["id"]))
        return found

    async def fingerprints_stamp(self) -> tuple[int, int, int]:
        row = await self._db.fetch_one(
            "SELECT (SELECT COUNT(*) FROM pack_entries"
            "        WHERE claimed_person_id IS NULL AND declined_at IS NULL) AS waiting,"
            " (SELECT COUNT(*) FROM pack_entry_faces) AS faces,"
            " (SELECT COALESCE(MAX(created_at), 0) FROM pack_entries) AS newest",
            (),
        )
        if row is None:  # pragma: no cover
            return (0, 0, 0)
        return (int(row["waiting"]), int(row["faces"]), int(row["newest"]))

    async def open_groups(self, recognizer: str) -> list[tuple[str, bytes]]:
        rows = await self._db.fetch_all(
            "SELECT id, centroid FROM face_piles"
            " WHERE status = 'open' AND recognizer = ? AND size > 0"
            " ORDER BY id",
            (recognizer,),
        )
        return [(str(row["id"]), bytes(row["centroid"])) for row in rows]

    async def entry(self, entry_id: str) -> Row | None:
        return await self._db.fetch_one(
            "SELECT e.*, COALESCE(e.source, p.name) AS pack"
            " FROM pack_entries e JOIN face_packs p ON p.id = e.pack_id WHERE e.id = ?",
            (entry_id,),
        )

    async def library_faces(
        self, recognizer: str, asset_id: str | None = None
    ) -> list[tuple[str, str, str | None, str | None, str | None, bytes]]:
        if asset_id is None:
            rows = await self._db.sweep_all(
                _LIBRARY_FACES_ALL, (recognizer,), what="facial fingerprints"
            )
        else:
            rows = await self._db.fetch_all(_LIBRARY_FACES_OF_FILE, (recognizer, asset_id))
        return [
            (
                str(row["track_id"]),
                str(row["asset_id"]),
                None if row["person_id"] is None else str(row["person_id"]),
                None if row["attribution"] is None else str(row["attribution"]),
                None if row["pile_id"] is None else str(row["pile_id"]),
                bytes(row["embedding"]),
            )
            for row in rows
        ]

    async def pack_row(self, pack_id: str) -> Row | None:
        return await self._db.fetch_one("SELECT * FROM face_packs WHERE id = ?", (pack_id,))

    async def pack_entry_names(self, pack_id: str) -> set[str]:
        rows = await self._db.fetch_all(
            "SELECT name FROM pack_entries WHERE pack_id = ?", (pack_id,)
        )
        return {str(row["name"]).casefold() for row in rows}

    async def pack_face_ids(self, pack_id: str) -> set[str]:
        rows = await self._db.fetch_all(
            "SELECT f.id FROM pack_entry_faces f JOIN pack_entries e ON e.id = f.entry_id"
            " WHERE e.pack_id = ?",
            (pack_id,),
        )
        return {str(row["id"]) for row in rows}

    async def claimed_entries(self, pack_id: str) -> list[Row]:
        return await self._db.fetch_all(
            "SELECT * FROM pack_entries WHERE pack_id = ? AND claimed_person_id IS NOT NULL"
            " ORDER BY id",
            (pack_id,),
        )

    async def entry_faces(self, entry_id: str) -> list[Row]:
        return await self._db.fetch_all(
            "SELECT * FROM pack_entry_faces WHERE entry_id = ? AND turned = 0 ORDER BY quality DESC",
            (entry_id,),
        )

    async def claim_entry_on(self, connection: Connection, entry_id: str, person_id: str) -> bool:
        rows = await connection.execute_fetchall(
            "UPDATE pack_entries SET claimed_person_id = ? "
            "WHERE id = ? AND claimed_person_id IS NULL RETURNING id",
            (person_id, entry_id),
        )
        return bool(list(rows))

    async def decline_entry(self, entry_id: str) -> None:
        await self._db.execute(
            "UPDATE pack_entries SET claimed_person_id = NULL, declined_at = ? WHERE id = ?",
            (now_ms(), entry_id),
        )
