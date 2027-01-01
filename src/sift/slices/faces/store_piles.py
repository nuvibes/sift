# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce, telling
from sift.kernel.db import Connection, Row, in_clause
from sift.kernel.ids import new_id
from sift.kernel.threads import in_turn
from sift.slices.faces import recognize, tracking
from sift.slices.faces.models import (
    Attribution,
    Middle,
    PileStatus,
    Vector,
)
from sift.slices.faces.store_pictures import (
    PicturesStore,
)
from sift.slices.faces.store_records import (
    _PILES_PER_READ,
    _STAMP_PILE,
    PileProposal,
    StoredTrack,
    _track,
    now_ms,
)

FACES_PER_WRITE = 400

MARKS_PER_WRITE = 500


def _batches(groups: Sequence[tuple[Any, Sequence[str]]]) -> list[list[tuple[int, int, int]]]:
    runs: list[list[tuple[int, int, int]]] = [[]]
    room = FACES_PER_WRITE
    for position, (_middle, track_ids) in enumerate(groups):
        first = 0
        while True:
            if room == 0:
                runs.append([])
                room = FACES_PER_WRITE
            end = min(len(track_ids), first + room)
            runs[-1].append((position, first, end))
            room -= end - first
            first = end
            if first >= len(track_ids):
                break
    return [run for run in runs if run]


_PROPOSAL_COLUMNS = (
    "pile_id",
    "person_id",
    "reason",
    "folder_id",
    "files",
    "of_files",
    "state",
    "created_at",
    "updated_at",
)


_FORGET_CONFIRMED = (
    "DELETE FROM face_confirmations WHERE id IN (SELECT c.id FROM json_each(?) AS j"
    " JOIN face_tracks AS t ON t.id = json_extract(j.value, '$[0]')"
    " JOIN face_detections AS d ON d.id = (SELECT best.id FROM face_detections AS best"
    "  WHERE best.track_id = t.id ORDER BY best.quality DESC, best.id LIMIT 1)"
    " JOIN face_confirmations AS c ON c.asset_id = t.asset_id AND c.person_id = t.person_id"
    " AND c.embedding = d.embedding)"
)
_REMEMBER_CONFIRMED = (
    "INSERT INTO face_confirmations (id, asset_id, person_id, embedding, recognizer, created_at)"
    " SELECT MIN(json_extract(j.value, '$[1]')), t.asset_id, t.person_id, d.embedding,"
    " (SELECT s.recognizer FROM face_scans AS s WHERE s.asset_id = t.asset_id), ?"
    " FROM json_each(?) AS j"
    " JOIN face_tracks AS t ON t.id = json_extract(j.value, '$[0]')"
    " JOIN face_detections AS d ON d.id = (SELECT best.id FROM face_detections AS best"
    "  WHERE best.track_id = t.id ORDER BY best.quality DESC, best.id LIMIT 1)"
    " WHERE t.person_id IS NOT NULL"
    " GROUP BY t.asset_id, t.person_id, d.embedding"
)


def _tracks_by_pile(rows: Sequence[Row]) -> list[tuple[str, StoredTrack]]:
    return [(str(row["pile_id"]), _track(row)) for row in rows]


class PilesStore(PicturesStore):
    async def piles(
        self, status: PileStatus | None = None, *, limit: int | None = None, offset: int = 0
    ) -> list[Row]:
        if status is None:
            if limit is None:
                return await self._db.fetch_all(
                    "SELECT * FROM face_piles WHERE size > 0 ORDER BY size DESC, id", ()
                )
            return await self._db.fetch_all(
                "SELECT * FROM face_piles WHERE size > 0 ORDER BY size DESC, id LIMIT ? OFFSET ?",
                (limit, offset),
            )
        if limit is None:
            return await self._db.fetch_all(
                "SELECT * FROM face_piles WHERE status = ? AND size > 0 ORDER BY size DESC, id",
                (status.value,),
            )
        return await self._db.fetch_all(
            "SELECT * FROM face_piles WHERE status = ? AND size > 0"
            " ORDER BY size DESC, id LIMIT ? OFFSET ?",
            (status.value, limit, offset),
        )

    async def weigh_piles(self, touched: Sequence[str] | None = None) -> int:
        from sift.slices.faces.schema_weak import MARK, WEIGHED

        asked = {"every": int(touched is None), "piles": json.dumps(list(touched or ()))}
        rows = await self._db.sweep_all(WEIGHED, asked, what="groups mostly not faces")
        marks = [(int(row["weak"]), str(row["id"])) for row in rows]
        for start in range(0, len(marks), MARKS_PER_WRITE):
            async with self._db.write() as connection:
                await connection.executemany(MARK, marks[start : start + MARKS_PER_WRITE])
                announce(EVERY_ADMIN, About.LIBRARY)
        return len(marks)

    async def replace_piles(
        self,
        groups: Sequence[tuple[Middle, Sequence[str]]],
        *,
        kept: Mapping[int, str] | None = None,
    ) -> list[str]:
        stamp = now_ms()
        kept = dict(kept or {})
        made = [kept.get(position) or new_id() for position in range(len(groups))]
        async with self._db.read() as connection:
            leaving = await self._proposals_leaving(connection, list(kept.values()))
        for batch in _batches(groups):
            async with self._db.write() as connection:
                for position, first, end in batch:
                    centroid, track_ids = groups[position]
                    await self._write_pile(
                        connection,
                        made[position],
                        centroid,
                        track_ids[first:end],
                        stamp=stamp,
                        size=len(track_ids) if first == 0 else None,
                        new=position not in kept,
                    )
        going = [
            str(row["id"])
            for row in await self._db.fetch_all(
                "SELECT id FROM face_piles WHERE status = 'open' AND by_hand = 0 "
                "AND id NOT IN (SELECT value FROM json_each(?))",
                (json.dumps(made),),
            )
        ]
        for at in range(0, len(going), FACES_PER_WRITE):
            async with self._db.write() as connection:
                sql, params = in_clause(
                    "DELETE FROM face_piles WHERE status = 'open' AND by_hand = 0 AND id IN (?*)",
                    going[at : at + FACES_PER_WRITE],
                )
                await connection.execute(sql, params)
        async with self._db.write() as connection:
            await self._carry_proposals(connection, leaving, groups, made)
            announce(EVERY_ADMIN, About.LIBRARY)
        return made

    @staticmethod
    async def _write_pile(
        connection: Connection,
        pile_id: str,
        centroid: Middle,
        track_ids: Sequence[str],
        *,
        stamp: int,
        size: int | None,
        new: bool,
    ) -> None:
        if size is not None and new:
            await connection.execute(
                "INSERT INTO face_piles (id, status, centroid, size, created_at, "
                "updated_at) VALUES (?, 'open', ?, ?, ?, ?)",
                (pile_id, recognize.pack(centroid), size, stamp, stamp),
            )
        elif size is not None:
            await connection.execute(
                "UPDATE face_piles SET centroid = ?, size = ?, updated_at = ? WHERE id = ?",
                (recognize.pack(centroid), size, stamp, pile_id),
            )
        sql, params = in_clause(
            "UPDATE face_tracks SET pile_id = ? WHERE id IN (?*)", list(track_ids)
        )
        await connection.execute(sql, (pile_id, *params))
        await connection.execute(_STAMP_PILE, (pile_id,))

    @staticmethod
    async def _proposals_leaving(
        connection: Connection, keeping: Sequence[str]
    ) -> list[tuple[dict[str, Any], set[str]]]:
        sql, params = in_clause(
            "SELECT pp.*, t.id AS track_id FROM face_pile_proposals AS pp "
            "JOIN face_piles AS p ON p.id = pp.pile_id "
            "JOIN face_tracks AS t ON t.pile_id = pp.pile_id "
            "WHERE p.status = 'open' AND p.by_hand = 0 AND pp.pile_id NOT IN (?*)",
            list(keeping) or [""],
        )
        found: dict[tuple[str, str], tuple[dict[str, Any], set[str]]] = {}
        for row in await connection.execute_fetchall(sql, params):
            key = (str(row["pile_id"]), str(row["person_id"]))
            if key not in found:
                found[key] = (
                    {name: row[name] for name in _PROPOSAL_COLUMNS},
                    set(),
                )
            found[key][1].add(str(row["track_id"]))
        return list(found.values())

    @staticmethod
    async def _carry_proposals(
        connection: Connection,
        leaving: Sequence[tuple[dict[str, Any], set[str]]],
        groups: Sequence[tuple[Middle, Sequence[str]]],
        made: Sequence[str],
    ) -> None:
        if not leaving:
            return
        pile_of = {
            track_id: made[position]
            for position, (_, track_ids) in enumerate(groups)
            for track_id in track_ids
        }
        for proposal, faces in leaving:
            landed: dict[str, int] = {}
            for track_id in faces:
                pile_id = pile_of.get(track_id)
                if pile_id is not None:
                    landed[pile_id] = landed.get(pile_id, 0) + 1
            if not landed:
                continue
            pile_id, held = max(landed.items(), key=lambda one: (one[1], one[0]))
            if held * 2 <= len(faces):
                continue
            await connection.execute(
                "INSERT INTO face_pile_proposals (pile_id, person_id, reason, folder_id, files, "
                "of_files, state, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (pile_id, person_id) DO NOTHING",
                (pile_id, *(proposal[name] for name in _PROPOSAL_COLUMNS[1:])),
            )

    async def open_piles_for_grouping(self) -> tuple[list[str], np.ndarray]:
        rows = await self._db.fetch_all(
            "SELECT id, centroid FROM face_piles WHERE status = 'open' AND by_hand = 0 ORDER BY id",
            (),
        )
        middles = await in_turn(
            lambda: recognize.unpack_rows([bytes(row["centroid"]) for row in rows])
        )
        return [str(row["id"]) for row in rows], middles

    async def turned_away(self, line: float) -> set[str]:
        rows = await self._db.sweep_all(
            "SELECT t.id AS track_id FROM face_tracks AS t "
            "JOIN face_detections AS d ON d.id = ("
            "  SELECT best.id FROM face_detections AS best "
            "   WHERE best.track_id = t.id "
            "   ORDER BY best.quality DESC, best.id LIMIT 1"
            ") "
            "WHERE (t.person_id IS NULL OR t.attribution = ?) AND d.frontality < ? "
            "ORDER BY t.id",
            (Attribution.SUGGESTED.value, line),
            what="turned faces",
        )
        return {str(row["track_id"]) for row in rows}

    async def unpiled(self, recognizer: str) -> list[tuple[str, str, Vector]]:
        rows = await self._db.sweep_all(
            "SELECT t.id AS track_id, t.asset_id AS asset_id, d.embedding AS embedding "
            "FROM face_tracks AS t "
            "JOIN face_scans AS s ON s.asset_id = t.asset_id AND s.recognizer = ? "
            "JOIN face_detections AS d ON d.id = ("
            "  SELECT best.id FROM face_detections AS best "
            "   WHERE best.track_id = t.id "
            "   ORDER BY best.quality DESC, best.id LIMIT 1"
            ") "
            "WHERE t.person_id IS NULL AND (t.pile_id IS NULL "
            "  OR NOT EXISTS (SELECT 1 FROM face_piles AS p WHERE p.id = t.pile_id)) "
            "ORDER BY t.id",
            (recognizer,),
            what="faces in no pile",
        )
        return [
            (
                str(row["track_id"]),
                str(row["asset_id"]),
                recognize.unpack(bytes(row["embedding"])),
            )
            for row in rows
        ]

    async def add_to_piles(self, joined: Mapping[str, Sequence[str]]) -> None:
        piles = [(pile_id, list(track_ids)) for pile_id, track_ids in joined.items() if track_ids]
        stamp = now_ms()
        batches = _batches(piles)
        for at, batch in enumerate(batches):
            async with self._db.write() as connection:
                for position, first, end in batch:
                    pile_id, track_ids = piles[position]
                    sql, params = in_clause(
                        "UPDATE face_tracks SET pile_id = ? WHERE id IN (?*)", track_ids[first:end]
                    )
                    await connection.execute(sql, (pile_id, *params))
                    if end == len(track_ids):
                        await self._recount_pile(connection, pile_id, stamp)
                if at == len(batches) - 1:
                    announce(EVERY_ADMIN, About.LIBRARY)

    @staticmethod
    async def _recount_pile(connection: Connection, pile_id: str, stamp: int) -> None:
        rows = list(
            await connection.execute_fetchall(
                "SELECT d.embedding AS embedding FROM face_tracks AS t "
                "JOIN face_detections AS d ON d.id = ("
                "  SELECT best.id FROM face_detections AS best "
                "   WHERE best.track_id = t.id "
                "   ORDER BY best.quality DESC, best.id LIMIT 1"
                ") WHERE t.pile_id = ? AND t.person_id IS NULL",
                (pile_id,),
            )
        )
        if not rows:
            return
        middle = tracking.centroid([recognize.unpack(bytes(row["embedding"])) for row in rows])
        await connection.execute(
            "UPDATE face_piles SET centroid = ?, size = ?, updated_at = ? WHERE id = ?",
            (recognize.pack(middle), len(rows), stamp, pile_id),
        )
        await connection.execute(_STAMP_PILE, (pile_id,))

    async def add_piles(self, groups: Sequence[tuple[Middle, Sequence[str]]]) -> list[str]:
        stamp = now_ms()
        made = [new_id() for _ in groups]
        batches = _batches(groups)
        for at, batch in enumerate(batches):
            async with self._db.write() as connection:
                for position, first, end in batch:
                    centroid, track_ids = groups[position]
                    await self._write_pile(
                        connection,
                        made[position],
                        centroid,
                        track_ids[first:end],
                        stamp=stamp,
                        size=len(track_ids) if first == 0 else None,
                        new=True,
                    )
                if at == len(batches) - 1:
                    announce(EVERY_ADMIN, About.LIBRARY)
        return made

    async def ignored_track_ids(self) -> set[str]:
        rows = await self._db.sweep_all(
            "SELECT t.id AS id FROM face_tracks AS t JOIN face_piles AS p ON p.id = t.pile_id "
            "WHERE p.status = 'ignored'",
            (),
            what="faces set aside",
        )
        return {str(row["id"]) for row in rows}

    async def set_pile_status(self, pile_id: str, status: PileStatus) -> bool:
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            await connection.execute(
                "UPDATE face_piles SET status = ?, updated_at = ? WHERE id = ?",
                (status.value, now_ms(), pile_id),
            )
        row = await self._db.fetch_one("SELECT id FROM face_piles WHERE id = ?", (pile_id,))
        return row is not None

    async def pile_tracks(
        self, pile_id: str, *, limit: int | None = None, offset: int = 0
    ) -> list[StoredTrack]:
        if limit is None:
            return [
                _track(row)
                for row in await self._db.fetch_all(
                    "SELECT * FROM face_tracks WHERE pile_id = ? AND person_id IS NULL "
                    "ORDER BY quality DESC, id",
                    (pile_id,),
                )
            ]
        return [
            _track(row)
            for row in await self._db.fetch_all(
                "SELECT * FROM face_tracks WHERE pile_id = ? AND person_id IS NULL "
                "ORDER BY quality DESC, id LIMIT ? OFFSET ?",
                (pile_id, limit, offset),
            )
        ]

    async def tracks_in_piles(self, pile_ids: Sequence[str]) -> dict[str, list[StoredTrack]]:
        found: dict[str, list[StoredTrack]] = {one: [] for one in dict.fromkeys(pile_ids)}
        if not found:
            return found
        for start in range(0, len(found), _PILES_PER_READ):
            chunk = list(found)[start : start + _PILES_PER_READ]
            query, params = in_clause(
                "SELECT * FROM face_tracks WHERE pile_id IN (?*) AND person_id IS NULL "
                "ORDER BY quality DESC, id",
                chunk,
            )
            rows = await self._db.fetch_all(query, params)
            for pile_id, track in await in_turn(_tracks_by_pile, rows):
                found[pile_id].append(track)
        return found

    async def open_pile_middles(
        self, recognizer: str, *, at_least: int
    ) -> list[tuple[str, Vector, int]]:
        rows = await self._db.fetch_all(
            "SELECT p.id AS id, p.centroid AS centroid, k.unnamed AS unnamed "
            "  FROM face_pile_unnamed AS k "
            "  JOIN face_piles AS p ON p.id = k.pile_id "
            " WHERE k.unnamed >= ? AND p.status = 'open' AND p.recognizer = ? "
            " ORDER BY p.id",
            (max(1, at_least), recognizer),
        )
        return [
            (str(row["id"]), recognize.unpack(bytes(row["centroid"])), int(row["unnamed"]))
            for row in rows
        ]

    async def refused_tracks(self, pile_ids: Sequence[str], person_id: str) -> set[str]:
        found: set[str] = set()
        wanted = list(dict.fromkeys(pile_ids))
        for start in range(0, len(wanted), _PILES_PER_READ):
            query, params = in_clause(
                "SELECT t.id AS id FROM face_tracks AS t"
                "  JOIN face_rejections AS r ON r.track_id = t.id AND r.person_id = ?"
                " WHERE t.pile_id IN (?*) AND t.person_id IS NULL",
                wanted[start : start + _PILES_PER_READ],
            )
            for row in await self._db.fetch_all(query, [person_id, *params]):
                found.add(str(row["id"]))
        return found

    async def proposed_piles(self) -> list[str]:
        rows = await self._db.fetch_all(
            "SELECT DISTINCT pp.pile_id AS pile_id FROM face_pile_proposals AS pp "
            "  JOIN face_piles AS p ON p.id = pp.pile_id AND p.status = 'open' "
            " WHERE pp.state = 'pending' ORDER BY pp.pile_id",
            (),
        )
        return [str(row["pile_id"]) for row in rows]

    async def pile_statuses(self, pile_ids: Sequence[str]) -> dict[str, PileStatus]:
        wanted = [one for one in dict.fromkeys(pile_ids) if one]
        found: dict[str, PileStatus] = {}
        if not wanted:
            return found
        for start in range(0, len(wanted), _PILES_PER_READ):
            chunk = wanted[start : start + _PILES_PER_READ]
            query, params = in_clause("SELECT id, status FROM face_piles WHERE id IN (?*)", chunk)
            for row in await self._db.fetch_all(query, params):
                found[str(row["id"])] = PileStatus(str(row["status"]))
        return found

    async def count_pile_tracks(self, pile_id: str) -> int:
        row = await self._db.fetch_one(
            "SELECT COUNT(*) AS n FROM face_tracks WHERE pile_id = ? AND person_id IS NULL",
            (pile_id,),
        )
        return 0 if row is None else int(row["n"])

    async def pile_of(self, pile_id: str) -> Row | None:
        return await self._db.fetch_one("SELECT * FROM face_piles WHERE id = ?", (pile_id,))

    async def propose_pile(
        self,
        pile_id: str,
        person_id: str,
        *,
        reason: str,
        folder_id: str,
        files: int,
        of_files: int,
    ) -> bool:
        stamp = now_ms()
        async with self._db.write() as connection:
            await connection.execute(
                "DELETE FROM face_pile_proposals WHERE folder_id = ? AND person_id = ? "
                "AND pile_id != ? AND state = 'pending'",
                (folder_id, person_id, pile_id),
            )
            await connection.execute(
                "INSERT INTO face_pile_proposals (pile_id, person_id, reason, folder_id, files, "
                "of_files, state, created_at, updated_at) "
                "SELECT ?, ?, ?, ?, ?, ?, 'pending', ?, ? "
                " WHERE EXISTS (SELECT 1 FROM face_piles WHERE id = ? AND status = 'open') "
                "   AND NOT EXISTS (SELECT 1 FROM face_tracks AS t "
                "                     JOIN face_rejections AS r ON r.track_id = t.id "
                "                    WHERE t.pile_id = ? AND r.person_id = ?) "
                "ON CONFLICT (pile_id, person_id) DO UPDATE SET "
                "  reason = excluded.reason, folder_id = excluded.folder_id, "
                "  files = excluded.files, of_files = excluded.of_files, "
                "  updated_at = excluded.updated_at "
                "WHERE face_pile_proposals.state = 'pending'",
                (
                    pile_id,
                    person_id,
                    reason,
                    folder_id,
                    files,
                    of_files,
                    stamp,
                    stamp,
                    pile_id,
                    pile_id,
                    person_id,
                ),
            )
            row = await (
                await connection.execute(
                    "SELECT state FROM face_pile_proposals WHERE pile_id = ? AND person_id = ?",
                    (pile_id, person_id),
                )
            ).fetchone()
        return row is not None and str(row["state"]) == "pending"

    async def withdraw_pile_proposals(self, folder_id: str, person_id: str) -> int:
        async with self._db.write() as connection:
            rows = await connection.execute_fetchall(
                "DELETE FROM face_pile_proposals WHERE folder_id = ? AND person_id = ? "
                "AND state = 'pending' RETURNING pile_id",
                (folder_id, person_id),
            )
        return len(list(rows))

    async def settle_pile_proposal(self, pile_id: str, person_id: str, *, state: str) -> bool:
        if state not in ("accepted", "refused", "pending"):
            raise ValueError(f"a proposal is answered accepted or refused, not {state!r}")
        leaving = "refused" if state == "pending" else "pending"
        async with self._db.write() as connection:
            cursor = await connection.execute(
                "UPDATE face_pile_proposals SET state = ?, updated_at = ? "
                "WHERE pile_id = ? AND person_id = ? AND state = ?",
                (state, now_ms(), pile_id, person_id, leaving),
            )
            return bool(cursor.rowcount)

    async def reopen_accepted_proposal(self, pile_id: str, person_id: str) -> bool:
        async with self._db.write() as connection:
            cursor = await connection.execute(
                "UPDATE face_pile_proposals SET state = 'pending', updated_at = ? "
                "WHERE pile_id = ? AND person_id = ? AND state = 'accepted'",
                (now_ms(), pile_id, person_id),
            )
            return bool(cursor.rowcount)

    async def pile_proposals(self, pile_ids: Sequence[str]) -> list[PileProposal]:
        if not pile_ids:
            return []
        sql, params = in_clause(
            "SELECT pp.pile_id, pp.person_id, pp.reason, pp.folder_id, pp.files, pp.of_files "
            "  FROM face_pile_proposals AS pp "
            "  JOIN face_piles AS p ON p.id = pp.pile_id AND p.status = 'open' "
            " WHERE pp.state = 'pending' AND pp.pile_id IN (?*) "
            "\n -- ordered by the clock: a proposal has no id of its own; its key is the group"
            "\n -- and the person it names"
            "\n ORDER BY pp.created_at, pp.pile_id, pp.person_id",
            list(dict.fromkeys(pile_ids)),
        )
        rows = await self._db.fetch_all(sql, tuple(params))
        return [
            PileProposal(
                pile_id=str(row["pile_id"]),
                person_id=str(row["person_id"]),
                reason=str(row["reason"]),
                folder_id=str(row["folder_id"]),
                files=int(row["files"]),
                of_files=int(row["of_files"]),
            )
            for row in rows
        ]

    async def remember_confirmations_on(
        self, connection: Connection, track_ids: Sequence[str]
    ) -> None:
        pairs = json.dumps([[track_id, new_id()] for track_id in dict.fromkeys(track_ids)])
        await connection.execute(_FORGET_CONFIRMED, (pairs,))
        await connection.execute(_REMEMBER_CONFIRMED, (now_ms(), pairs))
