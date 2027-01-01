# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence

from sift.kernel.access.catalog import (
    kept_local_among,
)
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor
from sift.kernel.records import FoundRecord, Subject
from sift.kernel.vocabulary import VIA_STASH
from sift.slices.stash_boxes.adapter import (
    EXACT as EXACT,
)
from sift.slices.stash_boxes.adapter import (
    as_json,
)
from sift.slices.stash_boxes.asking import _ask_of
from sift.slices.stash_boxes.configured import _ONE
from sift.slices.stash_boxes.enrich import AssetWriter
from sift.slices.stash_boxes.grades import Grade, Match, grade_of
from sift.slices.stash_boxes.matches import _MATCH_BY_ID, MatchPile, _Taking
from sift.slices.stash_boxes.taken_back import (
    still_said,
    take_back_answer_on,
)

_REMEMBER_MATCH = """
INSERT INTO asset_stash_box_matches
  (asset_id, box_id, remote_id, payload, grade, state, found_at)
VALUES (?, ?, ?, ?, ?, 'waiting', ?)
ON CONFLICT(asset_id, box_id) DO UPDATE SET
    remote_id = excluded.remote_id,
    payload   = excluded.payload,
    grade     = excluded.grade,
    found_at  = excluded.found_at
WHERE asset_stash_box_matches.state = 'waiting'
"""

_REMEMBER_MATCH_AGAIN = """
INSERT INTO asset_stash_box_matches
  (asset_id, box_id, remote_id, payload, grade, state, found_at)
VALUES (?, ?, ?, ?, ?, 'waiting', ?)
ON CONFLICT(asset_id, box_id) DO UPDATE SET
    remote_id  = excluded.remote_id,
    payload    = excluded.payload,
    grade      = excluded.grade,
    found_at   = excluded.found_at,
    state      = 'waiting',
    decided_at = NULL
WHERE asset_stash_box_matches.state = 'waiting'
   OR asset_stash_box_matches.remote_id <> excluded.remote_id
   OR asset_stash_box_matches.payload <> excluded.payload
"""

_REMEMBER_SCAN = """
INSERT INTO stash_box_scans (id, asset_id, box_id, scanned_at, found) VALUES (?, ?, ?, ?, ?)
"""

_ALREADY_ASKED = """
SELECT DISTINCT asset_id FROM stash_box_scans
 WHERE box_id = ? AND asset_id IN (SELECT value FROM json_each(?))
"""


class ScanningBoxes(MatchPile):
    async def keep_known_scene(
        self, asset_id: str, box_id: str, remote_id: str, master_key: bytes | None
    ) -> bool:
        box = await self._unsealed(box_id, master_key)
        if box is None:
            return False
        found = await self._fetched(box, Subject.ASSET, remote_id, about=(Subject.ASSET, asset_id))
        if found is None:
            return False
        answer = as_json([found])
        row = (asset_id, box_id, found.remote_id, answer, Grade.CERTAIN.value, self._now())
        await self._say(_REMEMBER_MATCH, row, About.LIBRARY)
        return True

    async def scan_one(
        self,
        asset_id: str,
        hashes: Mapping[str, str],
        master_key: bytes | None,
        *,
        length_ms: int | None,
        tolerance_ms: int,
        only: str | None = None,
        again: bool = False,
        writer: AssetWriter | None = None,
        actor: Actor | None = None,
    ) -> list[Match]:
        now = self._now()
        asked = await self._ask_each_box(asset_id, hashes, master_key, only)
        if not asked:
            return []
        reasked = await self._applied_and_asked_again(asset_id, asked, writer) if again else {}
        return await self._keep_answers(
            asset_id,
            asked,
            reasked,
            now=now,
            length_ms=length_ms,
            tolerance_ms=tolerance_ms,
            again=again,
            actor=actor,
        )

    async def _ask_each_box(
        self,
        asset_id: str,
        hashes: Mapping[str, str],
        master_key: bytes | None,
        only: str | None,
    ) -> list[tuple[str, str, FoundRecord | None]]:
        asked: list[tuple[str, str, FoundRecord | None]] = []
        for box_id in await self._enabled_ids(only):
            row = await self._db.fetch_one(_ONE, (box_id,))
            name = str(row["name"]) if row is not None else box_id
            answer = await self._one(
                box_id,
                "recognise",
                _ask_of(hashes),
                master_key,
                hashes=hashes,
                about=(Subject.ASSET, asset_id),
            )
            if answer.problem is not None:
                continue
            asked.append((box_id, name, answer.records[0] if answer.records else None))
        return asked

    async def _keep_answers(
        self,
        asset_id: str,
        asked: Sequence[tuple[str, str, FoundRecord | None]],
        reasked: Mapping[str, _Taking],
        *,
        now: int,
        length_ms: int | None,
        tolerance_ms: int,
        again: bool,
        actor: Actor | None,
    ) -> list[Match]:
        kept: list[Match] = []
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            for box_id, name, found in asked:
                await connection.execute(
                    _REMEMBER_SCAN,
                    (new_id(), asset_id, box_id, now, 1 if found is not None else 0),
                )
                if found is None:
                    continue
                taking = reasked.get(box_id)
                if taking is not None:
                    await take_back_answer_on(
                        connection,
                        taking.answer,
                        still=still_said(taking.standing),
                        now=now,
                        reopen=True,
                        actor=actor or Actor.sift(VIA_STASH),
                        cleared=taking.cleared,
                        links=taking.links,
                        was=taking.was,
                    )
                grade = grade_of(found, length_ms=length_ms, tolerance_ms=tolerance_ms)
                await connection.execute(
                    _REMEMBER_MATCH_AGAIN if again else _REMEMBER_MATCH,
                    (asset_id, box_id, found.remote_id, as_json([found]), grade.value, now),
                )
                kept.append(
                    Match(
                        asset_id=asset_id,
                        box_id=box_id,
                        box_name=name,
                        remote_id=found.remote_id,
                        record=found,
                        grade=grade,
                        state="waiting",
                        found_at=now,
                    )
                )
        return kept

    async def _applied_and_asked_again(
        self,
        asset_id: str,
        asked: Sequence[tuple[str, str, FoundRecord | None]],
        writer: AssetWriter | None,
    ) -> dict[str, _Taking]:
        taking: dict[str, _Taking] = {}
        for box_id, _name, found in asked:
            if found is None:
                continue
            row = await self._db.fetch_one(_MATCH_BY_ID, (asset_id, box_id))
            if row is None or str(row["state"]) != "applied":
                continue
            if str(row["remote_id"]) == found.remote_id and str(row["payload"]) == as_json([found]):
                continue
            taking[box_id] = await self._fields_taken_back(row, writer)
        return taking

    async def unasked(self, asset_ids: Sequence[str], only: str | None = None) -> list[str]:
        boxes = await self._enabled_ids(only)
        if not asset_ids or not boxes:
            return []
        wanted = list(dict.fromkeys(asset_ids))
        kept = await kept_local_among(self._db, wanted)
        if kept:
            wanted = [one for one in wanted if one not in kept]
            if not wanted:
                return []
        done = set(wanted)
        for box_id in boxes:
            rows = await self._db.fetch_all(_ALREADY_ASKED, (box_id, json.dumps(wanted)))
            done &= {str(row["asset_id"]) for row in rows}
            if not done:
                break
        return [one for one in wanted if one not in done]
