# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Mapping, Sequence
from pathlib import Path

from sift.kernel.access import Viewer
from sift.kernel.access.merging import staying
from sift.kernel.access.ranked import VIEWER_FILES, ranked_among
from sift.kernel.db import Connection, in_clause
from sift.kernel.db_writer import PagePacer
from sift.kernel.ids import new_id
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.kernel.sql_splice import splice
from sift.slices.faces import recognize
from sift.slices.faces.models import (
    GIVEN_BY_A_PERSON,
    AskedBy,
    Attribution,
    Origin,
    Reference,
    Vector,
)
from sift.slices.faces.receipts import IDENTIFIED_QUEUE, LEARNED_FROM
from sift.slices.faces.store_pack_removal import kept_reference, put_back_references_on
from sift.slices.faces.store_pictures import (
    _digest,
    _read_pictures,
    _write_pictures,
)
from sift.slices.faces.store_records import (
    _RETIRE_STARTERS,
    StoredFace,
    _reference,
    now_ms,
)
from sift.slices.faces.store_strength import StrengthStore

_REFERENCES_SEEN = splice(
    "SELECT COUNT(*) AS n FROM face_references WHERE person_id = :person AND origin != 'seed'"
    " AND (asset_id IS NULL OR EXISTS ({{VIEWER_FILES}} AND va.asset_id = face_references.asset_id))",
    VIEWER_FILES=VIEWER_FILES,
)

_STARTERS_STAND_DOWN = (
    "UPDATE face_references SET retired_at = ? "
    "WHERE person_id = ? AND origin = 'seed' AND retired_at IS NULL "
    "AND EXISTS (SELECT 1 FROM face_references AS own "
    "WHERE own.person_id = ? AND own.origin != 'seed')"
)


GAVE_A_REFERENCE = """
            SELECT DISTINCT d.track_id AS track_id
              FROM face_references r
              JOIN face_detections d ON d.crop_digest = r.crop_digest
             WHERE d.track_id IN (?*)
            """


_PEOPLE_WITH_CHOSEN_REFERENCES = splice(
    "SELECT p.id FROM face_reference_counts c CROSS JOIN people p ON p.id = c.person_id"
    " WHERE c.faces > 0 AND EXISTS (SELECT 1 FROM face_references r"
    " WHERE r.person_id = c.person_id AND r.origin != 'seed' AND r.recognizer = ?) AND {{STAYS}}"
    " ORDER BY p.name_sort, p.name, p.id",
    STAYS=staying("'person'", "p.id"),
)


_DROP_CLAIMED = "DELETE FROM face_references WHERE person_id = ? AND track_id = ? RETURNING *"
_DROP_PICTURED = "DELETE FROM face_references WHERE person_id = ? AND crop_digest = ? RETURNING *"


async def drop_references_on(
    connection: Connection,
    person_id: str,
    track_id: str,
    digests: Sequence[str],
    kept: list[dict[str, object]] | None,
) -> int:
    gone = 0
    drops = [(_DROP_CLAIMED, track_id), *((_DROP_PICTURED, digest) for digest in digests)]
    for sql, key in drops:
        removed = list(await connection.execute_fetchall(sql, (person_id, key)))
        gone += len(removed)
        if kept is not None:
            kept += [{**kept_reference(row), "face": track_id} for row in removed]
    return gone


class ReferencesStore(StrengthStore):
    async def add_reference(
        self,
        person_id: str,
        *,
        vector: Vector,
        quality: float,
        crop: bytes | None,
        origin: Origin,
        recognizer: str,
        digest: str | None = None,
        pack_id: str | None = None,
        pixels: int | None = None,
        track_id: str | None = None,
        asset_id: str | None = None,
        source: str | None = None,
    ) -> str | None:
        pictures: list[tuple[Path, bytes]] = []
        async with self._db.write() as connection:
            reference_id = await self.add_reference_on(
                connection,
                person_id,
                pictures=pictures,
                vector=vector,
                quality=quality,
                crop=crop,
                origin=origin,
                recognizer=recognizer,
                digest=digest,
                pack_id=pack_id,
                pixels=pixels,
                track_id=track_id,
                asset_id=asset_id,
                source=source,
            )
        await self.write_pictures(pictures)
        return reference_id

    async def write_pictures(self, pictures: Sequence[tuple[Path, bytes]]) -> None:
        if pictures:
            await asyncio.to_thread(_write_pictures, pictures)

    async def add_reference_on(
        self,
        connection: Connection,
        person_id: str,
        *,
        pictures: list[tuple[Path, bytes]],
        vector: Vector,
        quality: float,
        crop: bytes | None,
        origin: Origin,
        recognizer: str,
        digest: str | None = None,
        pack_id: str | None = None,
        pixels: int | None = None,
        track_id: str | None = None,
        asset_id: str | None = None,
        source: str | None = None,
    ) -> str | None:
        if crop is None and digest is None:
            raise ValueError("a reference needs either its picture or the identity of one")
        digest = digest or _digest(crop or b"")
        existing = list(
            await connection.execute_fetchall(
                "SELECT id FROM face_references WHERE person_id = ? AND crop_digest = ?",
                (person_id, digest),
            )
        )
        if existing:
            if track_id is not None:
                await connection.execute(
                    "UPDATE face_references SET track_id = ?, asset_id = ? "
                    "WHERE id = ? AND track_id IS NULL",
                    (track_id, asset_id, str(existing[0]["id"])),
                )
            return None

        reference_id = new_id()
        path = self.crop_path(self.reference_root, reference_id)
        stamp = now_ms()
        await connection.execute(
            "INSERT INTO face_references (id, person_id, crop_path, crop_digest, embedding, "
            "quality, origin, pack_id, recognizer, pixels, track_id, asset_id, source, "
            "created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                reference_id,
                person_id,
                self.relative(self.reference_root, reference_id) if crop is not None else None,
                digest,
                recognize.pack(vector),
                quality,
                origin.value,
                pack_id,
                recognizer,
                pixels,
                track_id,
                asset_id,
                source,
                stamp,
            ),
        )
        if origin is not Origin.SEED:
            await connection.execute(_RETIRE_STARTERS, (stamp, person_id))
        if crop is not None:
            pictures.append((path, crop))
        return reference_id

    async def add_references(
        self,
        person_id: str,
        faces: Sequence[tuple[Vector, float, bytes | None, str | None, int | None]],
        *,
        origin: Origin,
        recognizer: str,
        pack_id: str | None = None,
    ) -> int:
        stamp = now_ms()
        written: list[tuple[Path, bytes]] = []
        added = 0
        async with self._db.write() as connection:
            for vector, quality, crop, digest, pixels in faces:
                if crop is None and digest is None:
                    raise ValueError("a reference needs either a picture or the identity of one")
                identity = digest or _digest(crop or b"")
                held = list(
                    await connection.execute_fetchall(
                        "SELECT id FROM face_references WHERE person_id = ? AND crop_digest = ?",
                        (person_id, identity),
                    )
                )
                if held:
                    continue
                reference_id = new_id()
                path = self.crop_path(self.reference_root, reference_id)
                await connection.execute(
                    "INSERT INTO face_references (id, person_id, crop_path, crop_digest, embedding, "
                    "quality, origin, pack_id, recognizer, pixels, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        reference_id,
                        person_id,
                        self.relative(self.reference_root, reference_id)
                        if crop is not None
                        else None,
                        identity,
                        recognize.pack(vector),
                        quality,
                        origin.value,
                        pack_id,
                        recognizer,
                        pixels,
                        stamp,
                    ),
                )
                if crop is not None:
                    written.append((path, crop))
                added += 1
            if added and origin is not Origin.SEED:
                await connection.execute(_RETIRE_STARTERS, (stamp, person_id))
        if written:
            await asyncio.to_thread(_write_pictures, written)
        return added

    async def references(self, person_id: str | None = None) -> list[Reference]:
        if person_id is None:
            rows = await self._db.fetch_all(
                "SELECT * FROM face_references ORDER BY person_id, id", ()
            )
        else:
            rows = await self._db.fetch_all(
                "SELECT * FROM face_references WHERE person_id = ? ORDER BY id", (person_id,)
            )
        return [_reference(row) for row in rows]

    async def people_with_chosen_references(self, recognizer: str) -> list[str]:
        rows = await self._db.fetch_all(
            _PEOPLE_WITH_CHOSEN_REFERENCES,
            (recognizer,),
        )
        return [str(row["id"]) for row in rows]

    async def reference_tracks(self, track_ids: Sequence[str]) -> set[str]:
        if not track_ids:
            return set()
        sql, values = in_clause(GAVE_A_REFERENCE, track_ids)
        found = {str(row["track_id"]) for row in await self._db.fetch_all(sql, tuple(values))}
        claimed, values = in_clause(
            "SELECT DISTINCT track_id FROM face_references WHERE track_id IN (?*)",
            track_ids,
        )
        found |= {str(row["track_id"]) for row in await self._db.fetch_all(claimed, tuple(values))}
        return found

    async def claim_references_in(self, person_id: str, asset_id: str, track_id: str) -> int:
        async with self._db.write() as connection:
            rows = list(
                await connection.execute_fetchall(
                    "UPDATE face_references SET track_id = ?, asset_id = ? "
                    " WHERE person_id = ? AND asset_id = ? "
                    "   AND (track_id IS NULL "
                    "        OR track_id NOT IN (SELECT id FROM face_tracks WHERE asset_id = ?)) "
                    "RETURNING id",
                    (track_id, asset_id, person_id, asset_id, asset_id),
                )
            )
        return len(rows)

    async def references_without_picture_in(self, asset_id: str) -> list[tuple[str, str, str]]:
        rows = await self._db.fetch_all(
            "SELECT r.id AS id, r.person_id AS person_id, r.track_id AS track_id "
            "FROM face_tracks AS t "
            "CROSS JOIN face_references AS r ON r.person_id = t.person_id AND r.track_id = t.id "
            "WHERE t.asset_id = ? AND r.crop_path IS NULL AND r.pack_id IS NULL ORDER BY r.id",
            (asset_id,),
        )
        return [(str(row["id"]), str(row["person_id"]), str(row["track_id"])) for row in rows]

    async def refill_reference(
        self, reference_id: str, person_id: str, face: StoredFace, crop: bytes, *, recognizer: str
    ) -> bool:
        async with self._db.write() as connection:
            cursor = await connection.execute(
                "UPDATE face_references SET crop_path = ?, crop_digest = ?, embedding = ?, "
                "quality = ?, pixels = ?, recognizer = ? WHERE id = ? AND NOT EXISTS ("
                "SELECT 1 FROM face_references AS o "
                "WHERE o.person_id = ? AND o.crop_digest = ? AND o.id <> ?)",
                (
                    self.relative(self.reference_root, reference_id),
                    _digest(crop),
                    recognize.pack(face.vector),
                    face.quality,
                    face.box.long_side if face.pixels is None else face.pixels,
                    recognizer,
                    reference_id,
                    person_id,
                    _digest(crop),
                    reference_id,
                ),
            )
            filled = bool(cursor.rowcount)
            if filled:
                path = self.crop_path(self.reference_root, reference_id)
                await asyncio.to_thread(_write_pictures, [(path, crop)])
        return filled

    async def given_reference_counts(self, *, recognizer: str) -> dict[str, int]:
        rows = await self._db.fetch_all(
            "SELECT person_id AS person_id, COUNT(*) AS faces FROM face_references "
            "WHERE recognizer = ? AND origin IN (?, ?, ?) GROUP BY person_id",
            (recognizer, *GIVEN_BY_A_PERSON),
        )
        return {str(row["person_id"]): int(row["faces"]) for row in rows}

    async def files_unlearned(self) -> dict[str, set[str]]:
        present = await self._db.fetch_all(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name IN "
            "('workbench_decisions', 'workbench_decision_subjects')",
            (),
        )
        if len(present) < 2:
            return {}
        rows = await self._db.fetch_all(
            "SELECT json_extract(d.payload, '$.person_id') AS person_id, s.subject_id AS asset_id"
            " FROM workbench_decisions d"
            " CROSS JOIN workbench_decision_subjects s ON s.decision_id = d.id"
            " WHERE d.queue = ? AND d.reversed_at IS NOT NULL"
            " AND json_extract(d.payload, '$.act') = ? AND s.kind = 'asset'",
            (IDENTIFIED_QUEUE, LEARNED_FROM),
        )
        files: dict[str, set[str]] = {}
        for row in rows:
            files.setdefault(str(row["person_id"]), set()).add(str(row["asset_id"]))
        return files

    async def recognitions_to_learn(
        self, person_id: str, *, recognizer: str, at_least: float
    ) -> list[tuple[str, str, float]]:
        rows = await self._db.fetch_all(
            "SELECT t.id AS track_id, t.asset_id AS asset_id, t.confidence AS confidence "
            "FROM face_tracks AS t "
            "JOIN face_scans AS s ON s.asset_id = t.asset_id AND s.recognizer = ? "
            "WHERE t.person_id = ? AND t.attribution = ? AND t.confidence >= ? "
            "AND NOT EXISTS (SELECT 1 FROM face_references AS r "
            "                 WHERE r.person_id = t.person_id AND r.asset_id = t.asset_id) "
            "ORDER BY t.confidence DESC, t.id",
            (recognizer, person_id, Attribution.MATCHED.value, at_least),
        )
        chosen: dict[str, tuple[str, str, float]] = {}
        for row in rows:
            asset_id = str(row["asset_id"])
            if asset_id not in chosen:
                chosen[asset_id] = (str(row["track_id"]), asset_id, float(row["confidence"]))
        return list(chosen.values())

    async def add_recognized_references(
        self,
        person_id: str,
        faces: Sequence[tuple[str, str, Vector, float, bytes, int | None]],
        *,
        recognizer: str,
        pacer: PagePacer | None = None,
    ) -> dict[str, str]:
        stamp = now_ms()
        written: list[tuple[Path, bytes]] = []
        made: dict[str, str] = {}
        async with self._db.write() as connection:
            began = time.monotonic()
            room = await self.room_for_picks_on(connection, person_id)
            for track_id, asset_id, vector, quality, crop, pixels in faces:
                if len(made) >= room:
                    break
                identity = _digest(crop)
                held = list(
                    await connection.execute_fetchall(
                        "SELECT id FROM face_references WHERE person_id = ? AND crop_digest = ?",
                        (person_id, identity),
                    )
                )
                if held:
                    continue
                reference_id = new_id()
                await connection.execute(
                    "INSERT INTO face_references (id, person_id, crop_path, crop_digest, embedding, "
                    "quality, origin, recognizer, pixels, track_id, asset_id, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        reference_id,
                        person_id,
                        self.relative(self.reference_root, reference_id),
                        identity,
                        recognize.pack(vector),
                        quality,
                        Origin.RECOGNIZED.value,
                        recognizer,
                        pixels,
                        track_id,
                        asset_id,
                        stamp,
                    ),
                )
                written.append((self.crop_path(self.reference_root, reference_id), crop))
                made[track_id] = reference_id
        if pacer is not None:
            pacer.held((time.monotonic() - began) * 1000)
        if written:
            await asyncio.to_thread(_write_pictures, written)
        return made

    async def unlearn_recognitions(self, person_id: str, asset_ids: Sequence[str]) -> int:
        wanted = list(dict.fromkeys(asset_ids))
        gone = 0
        async with self._db.write() as connection:
            for start in range(0, len(wanted), MAX_PAGE_SIZE):
                sql, values = in_clause(
                    "DELETE FROM face_references WHERE person_id = ? AND origin = ? "
                    "AND asset_id IN (?*) "
                    "AND NOT EXISTS (SELECT 1 FROM face_tracks AS t "
                    "                 WHERE t.id = face_references.track_id "
                    "                   AND t.person_id = face_references.person_id "
                    "                   AND t.attribution IN (?, ?)) "
                    "RETURNING id",
                    wanted[start : start + MAX_PAGE_SIZE],
                )
                rows = list(
                    await connection.execute_fetchall(
                        sql,
                        (
                            person_id,
                            Origin.RECOGNIZED.value,
                            *values,
                            Attribution.MATCHED.value,
                            Attribution.CONFIRMED.value,
                        ),
                    )
                )
                gone += len(rows)
        return gone

    async def reference_count(self, person_id: str, *, viewer: Viewer | None = None) -> int:
        among = None if viewer is None else await ranked_among(self._db, viewer)
        row = await (
            self._db.fetch_one(
                "SELECT COUNT(*) AS n FROM face_references WHERE person_id = ? AND origin != 'seed'",
                (person_id,),
            )
            if among is None
            else self._db.fetch_one(_REFERENCES_SEEN, {**among, "person": person_id})
        )
        return 0 if row is None else int(row["n"])

    async def own_reference_ids(self, person_id: str) -> list[str]:
        rows = await self._db.fetch_all(
            "SELECT id FROM face_references WHERE person_id = ? AND origin != 'seed' ORDER BY id",
            (person_id,),
        )
        return [str(row["id"]) for row in rows]

    async def pictures_in_use(self, person_id: str) -> int:
        row = await self._db.fetch_one(
            "SELECT COUNT(*) AS n FROM face_references "
            "WHERE person_id = ? AND (origin != 'seed' OR retired_at IS NULL)",
            (person_id,),
        )
        return 0 if row is None else int(row["n"])

    async def questions_sift_asked(self, person_id: str) -> list[tuple[str, str, float | None]]:
        rows = await self._db.fetch_all(
            "SELECT id, asset_id, confidence FROM face_tracks "
            "WHERE person_id = ? AND attribution = ? "
            "AND COALESCE(asked_by, CASE WHEN confidence IS NULL THEN 'group' ELSE 'match' END) = ? "
            "ORDER BY id",
            (person_id, Attribution.SUGGESTED.value, AskedBy.MATCH.value),
        )
        return [
            (
                str(row["id"]),
                str(row["asset_id"]),
                None if row["confidence"] is None else float(row["confidence"]),
            )
            for row in rows
        ]

    async def standing_recognitions(self, person_id: str, since: str) -> list[tuple[str, str]]:
        present = await self._db.fetch_all(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name IN "
            "('workbench_decisions', 'workbench_decision_subjects')",
            (),
        )
        if len(present) < 2:
            return []
        rows = await self._db.fetch_all(
            "SELECT d.id AS id, d.payload AS payload FROM workbench_decision_subjects AS s "
            "CROSS JOIN workbench_decisions AS d ON d.id = s.decision_id "
            "WHERE s.kind = 'person' AND s.subject_id = ? AND d.queue = ? "
            "AND d.user_id IS NULL AND d.reversed_at IS NULL "
            "AND d.decided_at >= COALESCE("
            "  (SELECT n.decided_at FROM workbench_decisions AS n WHERE n.id = ?), 0) "
            "ORDER BY d.decided_at, d.id",
            (person_id, IDENTIFIED_QUEUE, since),
        )
        return [(str(row["id"]), str(row["payload"])) for row in rows]

    async def starters_of(self, person_id: str) -> tuple[int, int, tuple[str, ...]]:
        rows = await self._db.fetch_all(
            "SELECT retired_at IS NULL AS in_use, COUNT(*) AS n, "
            "GROUP_CONCAT(DISTINCT COALESCE(source, '')) AS sources "
            "FROM face_references WHERE person_id = ? AND origin = 'seed' GROUP BY in_use",
            (person_id,),
        )
        in_use = sum(int(row["n"]) for row in rows if int(row["in_use"]))
        retired = sum(int(row["n"]) for row in rows if not int(row["in_use"]))
        sources = sorted(
            {one for row in rows for one in str(row["sources"] or "").split(",") if one}
        )
        return in_use, retired, tuple(sources)

    async def starter_boxes(self, person_ids: Sequence[str]) -> dict[str, tuple[str, ...]]:
        wanted = list(dict.fromkeys(person_ids))
        boxes: dict[str, set[str]] = {}
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            sql, values = in_clause(
                "SELECT DISTINCT person_id, source FROM face_references "
                "WHERE origin = 'seed' AND retired_at IS NULL AND source IS NOT NULL "
                "AND source != '' AND person_id IN (?*)",
                wanted[start : start + MAX_PAGE_SIZE],
            )
            for row in await self._db.fetch_all(sql, tuple(values)):
                boxes.setdefault(str(row["person_id"]), set()).add(str(row["source"]))
        return {person_id: tuple(sorted(names)) for person_id, names in boxes.items()}

    async def retire_starters(self, reference_ids: Sequence[str]) -> int:
        wanted = list(dict.fromkeys(reference_ids))
        retired = 0
        stamp = now_ms()
        async with self._db.write() as connection:
            for start in range(0, len(wanted), MAX_PAGE_SIZE):
                sql, values = in_clause(
                    "UPDATE face_references SET retired_at = ? WHERE id IN (?*) "
                    "AND origin = 'seed' AND retired_at IS NULL RETURNING id",
                    wanted[start : start + MAX_PAGE_SIZE],
                )
                rows = list(await connection.execute_fetchall(sql, (stamp, *values)))
                retired += len(rows)
        return retired

    async def starters_in_use(self, person_id: str) -> list[str]:
        rows = await self._db.fetch_all(
            "SELECT id FROM face_references "
            "WHERE person_id = ? AND origin = 'seed' AND retired_at IS NULL ORDER BY id",
            (person_id,),
        )
        return [str(row["id"]) for row in rows]

    async def bring_back_starters(self, person_id: str, reference_ids: Sequence[str]) -> int:
        wanted = list(dict.fromkeys(reference_ids))
        back = 0
        async with self._db.write() as connection:
            for start in range(0, len(wanted), MAX_PAGE_SIZE):
                sql, values = in_clause(
                    "UPDATE face_references SET retired_at = NULL WHERE person_id = ? "
                    "AND origin = 'seed' AND retired_at IS NOT NULL AND id IN (?*) "
                    "AND NOT EXISTS (SELECT 1 FROM face_references AS own "
                    "WHERE own.person_id = ? AND own.origin != 'seed') RETURNING id",
                    wanted[start : start + MAX_PAGE_SIZE],
                )
                rows = list(await connection.execute_fetchall(sql, (person_id, *values, person_id)))
                back += len(rows)
        return back

    async def without_references(self, person_ids: Sequence[str]) -> list[str]:
        wanted = list(dict.fromkeys(person_ids))
        if not wanted:
            return []
        held: set[str] = set()
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            sql, values = in_clause(
                "SELECT DISTINCT person_id FROM face_references WHERE person_id IN (?*)",
                wanted[start : start + MAX_PAGE_SIZE],
            )
            held |= {str(row["person_id"]) for row in await self._db.fetch_all(sql, tuple(values))}
        return [person_id for person_id in wanted if person_id not in held]

    async def starters_refused(self, person_ids: Sequence[str], *, recognizer: str) -> set[str]:
        wanted = list(dict.fromkeys(person_ids))
        refused: set[str] = set()
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            sql, values = in_clause(
                "SELECT person_id FROM face_starter_refusals "
                "WHERE recognizer = ? AND person_id IN (?*)",
                wanted[start : start + MAX_PAGE_SIZE],
            )
            rows = await self._db.fetch_all(sql, (recognizer, *values))
            refused |= {str(row["person_id"]) for row in rows}
        return refused

    async def remember_starters_refused(
        self, person_id: str, *, recognizer: str, pictures: int
    ) -> None:
        async with self._db.write() as connection:
            await connection.execute(
                "INSERT INTO face_starter_refusals (person_id, recognizer, pictures, refused_at) "
                "VALUES (?, ?, ?, ?) ON CONFLICT(person_id) DO UPDATE SET "
                "recognizer = excluded.recognizer, pictures = excluded.pictures, "
                "refused_at = excluded.refused_at",
                (person_id, recognizer, pictures, now_ms()),
            )

    async def forget_starters_refused(self, person_id: str) -> None:
        async with self._db.write() as connection:
            await connection.execute(
                "DELETE FROM face_starter_refusals WHERE person_id = ?", (person_id,)
            )

    async def remove_references_from_track(
        self, person_id: str, track_id: str, *, kept: list[dict[str, object]] | None = None
    ) -> int:
        digests = (await self.picture_digests([track_id])).get(track_id, [])
        async with self._db.write() as connection:
            return await drop_references_on(connection, person_id, track_id, digests, kept)

    async def picture_digests(self, track_ids: Sequence[str]) -> dict[str, list[str]]:
        rows = await self._db.fetch_all(
            "SELECT track_id, crop_path FROM face_detections"
            " WHERE track_id IN (SELECT value FROM json_each(?))",
            (json.dumps(list(dict.fromkeys(track_ids))),),
        )
        paths: dict[str, list[str]] = {}
        for row in rows:
            paths.setdefault(str(row["track_id"]), []).append(str(row["crop_path"] or ""))

        def read() -> dict[str, list[str]]:
            return {
                track_id: [_digest(one) for one in _read_pictures(self._resolve_all(held))]
                for track_id, held in paths.items()
            }

        return await asyncio.to_thread(read)

    async def put_references_back_on(
        self,
        connection: Connection,
        person_id: str,
        kept: Sequence[Mapping[str, object]],
        faces: Mapping[str, str],
    ) -> int:
        rows: list[Mapping[str, object]] = []
        for one in kept:
            row, face = one.get("row"), str(one.get("face"))
            if face not in faces or not isinstance(row, dict):
                continue
            rows.append({**row, "track_id": faces[face]} if row.get("track_id") == face else row)
        back = await put_back_references_on(connection, rows)
        if back:
            await connection.execute(_STARTERS_STAND_DOWN, (now_ms(), person_id, person_id))
        return back

    async def remove_references_by_id(self, person_id: str, reference_ids: Sequence[str]) -> int:
        wanted = list(dict.fromkeys(reference_ids))
        gone = 0
        async with self._db.write() as connection:
            for start in range(0, len(wanted), MAX_PAGE_SIZE):
                sql, values = in_clause(
                    "DELETE FROM face_references WHERE person_id = ? AND id IN (?*) RETURNING id",
                    wanted[start : start + MAX_PAGE_SIZE],
                )
                rows = list(await connection.execute_fetchall(sql, (person_id, *values)))
                gone += len(rows)
        return gone
