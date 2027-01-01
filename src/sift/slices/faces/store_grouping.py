# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time
from collections.abc import Sequence

from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce
from sift.kernel.db import Connection, in_clause
from sift.kernel.ids import new_id
from sift.slices.faces import recognize, tracking
from sift.slices.faces.models import (
    Vector,
)
from sift.slices.faces.store_pictures import (
    PicturesStore,
)
from sift.slices.faces.store_records import (
    _STAMP_PILE,
    now_ms,
)

_DROP_BLOCK_SECONDS = 0.05
_FACES_PER_STEP = 200
_FACES_PER_WRITE = 400

_SIZES_PER_WRITE = 2000

_EMPTIED_PILES = (
    "SELECT id FROM face_piles WHERE id NOT IN "
    "(SELECT DISTINCT pile_id FROM face_tracks WHERE pile_id IS NOT NULL "
    "AND person_id IS NULL) "
    "AND NOT (by_hand = 1 AND EXISTS ("
    "SELECT 1 FROM face_tracks AS held WHERE held.pile_id = face_piles.id))"
)
_UNCLAIMED_ON = "SELECT 1 FROM face_tracks WHERE pile_id = ? AND person_id IS NULL LIMIT 1"
_TAKE_OFF = (
    "UPDATE face_tracks SET pile_id = NULL "
    "WHERE id IN (SELECT id FROM face_tracks WHERE pile_id = ? LIMIT ?)"
)
_DROP_PILE = "DELETE FROM face_piles WHERE id = ? RETURNING id"

_SIZES_WINDOW_END = (
    "SELECT MAX(id) AS last FROM (SELECT id FROM face_piles WHERE id > ? ORDER BY id LIMIT ?)"
)
_CORRECT_SIZES = (
    "UPDATE face_piles SET size = "
    "(SELECT COUNT(*) FROM face_tracks "
    "  WHERE pile_id = face_piles.id AND person_id IS NULL) "
    "WHERE id > ? AND id <= ? AND size <> "
    "(SELECT COUNT(*) FROM face_tracks "
    "  WHERE pile_id = face_piles.id AND person_id IS NULL)"
)


async def remember_confirmation_on(connection: Connection, track_id: str, person_id: str) -> None:
    rows = list(
        await connection.execute_fetchall(
            "SELECT t.asset_id AS asset_id, d.embedding AS embedding FROM face_tracks AS t "
            "JOIN face_detections AS d ON d.track_id = t.id "
            "WHERE t.id = ? ORDER BY d.quality DESC, d.id LIMIT 1",
            (track_id,),
        )
    )
    if not rows:
        return
    asset_id = str(rows[0]["asset_id"])
    await connection.execute(
        "DELETE FROM face_confirmations WHERE asset_id = ? AND person_id = ? AND embedding = ?",
        (asset_id, person_id, bytes(rows[0]["embedding"])),
    )
    await connection.execute(
        "INSERT INTO face_confirmations "
        "(id, asset_id, person_id, embedding, recognizer, created_at) "
        "VALUES (?, ?, ?, ?, "
        "(SELECT s.recognizer FROM face_scans AS s WHERE s.asset_id = ?), ?)",
        (new_id(), asset_id, person_id, bytes(rows[0]["embedding"]), asset_id, now_ms()),
    )


async def forget_confirmation_on(connection: Connection, track_id: str, person_id: str) -> int:
    rows = list(
        await connection.execute_fetchall(
            "SELECT t.asset_id AS asset_id, d.embedding AS embedding FROM face_tracks AS t "
            "JOIN face_detections AS d ON d.track_id = t.id "
            "WHERE t.id = ? ORDER BY d.quality DESC, d.id LIMIT 1",
            (track_id,),
        )
    )
    if not rows:
        return 0
    gone = list(
        await connection.execute_fetchall(
            "DELETE FROM face_confirmations WHERE asset_id = ? AND person_id = ? "
            "AND embedding = ? RETURNING id",
            (str(rows[0]["asset_id"]), person_id, bytes(rows[0]["embedding"])),
        )
    )
    return len(gone)


class ByHandStore(PicturesStore):
    async def set_aside(self, track_ids: Sequence[str]) -> str | None:
        if not track_ids:
            return None
        stamp = now_ms()
        pile_id = new_id()
        async with self._db.write() as connection:
            rows = list(
                await connection.execute_fetchall(
                    *in_clause(
                        "SELECT d.embedding AS embedding FROM face_tracks AS t "
                        "JOIN face_detections AS d ON d.track_id = t.id WHERE t.id IN (?*)",
                        list(track_ids),
                    )
                )
            )
            if not rows:
                return None
            middle = tracking.centroid([recognize.unpack(bytes(row["embedding"])) for row in rows])
            await connection.execute(
                "INSERT INTO face_piles (id, status, centroid, size, created_at, updated_at) "
                "VALUES (?, 'ignored', ?, ?, ?, ?)",
                (pile_id, recognize.pack(middle), len(track_ids), stamp, stamp),
            )
            sql, params = in_clause(
                "UPDATE face_tracks SET pile_id = ? WHERE id IN (?*)", list(track_ids)
            )
            await connection.execute(sql, (pile_id, *params))
            await connection.execute(_STAMP_PILE, (pile_id,))
            announce(EVERY_ADMIN, About.LIBRARY)
        return pile_id

    async def remember_ignored(self, pile_id: str) -> int:
        stamp = now_ms()
        async with self._db.write() as connection:
            rows = list(
                await connection.execute_fetchall(
                    "SELECT t.id AS track_id, t.asset_id AS asset_id, d.embedding AS embedding "
                    "FROM face_tracks AS t JOIN face_detections AS d ON d.track_id = t.id "
                    "WHERE t.pile_id = ? ORDER BY t.id, d.quality DESC, d.id",
                    (pile_id,),
                )
            )
            centroid = await connection.execute_fetchall(
                "SELECT centroid FROM face_piles WHERE id = ?", (pile_id,)
            )
            middle = list(centroid)
            if not rows or not middle:
                return 0
            await connection.execute("DELETE FROM face_ignored WHERE pile_id = ?", (pile_id,))
            seen: set[str] = set()
            written = 0
            for row in rows:
                track_id = str(row["track_id"])
                if track_id in seen:
                    continue
                seen.add(track_id)
                await connection.execute(
                    "INSERT INTO face_ignored (id, asset_id, pile_id, embedding, centroid, "
                    "recognizer, created_at) VALUES (?, ?, ?, ?, ?, "
                    "(SELECT s.recognizer FROM face_scans AS s WHERE s.asset_id = ?), ?)",
                    (
                        new_id(),
                        str(row["asset_id"]),
                        pile_id,
                        bytes(row["embedding"]),
                        bytes(middle[0]["centroid"]),
                        str(row["asset_id"]),
                        stamp,
                    ),
                )
                written += 1
        return written

    async def move_tracks(self, track_ids: Sequence[str], pile_id: str | None) -> str | None:
        if not track_ids:
            return None
        stamp = now_ms()
        async with self._db.write() as connection:
            target = pile_id
            if target is None:
                target = new_id()
                sql, params = in_clause(
                    "SELECT d.embedding AS embedding FROM face_detections AS d "
                    "WHERE d.track_id IN (?*)",
                    list(track_ids),
                )
                rows = list(await connection.execute_fetchall(sql, tuple(params)))
                if not rows:
                    return None
                middle = tracking.centroid(
                    [recognize.unpack(bytes(row["embedding"])) for row in rows]
                )
                await connection.execute(
                    "INSERT INTO face_piles (id, status, centroid, size, by_hand, created_at, "
                    "updated_at) VALUES (?, 'open', ?, ?, 1, ?, ?)",
                    (target, recognize.pack(middle), len(track_ids), stamp, stamp),
                )
            else:
                changed = await connection.execute(
                    "UPDATE face_piles SET by_hand = 1, updated_at = ? WHERE id = ?",
                    (stamp, target),
                )
                if changed.rowcount == 0:
                    return None
            sql, params = in_clause(
                "UPDATE face_tracks SET pile_id = ? WHERE id IN (?*)", list(track_ids)
            )
            await connection.execute(sql, (target, *params))
            await connection.execute(
                "UPDATE face_piles SET size = "
                "(SELECT COUNT(*) FROM face_tracks WHERE pile_id = ?) WHERE id = ?",
                (target, target),
            )
            await connection.execute(_STAMP_PILE, (target,))
            announce(EVERY_ADMIN, About.LIBRARY)
        return target

    async def remember_grouping(self, pile_id: str) -> int:
        stamp = now_ms()
        async with self._db.write() as connection:
            rows = list(
                await connection.execute_fetchall(
                    "SELECT t.id AS track_id, t.asset_id AS asset_id, d.embedding AS embedding "
                    "FROM face_tracks AS t JOIN face_detections AS d ON d.track_id = t.id "
                    "WHERE t.pile_id = ? ORDER BY t.id, d.quality DESC, d.id",
                    (pile_id,),
                )
            )
            centroid = list(
                await connection.execute_fetchall(
                    "SELECT centroid FROM face_piles WHERE id = ?", (pile_id,)
                )
            )
            if not rows or not centroid:
                return 0
            await connection.execute("DELETE FROM face_grouping WHERE pile_id = ?", (pile_id,))
            seen: set[str] = set()
            written = 0
            for row in rows:
                track_id = str(row["track_id"])
                if track_id in seen:
                    continue
                seen.add(track_id)
                await connection.execute(
                    "INSERT INTO face_grouping (id, asset_id, pile_id, embedding, centroid, "
                    "recognizer, created_at) VALUES (?, ?, ?, ?, ?, "
                    "(SELECT s.recognizer FROM face_scans AS s WHERE s.asset_id = ?), ?)",
                    (
                        new_id(),
                        str(row["asset_id"]),
                        pile_id,
                        bytes(row["embedding"]),
                        bytes(centroid[0]["centroid"]),
                        str(row["asset_id"]),
                        stamp,
                    ),
                )
                written += 1
        return written

    async def forget_grouping(self, track_ids: Sequence[str]) -> int:
        if not track_ids:
            return 0
        async with self._db.write() as connection:
            sql, params = in_clause(
                "SELECT DISTINCT d.embedding AS embedding, t.asset_id AS asset_id "
                "FROM face_tracks AS t JOIN face_detections AS d ON d.track_id = t.id "
                "WHERE t.id IN (?*)",
                list(track_ids),
            )
            rows = list(await connection.execute_fetchall(sql, tuple(params)))
            gone = 0
            for row in rows:
                removed = list(
                    await connection.execute_fetchall(
                        "DELETE FROM face_grouping WHERE asset_id = ? AND embedding = ? "
                        "RETURNING id",
                        (str(row["asset_id"]), bytes(row["embedding"])),
                    )
                )
                gone += len(removed)
        return gone

    async def grouped_for(self, asset_id: str) -> list[tuple[str, Vector, bytes]]:
        rows = await self._db.fetch_all(
            "SELECT pile_id, embedding, centroid FROM face_grouping "
            "WHERE asset_id = ? AND recognizer = (SELECT s.recognizer FROM face_scans AS s WHERE s.asset_id = ?)",
            (asset_id, asset_id),
        )
        return [
            (str(row["pile_id"]), recognize.unpack(bytes(row["embedding"])), bytes(row["centroid"]))
            for row in rows
        ]

    async def group_again(self, pile_id: str, track_ids: Sequence[str], centroid: bytes) -> None:
        if not track_ids:
            return
        stamp = now_ms()
        async with self._db.write() as connection:
            await connection.execute(
                "INSERT INTO face_piles (id, status, centroid, size, by_hand, created_at, "
                "updated_at) VALUES (?, 'open', ?, ?, 1, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET by_hand = 1, updated_at = excluded.updated_at",
                (pile_id, centroid, len(track_ids), stamp, stamp),
            )
            sql, params = in_clause(
                "UPDATE face_tracks SET pile_id = ? WHERE id IN (?*)", list(track_ids)
            )
            await connection.execute(sql, (pile_id, *params))
            await connection.execute(
                "UPDATE face_piles SET size = "
                "(SELECT COUNT(*) FROM face_tracks WHERE pile_id = ?) WHERE id = ?",
                (pile_id, pile_id),
            )
            await connection.execute(_STAMP_PILE, (pile_id,))

    async def by_hand_track_ids(self) -> set[str]:
        rows = await self._db.sweep_all(
            "SELECT t.id AS id FROM face_tracks AS t JOIN face_piles AS p ON p.id = t.pile_id "
            "WHERE p.by_hand = 1",
            (),
            what="groups made by hand",
        )
        return {str(row["id"]) for row in rows}

    async def forget_ignored(self, pile_id: str) -> int:
        async with self._db.write() as connection:
            rows = list(
                await connection.execute_fetchall(
                    "DELETE FROM face_ignored WHERE pile_id = ? RETURNING id", (pile_id,)
                )
            )
        return len(rows)

    async def remember_confirmation(self, track_id: str, person_id: str) -> None:
        async with self._db.write() as connection:
            await remember_confirmation_on(connection, track_id, person_id)

    async def forget_confirmation(self, track_id: str, person_id: str) -> int:
        async with self._db.write() as connection:
            return await forget_confirmation_on(connection, track_id, person_id)

    async def confirmations_for(self, asset_id: str) -> list[tuple[str, Vector]]:
        rows = await self._db.fetch_all(
            "SELECT person_id, embedding FROM face_confirmations "
            "WHERE asset_id = ? AND recognizer = (SELECT s.recognizer FROM face_scans AS s WHERE s.asset_id = ?)",
            (asset_id, asset_id),
        )
        return [(str(row["person_id"]), recognize.unpack(bytes(row["embedding"]))) for row in rows]

    async def ignored_for(self, asset_id: str) -> list[tuple[str, Vector, bytes]]:
        rows = await self._db.fetch_all(
            "SELECT pile_id, embedding, centroid FROM face_ignored "
            "WHERE asset_id = ? AND recognizer = (SELECT s.recognizer FROM face_scans AS s WHERE s.asset_id = ?)",
            (asset_id, asset_id),
        )
        return [
            (str(row["pile_id"]), recognize.unpack(bytes(row["embedding"])), bytes(row["centroid"]))
            for row in rows
        ]

    async def set_aside_again(
        self, pile_id: str, track_ids: Sequence[str], centroid: bytes
    ) -> None:
        if not track_ids:
            return
        stamp = now_ms()
        async with self._db.write() as connection:
            await connection.execute(
                "INSERT INTO face_piles (id, status, centroid, size, created_at, updated_at) "
                "VALUES (?, 'ignored', ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET status = 'ignored', updated_at = excluded.updated_at",
                (pile_id, centroid, len(track_ids), stamp, stamp),
            )
            sql, params = in_clause(
                "UPDATE face_tracks SET pile_id = ? WHERE id IN (?*)", list(track_ids)
            )
            await connection.execute(sql, (pile_id, *params))
            await connection.execute(
                "UPDATE face_piles SET size = "
                "(SELECT COUNT(*) FROM face_tracks WHERE pile_id = ?) WHERE id = ?",
                (pile_id, pile_id),
            )
            await connection.execute(_STAMP_PILE, (pile_id,))

    async def drop_empty_piles(self) -> int:
        emptied = await self._db.sweep_all(_EMPTIED_PILES, what="groups left empty")
        waiting = [str(row["id"]) for row in emptied]
        dropped = 0
        while waiting:
            async with self._db.write() as connection:
                began, moved = time.monotonic(), 0
                while (
                    waiting
                    and moved < _FACES_PER_WRITE
                    and time.monotonic() - began < _DROP_BLOCK_SECONDS
                ):
                    pile_id = waiting[0]
                    if await connection.execute_fetchall(_UNCLAIMED_ON, (pile_id,)):
                        waiting.pop(0)
                        continue
                    taken = await connection.execute(_TAKE_OFF, (pile_id, _FACES_PER_STEP))
                    if taken.rowcount > 0:
                        moved += taken.rowcount
                        continue
                    dropped += len(list(await connection.execute_fetchall(_DROP_PILE, (pile_id,))))
                    waiting.pop(0)
        after = ""
        while True:
            async with self._db.write() as connection:
                rows = list(
                    await connection.execute_fetchall(_SIZES_WINDOW_END, (after, _SIZES_PER_WRITE))
                )
                last = rows[0]["last"] if rows else None
                if last is None:
                    break
                await connection.execute(_CORRECT_SIZES, (after, last))
            after = str(last)
        return dropped
