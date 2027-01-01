# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from pathlib import Path

from sift.kernel.access import (
    ObjectType,
    bump_stamps_for_object,
    clear_refusal_on,
    refuse_person_on,
)
from sift.kernel.audience import EVERY_ADMIN, NOBODY
from sift.kernel.changes import About, announce
from sift.kernel.db import Connection, Row, in_clause
from sift.kernel.db_writer import PRESS_HOLD_TARGET_MS, PRESS_MOST_PAGE, PagePacer, timed_writes
from sift.kernel.ids import new_id
from sift.slices.faces import recognize
from sift.slices.faces.models import (
    Vector,
)
from sift.slices.faces.schema_kept import FILED_BY_A_PASS
from sift.slices.faces.store_pictures import (
    _remove_pictures,
)
from sift.slices.faces.store_records import (
    _NAMES_THE_FILE,
    _PILES_PER_READ,
    _RETIRE_STARTERS,
    FiledOff,
    now_ms,
)
from sift.slices.faces.store_tracks import TracksStore

FILED_FIRST = 100

OnPage = Callable[[Connection, Sequence[FiledOff], Sequence[FiledOff]], Awaitable[None]]

_REJECTIONS_OF = (
    "SELECT r.track_id AS track_id, r.person_id AS person_id FROM json_each(?) AS t"
    " CROSS JOIN face_rejections AS r ON r.track_id = t.value"
)


async def forget_rejection_on(connection: Connection, track_id: str, person_id: str) -> None:
    await connection.execute(
        "DELETE FROM face_rejected WHERE +person_id = ? "
        "AND asset_id = (SELECT asset_id FROM face_tracks WHERE id = ?) "
        "AND embedding IN (SELECT embedding FROM face_detections WHERE track_id = ?)",
        (person_id, track_id, track_id),
    )
    await connection.execute(
        "DELETE FROM face_rejections WHERE track_id = ? AND person_id = ?",
        (track_id, person_id),
    )


async def reject_on(connection: Connection, track_id: str, person_id: str, when: int) -> bool:
    written = list(
        await connection.execute_fetchall(
            "INSERT INTO face_rejections (track_id, person_id, created_at) "
            "VALUES (?, ?, ?) ON CONFLICT(track_id, person_id) DO NOTHING RETURNING track_id",
            (track_id, person_id, when),
        )
    )
    if written:
        faces = list(
            await connection.execute_fetchall(
                "SELECT t.asset_id AS asset_id, d.embedding AS embedding "
                "FROM face_tracks AS t JOIN face_detections AS d ON d.track_id = t.id "
                "WHERE t.id = ? ORDER BY d.quality DESC, d.id LIMIT 1",
                (track_id,),
            )
        )
        if faces:
            asset_id = str(faces[0]["asset_id"])
            await connection.execute(
                "INSERT INTO face_rejected "
                "(id, asset_id, person_id, embedding, recognizer, created_at) "
                "VALUES (?, ?, ?, ?, "
                "(SELECT s.recognizer FROM face_scans AS s WHERE s.asset_id = ?), ?)",
                (new_id(), asset_id, person_id, bytes(faces[0]["embedding"]), asset_id, when),
            )
    await connection.execute(
        "UPDATE face_tracks SET person_id = NULL, confidence = NULL, attribution = NULL, "
        "named_by = NULL WHERE id = ? AND person_id = ?",
        (track_id, person_id),
    )
    if written:
        await connection.execute(_RETIRE_STARTERS, (when, person_id))
    return bool(written)


class RemovalsStore(TracksStore):
    FILED_BY_A_PASS = FILED_BY_A_PASS

    async def take_filed_off(
        self,
        person_id: str,
        asset_ids: Sequence[str],
        taken: list[FiledOff] | None = None,
        *,
        receipt: OnPage,
        now: int | None = None,
    ) -> list[FiledOff]:
        wanted = list(dict.fromkeys(asset_ids))
        taken = [] if taken is None else taken
        now = int(time.time()) if now is None else now
        pacer = PagePacer(FILED_FIRST, most=PRESS_MOST_PAGE, target_ms=PRESS_HOLD_TARGET_MS)
        done = 0
        while done < len(wanted):
            if done:
                await asyncio.sleep(pacer.pause)
            page = wanted[done : done + pacer.size]
            done += len(page)
            with timed_writes() as held:
                taken += await self._take_page_off(
                    person_id, page, now, receipt=receipt, before=taken
                )
            pacer.held(held.ms)
        return taken

    async def _take_page_off(
        self,
        person_id: str,
        page: Sequence[str],
        now: int,
        *,
        receipt: OnPage,
        before: Sequence[FiledOff],
    ) -> list[FiledOff]:
        taken: list[FiledOff] = []
        async with self._db.write() as connection:
            for start in range(0, len(page), _PILES_PER_READ):
                sql, listed = in_clause(
                    "SELECT asset_id, source, decided_at, box_id FROM asset_people "
                    "WHERE person_id = ? AND asset_id IN (?*) ORDER BY asset_id",
                    page[start : start + _PILES_PER_READ],
                )
                rows = await connection.execute_fetchall(sql, (person_id, *listed))
                for row in rows:
                    source = row["source"]
                    if source not in self.FILED_BY_A_PASS:
                        continue
                    asset_id = str(row["asset_id"])
                    await connection.execute(
                        "DELETE FROM asset_people WHERE asset_id = ? AND person_id = ?",
                        (asset_id, person_id),
                    )
                    await refuse_person_on(
                        connection, asset_id=asset_id, person_id=person_id, now=now
                    )
                    decided = row["decided_at"]
                    box = row["box_id"]
                    taken.append(
                        FiledOff(
                            asset_id=asset_id,
                            source=str(source),
                            decided_at=None if decided is None else int(decided),
                            box_id=None if box is None else str(box),
                        )
                    )
            if taken:
                told = await bump_stamps_for_object(connection, ObjectType.PERSON, person_id)
                announce(told | EVERY_ADMIN, About.LIBRARY)
                await receipt(connection, [*before, *taken], taken)
        return taken

    async def put_filed_back(self, person_id: str, rows: Sequence[FiledOff]) -> list[str]:
        back: list[str] = []
        pacer = PagePacer(FILED_FIRST, most=PRESS_MOST_PAGE, target_ms=PRESS_HOLD_TARGET_MS)
        done = 0
        while done < len(rows):
            if done:
                await asyncio.sleep(pacer.pause)
            page = rows[done : done + pacer.size]
            done += len(page)
            with timed_writes() as held:
                back += await self._put_page_back(person_id, page)
            pacer.held(held.ms)
        return back

    async def _put_page_back(self, person_id: str, page: Sequence[FiledOff]) -> list[str]:
        back: list[str] = []
        async with self._db.write() as connection:
            for row in page:
                cursor = await connection.execute(
                    "INSERT INTO asset_people (asset_id, person_id, source, decided_at, box_id) "
                    "SELECT ?, ?, ?, ?, ? WHERE EXISTS (SELECT 1 FROM assets WHERE id = ?) "  # nosemgrep: sift-no-asset-sql-outside-kernel
                    "ON CONFLICT(asset_id, person_id) DO NOTHING",
                    (
                        row.asset_id,
                        person_id,
                        row.source,
                        row.decided_at,
                        row.box_id,
                        row.asset_id,
                    ),
                )
                await clear_refusal_on(connection, asset_id=row.asset_id, person_id=person_id)
                if cursor.rowcount > 0:
                    back.append(row.asset_id)
            if back:
                told = await bump_stamps_for_object(connection, ObjectType.PERSON, person_id)
                announce(told | EVERY_ADMIN, About.LIBRARY)
        return back

    async def remove_faces(self, track_ids: Sequence[str]) -> int:
        wanted = list(dict.fromkeys(track_ids))
        stamp = now_ms()
        pictures: list[Path] = []
        removed = done = 0
        pacer = PagePacer(FILED_FIRST, most=PRESS_MOST_PAGE, target_ms=PRESS_HOLD_TARGET_MS)
        try:
            while done < len(wanted):
                if done:
                    await asyncio.sleep(pacer.pause)
                page = wanted[done : done + pacer.size]
                done += len(page)
                with timed_writes() as held:
                    went, theirs = await self._remove_page(page, stamp)
                removed += went
                pictures += theirs
                pacer.held(held.ms)
        finally:
            await asyncio.to_thread(_remove_pictures, pictures)
        return removed

    async def _remove_page(self, track_ids: list[str], stamp: int) -> tuple[int, list[Path]]:
        pictures: list[Path] = []
        async with self._db.write() as connection:
            sql, params = in_clause(
                "SELECT t.id AS track_id, t.asset_id AS asset_id, d.embedding AS embedding, "
                "d.quality AS quality, d.pixels AS pixels, d.sharpness AS sharpness, "
                "d.frontality AS frontality, d.crop_path AS crop_path, "
                "COALESCE(s.recognizer, '') AS recognizer "
                "FROM face_tracks AS t JOIN face_detections AS d ON d.track_id = t.id "
                "LEFT JOIN face_scans AS s ON s.asset_id = t.asset_id "
                "WHERE t.id IN (?*) ORDER BY t.id, d.quality DESC, d.id",
                track_ids,
            )
            rows = list(await connection.execute_fetchall(sql, params))

            seen: set[str] = set()
            stored: list[str] = []
            for row in rows:
                track_id = str(row["track_id"])
                stored.append(str(row["crop_path"]))
                pictures.append(self.cover_path(track_id))
                if track_id in seen:
                    continue
                seen.add(track_id)
                await connection.execute(
                    "INSERT INTO face_removals (id, asset_id, embedding, recognizer, quality, "
                    "pixels, sharpness, frontality, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        new_id(),
                        str(row["asset_id"]),
                        bytes(row["embedding"]),
                        str(row["recognizer"]),
                        row["quality"],
                        row["pixels"],
                        row["sharpness"],
                        row["frontality"],
                        stamp,
                    ),
                )

            pictures.extend(await asyncio.to_thread(self._resolve_all, stored))

            gone, params = in_clause("DELETE FROM face_tracks WHERE id IN (?*)", track_ids)
            cursor = await connection.execute(gone, params)
            announce(EVERY_ADMIN, About.LIBRARY)
        return max(cursor.rowcount, 0), pictures

    async def assets_of(self, track_ids: Sequence[str]) -> list[str]:
        if not track_ids:
            return []
        sql, params = in_clause(
            "SELECT DISTINCT asset_id FROM face_tracks WHERE id IN (?*)", list(track_ids)
        )
        rows = await self._db.fetch_all(sql, params)
        return [str(row["asset_id"]) for row in rows]

    async def removals_for(self, asset_id: str, recognizer: str) -> list[Vector]:
        rows = await self._db.fetch_all(
            "SELECT embedding FROM face_removals WHERE asset_id = ? AND recognizer = ?",
            (asset_id, recognizer),
        )
        return [recognize.unpack(bytes(row["embedding"])) for row in rows]

    async def removal_measurements(
        self,
    ) -> list[tuple[float, int | None, float | None, float | None]]:
        rows = await self._db.fetch_all(
            "SELECT quality, pixels, sharpness, frontality FROM face_removals ORDER BY quality", ()
        )
        return [
            (
                float(row["quality"]),
                None if row["pixels"] is None else int(row["pixels"]),
                None if row["sharpness"] is None else float(row["sharpness"]),
                None if row["frontality"] is None else float(row["frontality"]),
            )
            for row in rows
        ]

    async def reject(self, track_id: str, person_id: str) -> bool:
        if await self.track(track_id) is None:
            return False
        async with self._db.write() as connection:
            await reject_on(connection, track_id, person_id, now_ms())
            announce(EVERY_ADMIN, About.LIBRARY)
        return True

    async def rejections_for(self, asset_id: str) -> list[tuple[str, int, Vector]]:
        rows = await self._db.fetch_all(
            "SELECT person_id, created_at, embedding FROM face_rejected "
            "WHERE asset_id = ? AND recognizer = (SELECT s.recognizer FROM face_scans AS s WHERE s.asset_id = ?)",
            (asset_id, asset_id),
        )
        return [
            (
                str(row["person_id"]),
                int(row["created_at"]),
                recognize.unpack(bytes(row["embedding"])),
            )
            for row in rows
        ]

    async def reject_again(self, track_id: str, person_id: str, created_at: int) -> bool:
        async with self._db.write() as connection:
            written = list(
                await connection.execute_fetchall(
                    "INSERT INTO face_rejections (track_id, person_id, created_at) "
                    "VALUES (?, ?, ?) ON CONFLICT(track_id, person_id) DO NOTHING RETURNING track_id",
                    (track_id, person_id, created_at),
                )
            )
        return bool(written)

    async def reconcile_people(self, asset_id: str) -> tuple[list[str], list[str]]:
        return (await self.reconcile_people_of([asset_id]))[asset_id]

    async def reconcile_people_of(
        self, asset_ids: Sequence[str]
    ) -> dict[str, tuple[list[str], list[str]]]:
        wanted = list(dict.fromkeys(asset_ids))
        if not wanted:
            return {}
        believed, claimed = await _named_and_claimed(self._db.fetch_all, wanted)
        async with self._db.write() as connection:
            return await _bring_into_line(connection, wanted, believed, claimed)

    async def reconcile_people_on(
        self, connection: Connection, asset_ids: Sequence[str]
    ) -> dict[str, tuple[list[str], list[str]]]:
        wanted = list(dict.fromkeys(asset_ids))
        if not wanted:
            return {}
        believed, claimed = await _named_and_claimed(connection.execute_fetchall, wanted)
        return await _bring_into_line(connection, wanted, believed, claimed)

    async def claimed_people(self, asset_id: str) -> list[str]:
        rows = await self._db.fetch_all(
            "SELECT person_id FROM face_asset_people WHERE asset_id = ? ORDER BY person_id",
            (asset_id,),
        )
        return [str(row["person_id"]) for row in rows]

    async def forget_rejection(self, track_id: str, person_id: str) -> None:
        async with self._db.write() as connection:
            await forget_rejection_on(connection, track_id, person_id)

    async def rejections_of(self, track_ids: Sequence[str]) -> dict[str, set[str]]:
        rows = await self._db.fetch_all(_REJECTIONS_OF, (json.dumps(list(track_ids)),))
        out: dict[str, set[str]] = {}
        for row in rows:
            out.setdefault(str(row["track_id"]), set()).add(str(row["person_id"]))
        return out

    async def rejections(self) -> dict[str, set[str]]:
        rows = await self._db.sweep_all(
            "SELECT track_id, person_id FROM face_rejections", what="face rejections"
        )
        out: dict[str, set[str]] = {}
        for row in rows:
            out.setdefault(str(row["track_id"]), set()).add(str(row["person_id"]))
        return out


async def _named_and_claimed(
    fetch: Callable[..., Awaitable[Iterable[Row]]], wanted: Sequence[str]
) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    believed: dict[str, set[str]] = {one: set() for one in wanted}
    claimed: dict[str, set[str]] = {one: set() for one in wanted}
    for start in range(0, len(wanted), _PILES_PER_READ):
        chunk = wanted[start : start + _PILES_PER_READ]
        faces, params = in_clause(
            "SELECT DISTINCT asset_id, person_id FROM face_tracks "
            "WHERE asset_id IN (?*) AND person_id IS NOT NULL AND attribution IN (?, ?)",
            chunk,
        )
        for row in await fetch(faces, [*params, *_NAMES_THE_FILE]):
            believed[str(row["asset_id"])].add(str(row["person_id"]))
        held, params = in_clause(
            "SELECT asset_id, person_id FROM face_asset_people WHERE asset_id IN (?*)", chunk
        )
        for row in await fetch(held, params):
            claimed[str(row["asset_id"])].add(str(row["person_id"]))
    return believed, claimed


_ADD = (
    "INSERT INTO asset_people (asset_id, person_id, decided_at)"
    " SELECT value ->> 0, value ->> 1, ? FROM json_each(?) WHERE true"
    " ON CONFLICT(asset_id, person_id) DO NOTHING RETURNING asset_id, person_id"
)
_CLAIM = (
    "INSERT INTO face_asset_people (asset_id, person_id, created_at)"
    " SELECT value ->> 0, value ->> 1, ? FROM json_each(?) WHERE true"
    " ON CONFLICT(asset_id, person_id) DO NOTHING"
)
_DROP = (
    "DELETE FROM asset_people WHERE (asset_id, person_id) IN"
    " (SELECT value ->> 0, value ->> 1 FROM json_each(?))"
)
_UNCLAIM = (
    "DELETE FROM face_asset_people WHERE (asset_id, person_id) IN"
    " (SELECT value ->> 0, value ->> 1 FROM json_each(?))"
)


async def _bring_into_line(
    connection: Connection,
    wanted: Sequence[str],
    believed: Mapping[str, set[str]],
    claimed: Mapping[str, set[str]],
) -> dict[str, tuple[list[str], list[str]]]:
    now = now_ms()
    adding = [[one, who] for one in wanted for who in sorted(believed[one] - claimed[one])]
    dropping = [[one, who] for one in wanted for who in sorted(claimed[one] - believed[one])]
    added: dict[str, list[str]] = {one: [] for one in wanted}
    removed: dict[str, list[str]] = {one: [] for one in wanted}
    if adding:
        rows = await connection.execute_fetchall(_ADD, (now // 1000, json.dumps(adding)))
        landed = sorted((str(row[0]), str(row[1])) for row in rows)
        for asset_id, person_id in landed:
            added[asset_id].append(person_id)
        if landed:
            await connection.execute(_CLAIM, (now, json.dumps(landed)))
    if dropping:
        await connection.execute(_DROP, (json.dumps(dropping),))
        await connection.execute(_UNCLAIM, (json.dumps(dropping),))
        for asset_id, person_id in dropping:
            removed[asset_id].append(person_id)
    moved = NOBODY
    for person_id in sorted(
        {who for names in (*added.values(), *removed.values()) for who in names}
    ):
        moved |= await bump_stamps_for_object(connection, ObjectType.PERSON, person_id)
    announce(moved | EVERY_ADMIN, About.LIBRARY)
    return {one: (added[one], removed[one]) for one in wanted}
