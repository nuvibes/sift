# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from string import hexdigits

from sift.kernel.content import perceptual
from sift.kernel.db import Database
from sift.slices.semantic import schema

PHASH_HEX = 16

BLOCK_HEX = 4

BLOCKS = PHASH_HEX // BLOCK_HEX

RADIUS = 2

if BLOCKS * (RADIUS + 1) <= perceptual.NEAR_FRAME_BITS:  # pragma: no cover
    raise ValueError("the blocks no longer cover the near edge: widen RADIUS")

CHANGES_LIMIT = 20_000

FILL_BATCH = 5000

TOP = "SELECT MAX(mark) AS top FROM similar_prints WHERE mark > 0"

SINCE = """
SELECT asset_id, mark, phash, videohash FROM similar_prints
 WHERE mark > 0 AND mark > ? ORDER BY mark LIMIT ?
"""

BATCH = """
SELECT id, phash, videohash FROM assets  -- nosemgrep: sift-no-asset-sql-outside-kernel
 WHERE id > ? AND (phash IS NOT NULL OR video_phash IS NOT NULL)
 ORDER BY id LIMIT ?
"""

FORGET_SEEN = """
DELETE FROM similar_prints
 WHERE phash IS NULL AND videohash IS NULL AND mark <= ?
   AND mark < (SELECT MAX(mark) FROM similar_prints WHERE mark > 0)
"""

_OWED = "SELECT after FROM similar_prints_owed"

_FILL_UPTO = "SELECT MAX(id) AS upto FROM (SELECT id FROM assets WHERE id > ? ORDER BY id LIMIT ?)"  # nosemgrep: sift-no-asset-sql-outside-kernel

_FILL = """
INSERT INTO similar_prints (asset_id, mark, phash, videohash)
SELECT a.id, 0, a.phash, a.videohash FROM assets a  -- nosemgrep: sift-no-asset-sql-outside-kernel
 WHERE a.id > :after AND a.id <= :upto AND (a.phash IS NOT NULL OR a.video_phash IS NOT NULL)
   AND NOT EXISTS (SELECT 1 FROM similar_prints p WHERE p.asset_id = a.id)
"""

_FILLED_TO = "UPDATE similar_prints_owed SET after = ?"
_FILLED = "DELETE FROM similar_prints_owed"

_MINE = "SELECT phash, videohash FROM similar_prints WHERE asset_id = ?"

# quirk: SQLite uses a partial index only for a statement that repeats the index's condition
_BLOCK = tuple(
    statement.replace("{{AT}}", str(1 + block * BLOCK_HEX))
    for block, statement in enumerate(
        [
            "SELECT asset_id, phash FROM similar_prints"
            " WHERE substr(phash, {{AT}}, 4) IN (SELECT value FROM json_each(?))"
            " AND length(phash) = 16 AND phash NOT GLOB '*[^0-9a-f]*'"
        ]
        * BLOCKS
    )
)

_LOOSE = (
    "SELECT asset_id, phash FROM similar_prints WHERE length(phash) = ? AND phash <> ''"
    " AND NOT (length(phash) = 16 AND phash NOT GLOB '*[^0-9a-f]*')"
)

_WIDE = (
    "SELECT asset_id, videohash FROM similar_prints WHERE length(videohash) = ? AND videohash <> ''"
)

SEEN = """
SELECT j.value AS asset_id FROM json_each(:ids) AS j
 WHERE EXISTS (SELECT 1 FROM viewer_assets va
                WHERE va.user_id = :viewer AND va.asset_id = j.value
                  AND (:open = 1 OR va.concealed = 0))
"""

SEEN_BATCH = 1000


def regular(value: str) -> bool:
    return bool(value) and all(digit in hexdigits for digit in value)


def comparable_form(value: str) -> str | None:
    if regular(value):
        return value.lower()
    try:
        number = int(value, 16)
    except ValueError:
        return ""
    if 0 <= number < 1 << (len(value) * 4):
        return f"{number:0{len(value)}x}"
    return None


@cache
def _masks() -> tuple[int, ...]:
    bits = BLOCK_HEX * 4
    return tuple(mask for mask in range(1 << bits) if mask.bit_count() <= RADIUS)


def near_keys(value: str, block: int) -> list[str]:
    key = int(value[block * BLOCK_HEX : (block + 1) * BLOCK_HEX], 16)
    return [f"{key ^ mask:0{BLOCK_HEX}x}" for mask in _masks()]


def nearest_first(found: Mapping[str, float]) -> list[tuple[str, float]]:
    return sorted(found.items(), key=lambda pair: (pair[1], pair[0]))


def closer(found: dict[str, float], asset_id: str, share: float | None) -> None:
    if share is None or share > perceptual.NEAR_SHARE:
        return
    held = found.get(asset_id)
    if held is None or share < held:
        found[asset_id] = share


@dataclass(frozen=True, slots=True)
class Mine:
    phash: str | None
    videohash: str | None


class PrintsTable:
    def __init__(self, database: Database) -> None:
        self._db = database

    async def filled(self) -> bool:
        return await self._db.fetch_one(_OWED) is None

    async def fill(self) -> None:
        while (owed := await self._db.fetch_one(_OWED)) is not None:
            after = str(owed["after"])
            found = await self._db.fetch_one(_FILL_UPTO, (after, FILL_BATCH))
            upto = None if found is None else found["upto"]
            async with self._db.write() as connection:
                if upto is None:
                    await connection.execute(_FILLED)
                    continue
                await connection.execute(_FILL, {"after": after, "upto": upto})
                await connection.execute(_FILLED_TO, (upto,))

    async def triggers_present(self) -> bool:
        names = json.dumps(schema.PRINT_TRIGGERS)
        row = await self._db.fetch_one(schema.PRESENT_PRINT_TRIGGERS, (names,))
        return row is not None and int(row["present"]) == len(schema.PRINT_TRIGGERS)

    async def near(self, asset_id: str) -> dict[str, float] | None:
        if not await self.filled():
            return None
        row = await self._db.fetch_one(_MINE, (asset_id,))
        if row is None:
            return {}
        mine = Mine(phash=row["phash"], videohash=row["videohash"])
        found: dict[str, float] = {}
        if mine.phash:
            form = comparable_form(mine.phash)
            if form is None:
                return None
            for asset, theirs in await self._phash_candidates(form) if form else ():
                closer(found, asset, perceptual.apart(mine.phash, theirs))
        if mine.videohash:
            for row in await self._db.fetch_all(_WIDE, (len(mine.videohash),)):
                closer(found, row["asset_id"], perceptual.apart(mine.videohash, row["videohash"]))
        found.pop(asset_id, None)
        return found

    async def _phash_candidates(self, value: str) -> list[tuple[str, str]]:
        rows = list(await self._db.fetch_all(_LOOSE, (len(value),)))
        if len(value) == PHASH_HEX:
            for block, statement in enumerate(_BLOCK):
                keys = json.dumps(near_keys(value, block))
                # nosemgrep: sift-no-string-built-sql
                rows.extend(await self._db.fetch_all(statement, (keys,)))
        return [(str(row["asset_id"]), str(row["phash"])) for row in rows]


async def seen_among(
    database: Database,
    binds: Mapping[str, object],
    asset_id: str,
    ranked: Sequence[tuple[str, float]],
    limit: int,
) -> tuple[tuple[str, float], ...]:
    kept: list[tuple[str, float]] = []
    first = True
    for start in range(0, len(ranked), SEEN_BATCH):
        part = ranked[start : start + SEEN_BATCH]
        ids = [one for one, _ in part]
        if first:
            ids.append(asset_id)
        rows = await database.fetch_all(SEEN, {**binds, "ids": json.dumps(ids)})
        seen = {str(row["asset_id"]) for row in rows}
        if first and asset_id not in seen:
            return ()
        first = False
        kept.extend(pair for pair in part if pair[0] in seen)
        if len(kept) >= limit:
            break
    return tuple(kept[:limit])
