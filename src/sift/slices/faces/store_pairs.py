# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.db import Connection
from sift.slices.faces.store_tracks import TracksStore


class PairsStore(TracksStore):
    async def answered_pairs(self) -> frozenset[tuple[str, str]]:
        rows = await self._db.fetch_all("SELECT person_id, other_person_id FROM face_pair_answers")
        return frozenset((str(row["person_id"]), str(row["other_person_id"])) for row in rows)

    async def keep_different_on(
        self, connection: Connection, answer_id: str, pair: tuple[str, str], *, by: str, now: int
    ) -> bool:
        cursor = await connection.execute(
            "INSERT INTO face_pair_answers"
            " (id, person_id, other_person_id, answer, user_id, answered_at)"
            " SELECT ?1, ?2, ?3, 'different', ?4, ?5"
            " WHERE EXISTS (SELECT 1 FROM people WHERE id = ?2)"
            " AND EXISTS (SELECT 1 FROM people WHERE id = ?3)"
            " ON CONFLICT (person_id, other_person_id) DO NOTHING",
            (answer_id, *pair, by, now),
        )
        return cursor.rowcount > 0

    async def forget_pair_answer_on(self, connection: Connection, answer_id: str) -> bool:
        cursor = await connection.execute(
            "DELETE FROM face_pair_answers WHERE id = ?", (answer_id,)
        )
        return cursor.rowcount > 0
