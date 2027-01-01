# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING

from sift.kernel.db import Connection, Row, in_clause
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.slices.faces.models import (
    Attribution,
    NamedBy,
    Origin,
)
from sift.slices.faces.receipts import FINGERPRINTS_QUEUE
from sift.slices.faces.store_pictures import (
    PicturesStore,
    _remove_pictures,
)
from sift.slices.faces.store_records import (
    _STAMP_PILE,
    Remeasured,
    SetAside,
    Undescribed,
    now_ms,
)

if TYPE_CHECKING:
    from sift.slices.faces.forget_all import Progress, Touched

_REMEMBERED_DESCRIPTIONS: tuple[str, ...] = (
    "UPDATE face_confirmations SET embedding = ?, recognizer = ? "
    "WHERE asset_id = ? AND embedding = ?",
    "UPDATE face_ignored SET embedding = ?, recognizer = ? WHERE asset_id = ? AND embedding = ?",
    "UPDATE face_grouping SET embedding = ?, recognizer = ? WHERE asset_id = ? AND embedding = ?",
    "UPDATE face_rejected SET embedding = ?, recognizer = ? WHERE asset_id = ? AND embedding = ?",
)


_SET_ASIDE_GONE = (
    "INSERT OR IGNORE INTO face_names_set_aside (track_id, person_id, asset_id, picture_gone) "
    "SELECT t.id, t.person_id, t.asset_id, 1 FROM face_tracks AS t WHERE t.asset_id = ? "
    "AND t.person_id IS NOT NULL AND t.attribution IN (?, ?) "
    "AND NOT EXISTS (SELECT 1 FROM face_detections AS d WHERE d.track_id = t.id)"
)

_NAMED_BY_SOMEBODY_WITH_NO_PICTURE_LEFT = (
    "SELECT d.id AS id FROM face_detections AS d JOIN face_tracks AS t ON t.id = d.track_id "
    "WHERE d.id IN (SELECT value FROM json_each(:gone)) "
    "AND (t.attribution = 'confirmed' OR (t.attribution = 'matched' AND t.named_by = 'person')) "
    "AND NOT EXISTS (SELECT 1 FROM face_detections AS o WHERE o.track_id = t.id "
    "AND o.id NOT IN (SELECT value FROM json_each(:gone)))"
)

_SET_ASIDE_CLEARED = (
    "INSERT OR IGNORE INTO face_names_set_aside (track_id, person_id, asset_id) "
    "SELECT id, person_id, asset_id FROM face_tracks "
    "WHERE asset_id = ? AND person_id IS NOT NULL AND attribution = ? AND named_by IS NOT ?"
)


async def _drop_emptied(connection: Connection, asset_id: str) -> int:
    await connection.execute(
        _SET_ASIDE_GONE, (asset_id, Attribution.MATCHED.value, Attribution.CONFIRMED.value)
    )
    emptied = await connection.execute_fetchall(
        "DELETE FROM face_tracks WHERE asset_id = ? AND NOT EXISTS ("
        "  SELECT 1 FROM face_detections AS d WHERE d.track_id = face_tracks.id"
        ") RETURNING id",
        (asset_id,),
    )
    return len(list(emptied))


async def _let_go_of_pictureless(
    connection: Connection, asset_id: str, gone: Sequence[str], undescribed: bytes
) -> Undescribed:
    if not gone:
        return Undescribed(removed=0, staying=0)
    staying = [
        str(row["id"])
        for row in await connection.execute_fetchall(
            _NAMED_BY_SOMEBODY_WITH_NO_PICTURE_LEFT, {"gone": json.dumps(list(gone))}
        )
    ]
    await connection.executemany(
        "UPDATE face_detections SET embedding = ?, strength = 0 WHERE id = ?",
        [(undescribed, one) for one in staying],
    )
    await connection.executemany(
        "DELETE FROM face_detections WHERE id = ?", [(one,) for one in gone if one not in staying]
    )
    removed = await _drop_emptied(connection, asset_id)
    return Undescribed(removed=removed, staying=len(staying))


class ModelsStore(PicturesStore):
    async def measured_by_others(self, recognizer: str, *, limit: int) -> list[str]:
        rows = await self._db.fetch_all(
            "SELECT asset_id FROM face_scans WHERE recognizer != ? "
            "ORDER BY scanned_at, asset_id LIMIT ?",
            (recognizer, limit),
        )
        return [str(row["asset_id"]) for row in rows]

    async def count_measured_by_others(self, recognizer: str) -> int:
        row = await self._db.fetch_one(
            "SELECT COUNT(*) AS n FROM face_scans WHERE recognizer != ?", (recognizer,)
        )
        return 0 if row is None else int(row["n"])

    async def references_measured_by_others(
        self, recognizer: str, *, limit: int
    ) -> list[tuple[str, str, Origin]]:
        rows = await self._db.fetch_all(
            "SELECT id, crop_path, origin FROM face_references "
            "WHERE recognizer != ? AND crop_path IS NOT NULL ORDER BY id LIMIT ?",
            (recognizer, limit),
        )
        return [(str(row["id"]), str(row["crop_path"]), Origin(row["origin"])) for row in rows]

    async def count_unmeasurable_references(self, recognizer: str) -> int:
        row = await self._db.fetch_one(
            "SELECT COUNT(*) AS n FROM face_references WHERE recognizer != ? AND crop_path IS NULL",
            (recognizer,),
        )
        return 0 if row is None else int(row["n"])

    async def detections_of_file(self, asset_id: str) -> list[tuple[str, str, bytes]]:
        rows = await self._db.fetch_all(
            "SELECT d.id AS id, d.crop_path AS crop_path, d.embedding AS embedding "
            "FROM face_detections AS d JOIN face_tracks AS t ON t.id = d.track_id "
            "WHERE t.asset_id = ? ORDER BY d.id",
            (asset_id,),
        )
        return [(str(row["id"]), str(row["crop_path"]), bytes(row["embedding"])) for row in rows]

    async def remeasure_file(
        self,
        asset_id: str,
        measured: Sequence[Remeasured],
        *,
        gone: Sequence[str],
        recognizer: str,
        undescribed: bytes = b"",
    ) -> Undescribed:
        async with self._db.write() as connection:
            for face in measured:
                await connection.execute(
                    "UPDATE face_detections SET embedding = ?, strength = ? WHERE id = ?",
                    (face.embedding, face.strength, face.id),
                )
                for table in _REMEMBERED_DESCRIPTIONS:
                    await connection.execute(
                        table, (face.embedding, recognizer, asset_id, face.previous)
                    )
            left = await _let_go_of_pictureless(connection, asset_id, gone, undescribed)
            await connection.execute(
                _SET_ASIDE_CLEARED,
                (asset_id, Attribution.MATCHED.value, NamedBy.PERSON.value),
            )
            await connection.execute(
                "UPDATE face_tracks SET person_id = NULL, confidence = NULL, attribution = NULL, "
                "attributed_at = NULL, named_by = NULL "
                "WHERE asset_id = ? AND attribution IN (?, ?) AND named_by IS NOT ?",
                (
                    asset_id,
                    Attribution.MATCHED.value,
                    Attribution.SUGGESTED.value,
                    NamedBy.PERSON.value,
                ),
            )
            await connection.execute(
                "UPDATE face_tracks SET confidence = NULL WHERE asset_id = ? AND attribution = ?",
                (asset_id, Attribution.MATCHED.value),
            )
            await connection.execute(
                "UPDATE face_scans SET recognizer = ? WHERE asset_id = ?", (recognizer, asset_id)
            )
            piles = await connection.execute_fetchall(
                "SELECT DISTINCT pile_id FROM face_tracks "
                "WHERE asset_id = ? AND pile_id IS NOT NULL",
                (asset_id,),
            )
            for pile in piles:
                await connection.execute(_STAMP_PILE, (str(pile["pile_id"]),))
        return left

    async def names_set_aside(self, asset_id: str | None = None) -> list[SetAside]:
        rows = await self._db.sweep_all(
            "SELECT track_id, person_id, asset_id, picture_gone FROM face_names_set_aside "
            "WHERE ?1 IS NULL OR asset_id = ?1 ORDER BY track_id",
            (asset_id,),
            what="names set aside",
        )
        return [
            SetAside(
                track_id=str(row["track_id"]),
                person_id=str(row["person_id"]),
                asset_id=str(row["asset_id"]),
                picture_gone=bool(row["picture_gone"]),
            )
            for row in rows
        ]

    async def let_go_of_set_aside(self, said: Sequence[SetAside]) -> None:
        for start in range(0, len(said), MAX_PAGE_SIZE):
            sql, params = in_clause(
                "DELETE FROM face_names_set_aside WHERE track_id IN (?*)",
                [one.track_id for one in said[start : start + MAX_PAGE_SIZE]],
            )
            await self._db.execute(sql, params)

    async def keep_reference_without_picture(self, reference_id: str) -> str | None:
        async with self._db.write() as connection:
            rows = await connection.execute_fetchall(
                "UPDATE face_references SET crop_path = NULL WHERE id = ? RETURNING asset_id",
                (reference_id,),
            )
        return next((str(row["asset_id"]) for row in rows if row["asset_id"] is not None), None)

    async def forget_reference(self, reference_id: str) -> None:
        await self._db.execute("DELETE FROM face_references WHERE id = ?", (reference_id,))

    async def remeasure_reference(
        self, reference_id: str, *, embedding: bytes, recognizer: str
    ) -> None:
        await self._db.execute(
            "UPDATE face_references SET embedding = ?, recognizer = ? WHERE id = ?",
            (embedding, recognizer, reference_id),
        )

    async def remove_references(
        self, *, person_id: str | None = None, pack_id: str | None = None
    ) -> int:
        if person_id is not None:
            rows = await self._db.fetch_all(
                "SELECT id, crop_path FROM face_references WHERE person_id = ?", (person_id,)
            )
            await self._db.execute("DELETE FROM face_references WHERE person_id = ?", (person_id,))
        elif pack_id is not None:
            rows = await self._db.fetch_all(
                "SELECT id, crop_path FROM face_references WHERE pack_id = ?", (pack_id,)
            )
            await self._db.execute("DELETE FROM face_references WHERE pack_id = ?", (pack_id,))
        else:
            raise ValueError("removing references needs a person or a pack to remove them for")

        stored = [str(row["crop_path"] or "") for row in rows]
        await asyncio.to_thread(lambda: _remove_pictures(self._resolve_all(stored)))
        return len(rows)

    async def pack_by_name(self, name: str) -> Row | None:
        return await self._db.fetch_one(
            "SELECT * FROM face_packs WHERE name = ? COLLATE NOCASE", (name,)
        )

    async def pack_names_of(self, pack_ids: Iterable[str]) -> list[str]:
        wanted = sorted(set(pack_ids))
        if not wanted:
            return []
        sql, params = in_clause("SELECT name FROM face_packs WHERE id IN (?*)", wanted)
        return [str(row["name"]) for row in await self._db.fetch_all(sql, params)]

    async def record_pack(
        self,
        *,
        name: str,
        version: str,
        recognizer: str,
        dimension: int,
        digest: str,
        library: str | None = None,
    ) -> str:
        if library is None:
            existing = await self.pack_by_name(name)
        else:
            existing = await self._db.fetch_one(
                "SELECT * FROM face_packs WHERE library = ?", (library,)
            )
        if existing is not None:
            if str(existing["digest"]) == digest:
                return str(existing["id"])
            await self.remove_references(pack_id=str(existing["id"]))
            held = await self._db.fetch_all(
                "SELECT f.crop_path FROM pack_entry_faces f JOIN pack_entries e"
                " ON e.id = f.entry_id WHERE e.pack_id = ?",
                (str(existing["id"]),),
            )
            stored = [str(row["crop_path"] or "") for row in held]
            await asyncio.to_thread(lambda: _remove_pictures(self._resolve_all(stored)))
            await self._db.execute("DELETE FROM face_packs WHERE id = ?", (str(existing["id"]),))
        pack_id = new_id()
        key = name if library is None else f"{self._FROM_A_LIBRARY}{pack_id}"
        await self._db.execute(
            "INSERT INTO face_packs (id, name, version, recognizer, dimension, digest, "
            "installed_at, library) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (pack_id, key, version, recognizer, dimension, digest, now_ms(), library),
        )
        return pack_id

    _FROM_A_LIBRARY = "library "

    async def own_library(self) -> str:
        async with self._db.write() as connection:
            await connection.execute(
                "INSERT OR IGNORE INTO face_own_library (one, id) VALUES (1, ?)", (new_id(),)
            )
            rows = await connection.execute_fetchall("SELECT id FROM face_own_library", ())
        return str(next(iter(rows))[0])

    FOLDER_IMPORTS = "Folders you imported"

    async def folder_import_pack(self, recognizer: str) -> str:
        existing = await self.pack_by_name(self.FOLDER_IMPORTS)
        if existing is not None:
            return str(existing["id"])
        pack_id = new_id()
        await self._db.execute(
            "INSERT INTO face_packs (id, name, version, recognizer, dimension, digest, "
            "installed_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (pack_id, self.FOLDER_IMPORTS, "", recognizer, 0, "", now_ms()),
        )
        return pack_id

    _SWAPPED = "swap "

    async def waiting_entries(self) -> list[Row]:
        return await self._db.fetch_all(
            "SELECT e.id AS entry_id, e.name AS name, e.created_at AS added_at,"
            " COALESCE(e.source, p.name) AS source, e.confirmed AS confirmed,"
            " (SELECT COUNT(*) FROM pack_entry_faces f WHERE f.entry_id = e.id) AS faces"
            " FROM pack_entries e JOIN face_packs p ON p.id = e.pack_id"
            " WHERE e.claimed_person_id IS NULL AND substr(p.name, 1, ?) != ?"
            " ORDER BY e.id DESC",
            (len(self._SWAPPED), self._SWAPPED),
        )

    async def remove_entry_on(self, connection: Connection, entry_id: str) -> Row | None:
        rows = list(
            await connection.execute_fetchall(
                "SELECT e.id AS entry_id, e.name AS name, COALESCE(e.source, p.name) AS source,"
                " (SELECT json_group_array(f.crop_path) FROM pack_entry_faces f"
                "  WHERE f.entry_id = e.id AND f.crop_path IS NOT NULL) AS crops"
                " FROM pack_entries e JOIN face_packs p ON p.id = e.pack_id"
                " WHERE e.id = ? AND e.claimed_person_id IS NULL",
                (entry_id,),
            )
        )
        if not rows:
            return None
        await connection.execute("DELETE FROM pack_entries WHERE id = ?", (entry_id,))
        await connection.execute(
            "DELETE FROM face_folder_read WHERE folder = ?", (str(rows[0]["name"]),)
        )
        return rows[0]

    async def folder_read_before(
        self, pack_id: str, recognizer: str, folder: str, digests: Sequence[str]
    ) -> bool:
        rows = await self._db.fetch_all(
            "SELECT digest FROM face_folder_read WHERE pack_id = ? AND recognizer = ?"
            " AND folder = ?",
            (pack_id, recognizer, folder),
        )
        return set(digests) <= {str(row["digest"]) for row in rows}

    async def keep_folder_read(
        self, pack_id: str, recognizer: str, folder: str, digests: Sequence[str]
    ) -> None:
        async with self._db.write() as connection:
            await connection.executemany(
                "INSERT OR IGNORE INTO face_folder_read (pack_id, recognizer, folder, digest)"
                " VALUES (?, ?, ?, ?)",
                [(pack_id, recognizer, folder, digest) for digest in dict.fromkeys(digests)],
            )

    async def remove_entry_pictures(self, crops: Sequence[str]) -> None:
        await asyncio.to_thread(lambda: _remove_pictures(self._resolve_all(crops)))

    async def created_from_fingerprints(
        self, person_ids: Sequence[str], *, act: str
    ) -> dict[str, str]:
        present = await self._db.fetch_all(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name IN "
            "('workbench_decisions', 'workbench_decision_subjects')",
            (),
        )
        if len(present) < 2 or not person_ids:
            return {}
        sql, params = in_clause(
            "SELECT s.subject_id AS person_id, json_extract(d.payload, '$.from') AS source"
            " FROM workbench_decision_subjects s"
            " CROSS JOIN workbench_decisions d ON d.id = s.decision_id"
            " WHERE s.kind = 'person' AND s.subject_id IN (?*) AND d.queue = ?"
            " AND d.reversed_at IS NULL AND json_extract(d.payload, '$.act') = ?"
            " AND json_extract(d.payload, '$.person_id') = s.subject_id"
            " ORDER BY d.decided_at",
            list(person_ids),
        )
        rows = await self._db.fetch_all(sql, (*params, FINGERPRINTS_QUEUE, act))
        return {str(row["person_id"]): str(row["source"]) for row in rows if row["source"]}

    async def pack_recognizer(self, pack_id: str) -> str | None:
        row = await self._db.fetch_one("SELECT recognizer FROM face_packs WHERE id = ?", (pack_id,))
        return None if row is None else str(row["recognizer"])

    async def packs(self) -> list[Row]:
        return await self._db.fetch_all("SELECT * FROM face_packs ORDER BY name", ())

    async def record_weight(self, weight_id: str, revision: str, digest: str, size: int) -> None:
        await self._db.execute(
            "INSERT INTO face_weights (id, revision, digest, size_bytes, installed_at) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET revision = excluded.revision, "
            "digest = excluded.digest, size_bytes = excluded.size_bytes, "
            "installed_at = excluded.installed_at",
            (weight_id, revision, digest, size, now_ms()),
        )

    async def weights(self) -> list[Row]:
        return await self._db.fetch_all("SELECT * FROM face_weights ORDER BY id", ())

    async def forget_everything(
        self,
        *,
        actor: Actor,
        touched: Touched | None = None,
        progress: Progress | None = None,
    ) -> int:
        from sift.slices.faces.forget_all import forget_all

        return await forget_all(
            self._db,
            actor=actor,
            roots=(self.detected_root, self.reference_root),
            touched=touched,
            progress=progress,
        )
