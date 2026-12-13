# SPDX-License-Identifier: AGPL-3.0-or-later
"""The two hashes a file's Similar compares, mirrored beside `assets` and indexed by block.

Triggers on `assets` (`schema`) keep `similar_prints` in the transaction of each write: one row per file
that has or had a fingerprint, its `phash` and `videohash` while it is fingerprinted, NULL in
both once it is not (a gone file's row stays until the kept copy has seen it). `mark` grows by
one with every such write, so the copy in memory (`kept_prints`) learns what moved since it last
looked from one range read. Where no copy is held, the indexes answer: a 64-bit `phash` is split
into four 16-bit blocks, and two hashes `NEAR_FRAME_BITS` apart share a block within two bits,
so the files near one are found among a few hundred keys rather than the whole library."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from string import hexdigits

from sift.kernel.content import perceptual
from sift.kernel.db import Database
from sift.slices.semantic import schema

#: The `phash` the blocks index: sixteen lowercase hex digits; any other is read by its length.
PHASH_HEX = 16

#: Four digits, sixteen bits, to a block.
BLOCK_HEX = 4

BLOCKS = PHASH_HEX // BLOCK_HEX

#: Bits a block may differ by and still be looked up: four blocks of three cover eleven.
RADIUS = 2

if BLOCKS * (RADIUS + 1) <= perceptual.NEAR_FRAME_BITS:  # pragma: no cover - a constant changed
    raise ValueError("the blocks no longer cover the near edge: widen RADIUS")

#: Changes read in one go; past it the copy is read again rather than caught up.
CHANGES_LIMIT = 20_000

#: Files read per write while the mirror is filled from `assets`.
FILL_BATCH = 5000

TOP = "SELECT MAX(mark) AS top FROM similar_prints WHERE mark > 0"

#: The changes after a mark, oldest first.
SINCE = """
SELECT asset_id, mark, phash, videohash FROM similar_prints
 WHERE mark > 0 AND mark > ? ORDER BY mark LIMIT ?
"""

#: Up to a number of fingerprinted files after one id, in id order: how the copy is read.
BATCH = """
SELECT id, phash, videohash FROM assets  -- nosemgrep: sift-no-asset-sql-outside-kernel
 WHERE id > ? AND (phash IS NOT NULL OR video_phash IS NOT NULL)
 ORDER BY id LIMIT ?
"""

#: Gone files' rows the copy has seen; never the newest, whose mark the next write counts from.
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

#: The files whose block of the `phash` is one of a JSON list of keys, one statement a block;
#: each repeats its index's condition, which is how SQLite knows the index holds every match.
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

#: Which of these files the viewer may see; binds `:ids`, a JSON list, and what `ranked`'s
#: viewer files bind. A seek per file, never the viewer's whole set.
SEEN = """
SELECT j.value AS asset_id FROM json_each(:ids) AS j
 WHERE EXISTS (SELECT 1 FROM viewer_assets va
                WHERE va.user_id = :viewer AND va.asset_id = j.value
                  AND (:open = 1 OR va.concealed = 0))
"""

#: Files checked against the viewer per read, nearest first, until the page is full.
SEEN_BATCH = 1000


def regular(value: str) -> bool:
    """Whether a stored hash is hex digits only, so it can be held as words."""
    return bool(value) and all(digit in hexdigits for digit in value)


def comparable_form(value: str) -> str | None:
    """The number a stored hash reads as, in lowercase hex at its own length, as the comparison
    (`perceptual.distance`) reads it; empty where it reads as no number, so nothing is near it,
    and None where it reads as one that does not fit, which only a value at a time can measure."""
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
    """Every 16-bit pattern of at most `RADIUS` bits."""
    bits = BLOCK_HEX * 4
    return tuple(mask for mask in range(1 << bits) if mask.bit_count() <= RADIUS)


def near_keys(value: str, block: int) -> list[str]:
    """The block values within `RADIUS` bits of this hash's `block`, as the index holds them."""
    key = int(value[block * BLOCK_HEX : (block + 1) * BLOCK_HEX], 16)
    return [f"{key ^ mask:0{BLOCK_HEX}x}" for mask in _masks()]


def nearest_first(found: Mapping[str, float]) -> list[tuple[str, float]]:
    """Closest first, ties by id: the order a file's Similar has always had."""
    return sorted(found.items(), key=lambda pair: (pair[1], pair[0]))


def closer(found: dict[str, float], asset_id: str, share: float | None) -> None:
    """Keep a share within the near edge, the smaller of the two hashes' winning."""
    if share is None or share > perceptual.NEAR_SHARE:
        return
    held = found.get(asset_id)
    if held is None or share < held:
        found[asset_id] = share


@dataclass(frozen=True, slots=True)
class Mine:
    """The file asked about, as the mirror or the copy holds it."""

    phash: str | None
    videohash: str | None


class PrintsTable:
    """The mirror's reads and its fill; answers where no copy is held."""

    def __init__(self, database: Database) -> None:
        self._db = database

    async def filled(self) -> bool:
        """Whether every file is mirrored; nothing is written."""
        return await self._db.fetch_one(_OWED) is None

    async def fill(self) -> None:
        """Mirror the files held before the triggers, a batch a write, until none is owed."""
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
        """Every file within the near edge of this one, by share; None where the mirror cannot
        say: not yet filled, or a `phash` read as a number that does not fit its length."""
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
                # nosemgrep: sift-no-string-built-sql (one constant per block)
                rows.extend(await self._db.fetch_all(statement, (keys,)))
        return [(str(row["asset_id"]), str(row["phash"])) for row in rows]


async def seen_among(
    database: Database,
    binds: Mapping[str, object],
    asset_id: str,
    ranked: Sequence[tuple[str, float]],
    limit: int,
) -> tuple[tuple[str, float], ...]:
    """The first `limit` of `ranked` the viewer may see, nothing unless they may see `asset_id`
    itself; read nearest first, a batch at a time, so a long list stops at a full page."""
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
