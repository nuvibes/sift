# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import time
from collections.abc import Sequence
from dataclasses import dataclass

from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce
from sift.kernel.db import in_clause
from sift.kernel.db_writer import PRESS_HOLD_TARGET_MS, PRESS_MOST_PAGE, PagePacer, timed_writes
from sift.slices.faces.schema_kept import FILED_BY_A_PASS
from sift.slices.faces.store_records import _PILES_PER_READ, FiledOff
from sift.slices.faces.store_removals import FILED_FIRST, OnPage
from sift.slices.faces.store_tracks import TracksStore


@dataclass(frozen=True, slots=True)
class ShowingOthers:
    asset_id: str
    person_id: str
    source: str
    waits: bool


_SHOWN = """
SELECT d.asset_id, d.person_id, d.source, d.waits
  FROM face_disagreements AS d
  CROSS JOIN viewer_assets AS va ON va.user_id = :viewer AND va.asset_id = d.asset_id
 WHERE va.concealed = 0
 ORDER BY d.person_id, d.asset_id
"""

_SHOWN_OF = """
SELECT d.asset_id, d.person_id, d.source, d.waits
  FROM face_disagreements AS d
  CROSS JOIN viewer_assets AS va ON va.user_id = :viewer AND va.asset_id = d.asset_id
 WHERE d.person_id = :person AND va.concealed = 0
 ORDER BY d.asset_id
"""

_KEEP = (
    "UPDATE asset_people SET source = NULL, decided_at = ?, box_id = NULL"
    " WHERE asset_id = ? AND person_id = ?"
)

_GIVE_BACK = (
    "UPDATE asset_people SET source = ?, decided_at = ?, box_id = ?"
    " WHERE asset_id = ? AND person_id = ? AND source IS NULL"
)


class ShowingOthersStore(TracksStore):
    async def showing_others(
        self, viewer_id: str, *, person_id: str | None = None
    ) -> list[ShowingOthers]:
        rows = await (
            self._db.fetch_all(_SHOWN, {"viewer": viewer_id})
            if person_id is None
            else self._db.fetch_all(_SHOWN_OF, {"viewer": viewer_id, "person": person_id})
        )
        return [
            ShowingOthers(
                asset_id=str(row["asset_id"]),
                person_id=str(row["person_id"]),
                source=str(row["source"]),
                waits=bool(row["waits"]),
            )
            for row in rows
        ]

    async def keep_filed_by_word(
        self,
        person_id: str,
        asset_ids: Sequence[str],
        kept: list[FiledOff] | None = None,
        *,
        receipt: OnPage,
        now: int | None = None,
    ) -> list[FiledOff]:
        wanted = list(dict.fromkeys(asset_ids))
        kept = [] if kept is None else kept
        now = int(time.time()) if now is None else now
        pacer = PagePacer(FILED_FIRST, most=PRESS_MOST_PAGE, target_ms=PRESS_HOLD_TARGET_MS)
        done = 0
        while done < len(wanted):
            if done:
                await asyncio.sleep(pacer.pause)
            page = wanted[done : done + pacer.size]
            done += len(page)
            with timed_writes() as held:
                kept += await self._keep_page(person_id, page, now, receipt=receipt, before=kept)
            pacer.held(held.ms)
        return kept

    async def _keep_page(
        self,
        person_id: str,
        page: Sequence[str],
        now: int,
        *,
        receipt: OnPage,
        before: Sequence[FiledOff],
    ) -> list[FiledOff]:
        kept: list[FiledOff] = []
        async with self._db.write() as connection:
            for start in range(0, len(page), _PILES_PER_READ):
                sql, listed = in_clause(
                    "SELECT asset_id, source, decided_at, box_id FROM asset_people "
                    "WHERE person_id = ? AND asset_id IN (?*) ORDER BY asset_id",
                    page[start : start + _PILES_PER_READ],
                )
                for row in await connection.execute_fetchall(sql, (person_id, *listed)):
                    if row["source"] not in FILED_BY_A_PASS:
                        continue
                    asset_id = str(row["asset_id"])
                    await connection.execute(_KEEP, (now, asset_id, person_id))
                    decided = row["decided_at"]
                    box = row["box_id"]
                    kept.append(
                        FiledOff(
                            asset_id=asset_id,
                            source=str(row["source"]),
                            decided_at=None if decided is None else int(decided),
                            box_id=None if box is None else str(box),
                        )
                    )
            if kept:
                announce(EVERY_ADMIN, About.LIBRARY)
                await receipt(connection, [*before, *kept], kept)
        return kept

    async def give_filed_back(self, person_id: str, rows: Sequence[FiledOff]) -> list[str]:
        back: list[str] = []
        pacer = PagePacer(FILED_FIRST, most=PRESS_MOST_PAGE, target_ms=PRESS_HOLD_TARGET_MS)
        done = 0
        while done < len(rows):
            if done:
                await asyncio.sleep(pacer.pause)
            page = rows[done : done + pacer.size]
            done += len(page)
            with timed_writes() as held:
                async with self._db.write() as connection:
                    for row in page:
                        cursor = await connection.execute(
                            _GIVE_BACK,
                            (row.source, row.decided_at, row.box_id, row.asset_id, person_id),
                        )
                        if cursor.rowcount > 0:
                            back.append(row.asset_id)
                    if back:
                        announce(EVERY_ADMIN, About.LIBRARY)
            pacer.held(held.ms)
        return back
