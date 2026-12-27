# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files filed for somebody while their faces say otherwise, as a viewer may be told them, and
a name on such a file kept by a person's word."""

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
    """One file filed for a person whose faces say otherwise; `waits` while a face has no name."""

    asset_id: str
    person_id: str
    source: str
    waits: bool


#: The kept rows on files this viewer is shown. CROSS JOIN: the kept rows drive, never the
#: viewer's row for every file in the library.
_SHOWN = """
SELECT d.asset_id, d.person_id, d.source, d.waits
  FROM face_disagreements AS d
  CROSS JOIN viewer_assets AS va ON va.user_id = :viewer AND va.asset_id = d.asset_id
 WHERE va.concealed = 0
 ORDER BY d.person_id, d.asset_id
"""

#: `_SHOWN` about one person, by `ix_face_disagreements_person`.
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

# Only a row still standing by a person's word: a later answer about the file stands.
_GIVE_BACK = (
    "UPDATE asset_people SET source = ?, decided_at = ?, box_id = ?"
    " WHERE asset_id = ? AND person_id = ? AND source IS NULL"
)


class ShowingOthersStore(TracksStore):
    """The rows of `face_disagreements` as a list reads them, and the No over them."""

    async def showing_others(
        self, viewer_id: str, *, person_id: str | None = None
    ) -> list[ShowingOthers]:
        """Every file a pass filed for somebody while its faces say otherwise, on files this
        viewer is shown; named a person, only theirs."""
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
        receipt: OnPage | None = None,
        now: int | None = None,
    ) -> list[FiledOff]:
        """Make a pass's filing of a person on these files a person's own word, so no pass and no
        question speaks of it again. Answers the rows as they were, for an Undo
        (`give_filed_back`). A paced page of files a write, the caller's receipt in each."""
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
        receipt: OnPage | None,
        before: Sequence[FiledOff],
    ) -> list[FiledOff]:
        """One write of `keep_filed_by_word`, its receipt in it."""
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
                # Who is on a file has not moved; the counts of what a pass filed have.
                announce(EVERY_ADMIN, About.LIBRARY)
                if receipt is not None:
                    await receipt(connection, [*before, *kept], kept)
        return kept

    async def give_filed_back(self, person_id: str, rows: Sequence[FiledOff]) -> list[str]:
        """Undo `keep_filed_by_word`: each row a pass's again, as it was. Answers the files
        reached. A paced page of rows a write."""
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
