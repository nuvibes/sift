# SPDX-License-Identifier: AGPL-3.0-or-later
"""The kept block index, so a scan compares only the files whose fingerprint moved.

Each indexed file has a slot in `dedup_files` with the words it is indexed under; each row of
`dedup_blocks` is one bucket of `matcher`'s block search, its members packed as (word, slot). The
triggers on `assets` list every file whose fingerprint moved in `dedup_changed`, in the transaction
of the write. A scan takes those files out of their buckets, puts them back as they are now, and
measures each against every bucket within two bits of its own blocks: the search `matcher` makes
over the whole library, from one side. A GIF's distinct frames are its members, and a frame near
another proposes the pair that `matcher`'s frame rule then decides."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from typing import TYPE_CHECKING

from sift.kernel.content.duplicates import FINGERPRINTS_WITHIN, DuplicateReads, Fingerprint
from sift.kernel.db import Database, Row
from sift.kernel.log import get_logger
from sift.slices.dedup import schema
from sift.slices.dedup.matcher import (
    _BLOCK_BITS,
    _BLOCK_RADIUS,
    _BLOCKS,
    FRAME_HEX,
    NEAR_FRAME_BITS,
    NEAR_VIDEO_FRAMES,
    VIDEO_HEX,
    WIDEST,
    Pair,
    _apart,
    _batched,
    _block_masks,
    _lane,
    _length_gap,
    _pair,
    _parsed,
    _stepped,
)

if TYPE_CHECKING:
    import numpy as np

log = get_logger(__name__)

#: Raised when what the index keeps, or how a scan reads it, changes: an index another version
#: kept is built again by a whole scan.
INDEX_VERSION = 1

#: Past one changed file in this many indexed, the whole comparison costs less than the lookups.
WHOLE_EVERY = 4

#: Rows written per write while the index is built whole, so no write holds the writer for long.
BUILT_PER_WRITE = 20_000

_KEYS = 1 << _BLOCK_BITS


@dataclass(frozen=True, slots=True)
class _Kind:
    media_type: str
    method: str
    width: int


#: What `Matcher.find` compares: one kind per method, read from the column the method names.
_KINDS = (
    _Kind("image", "phash", FRAME_HEX),
    _Kind("video", "video_phash", FRAME_HEX),
    _Kind("gif", "videohash", VIDEO_HEX),
)

_FRAMES = "videohash"

_KEPT = """
SELECT (SELECT version FROM dedup_index WHERE id = 1) AS version,
       (SELECT COUNT(*) FROM sqlite_master
         WHERE type = 'trigger' AND tbl_name = 'assets'
           AND name IN (SELECT value FROM json_each(:triggers))) AS triggers,
       (SELECT MAX(slot) FROM dedup_files) AS files
"""

_CHANGED = "SELECT asset_id, mark FROM dedup_changed"

_FILES_OF_ASSETS = """
SELECT slot, asset_id, method, words FROM dedup_files
 WHERE asset_id IN (SELECT value FROM json_each(?))
"""

_FILES_OF_SLOTS = """
SELECT slot, asset_id, method, words FROM dedup_files
 WHERE slot IN (SELECT value FROM json_each(?))
"""

_BUCKETS = """
SELECT key, members FROM dedup_blocks
 WHERE method = ? AND block = ? AND key IN (SELECT value FROM json_each(?))
"""

_FINGERPRINTS_OF = FINGERPRINTS_WITHIN.replace("{{FILES}}", "SELECT value FROM json_each(:ids)")

_UNKEPT = "UPDATE dedup_index SET version = 0 WHERE id = 1"
_KEPT_AT = "UPDATE dedup_index SET version = ? WHERE id = 1"
_FORGET_FILES = "DELETE FROM dedup_files"
_FORGET_BLOCKS = "DELETE FROM dedup_blocks"
_PUT_FILE = "INSERT OR REPLACE INTO dedup_files (slot, asset_id, method, words) VALUES (?, ?, ?, ?)"
_DROP_FILE = "DELETE FROM dedup_files WHERE slot = ?"
_PUT_BUCKET = (
    "INSERT OR REPLACE INTO dedup_blocks (method, block, key, members) VALUES (?, ?, ?, ?)"
)
_DROP_BUCKET = "DELETE FROM dedup_blocks WHERE method = ? AND block = ? AND key = ?"
#: Only at the mark read, so a file that moved again meanwhile stays listed for the next scan.
_TAKEN = "DELETE FROM dedup_changed WHERE asset_id = ? AND mark = ?"


@cache
def _member() -> np.dtype:
    import numpy as np

    return np.dtype([("word", "<u8"), ("slot", "<u4")])


@dataclass(frozen=True, slots=True)
class Words:
    """One method's comparable files in read order, and their words, a row each."""

    ids: list[str]
    words: np.ndarray


def comparable(rows: Sequence[Fingerprint]) -> dict[str, Words]:
    """What `Matcher.find` compares, by method: the same kinds, columns and widths."""
    found: dict[str, Words] = {}
    for kind in _KINDS:
        mine = [row for row in rows if row.media_type == kind.media_type]
        kept, words = _parsed([getattr(row, kind.method) for row in mine], kind.width)
        found[kind.method] = Words([mine[at].asset_id for at in kept.tolist()], words)
    return found


def _members(words: np.ndarray, slots: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Each file's words as bucket members, a frame repeated within one GIF once."""
    import numpy as np

    flat_slots = np.repeat(slots.astype(np.int64), words.shape[1])
    flat = np.ascontiguousarray(words).reshape(-1)
    if words.shape[1] == 1:
        return flat, flat_slots
    both = np.unique(np.stack([flat_slots, flat.view(np.int64)], axis=1), axis=0)
    return np.ascontiguousarray(both[:, 1]).view(np.uint64), both[:, 0]


@dataclass(frozen=True, slots=True)
class _Block:
    """One block's members ordered by bucket, then slot: the runs `matcher` searches."""

    words: np.ndarray
    slots: np.ndarray
    counts: np.ndarray
    starts: np.ndarray


def _block(keys: np.ndarray, words: np.ndarray, slots: np.ndarray) -> _Block:
    import numpy as np

    order = np.lexsort((words, slots, keys))
    counts = np.bincount(keys, minlength=_KEYS).astype(np.int64)
    return _Block(words[order], slots[order], counts, np.cumsum(counts) - counts)


def _packed(block: _Block, keys: np.ndarray) -> list[tuple[int, bytes]]:
    """These buckets as stored, empty for a bucket with no member left."""
    import numpy as np

    members = np.empty(len(block.words), dtype=_member())
    members["word"] = block.words
    members["slot"] = block.slots
    blob = members.tobytes()
    size = _member().itemsize
    return [
        (key, blob[start * size : (start + count) * size])
        for key, start, count in zip(
            keys.tolist(), block.starts[keys].tolist(), block.counts[keys].tolist(), strict=True
        )
    ]


def _unpacked(buckets: Sequence[tuple[int, bytes]]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Buckets as (key, word, slot) per member."""
    import numpy as np

    members = np.frombuffer(b"".join(blob for _, blob in buckets), dtype=_member())
    sizes = [len(blob) // _member().itemsize for _, blob in buckets]
    keys = np.repeat(np.array([key for key, _ in buckets], dtype=np.int64), sizes)
    return keys, members["word"].copy(), members["slot"].astype(np.int64)


def _joined(held: Mapping[int, bytes]) -> _Block:
    """Every bucket held, laid end to end in key order: the block a scan searches."""
    import numpy as np

    keys = sorted(held)
    members = np.frombuffer(b"".join(held[key] for key in keys), dtype=_member())
    counts = np.zeros(_KEYS, dtype=np.int64)
    counts[keys] = [len(held[key]) // _member().itemsize for key in keys]
    return _Block(
        members["word"].copy(), members["slot"].astype(np.int64), counts, np.cumsum(counts) - counts
    )


def _probe(
    block: _Block, words: np.ndarray, owners: np.ndarray, which: int, limit: int
) -> Iterator[tuple[np.ndarray, np.ndarray, np.ndarray, int]]:
    """(owner, member's slot, bits) for each member within `limit` of a probing word, a pair
    within two bits in an earlier block left to that block, so each is kept once; and how many
    were measured."""
    import numpy as np

    there = _lane(words, which)[:, None] ^ _block_masks()[None, :]
    at = np.broadcast_to(np.arange(len(words), dtype=np.int64)[:, None], there.shape)
    have = block.counts[there] > 0
    at, there = at[have], there[have]
    for mine, first, length in _batched(at, block.starts[there], block.counts[there]):
        ends = np.cumsum(length)
        total = int(ends[-1])
        theirs = _stepped(first, first[:-1] + length[:-1] - 1, ends, total, along=1)
        probing = _stepped(mine, mine[:-1], ends, total, along=0)
        apart = words[probing] ^ block.words[theirs]
        differing = np.bitwise_count(apart)
        keep = differing <= limit
        for earlier in range(which):
            keep &= np.bitwise_count(_lane(apart, earlier)) > _BLOCK_RADIUS
        yield (
            owners[probing[keep]],
            block.slots[theirs[keep]],
            differing[keep].astype(np.int64),
            total,
        )


@dataclass
class Edits:
    """What one scan changes in the index, written after its pairs are filed."""

    files: list[tuple[int, str, str, bytes]] = field(default_factory=list)
    dropped: list[tuple[int]] = field(default_factory=list)
    buckets: list[tuple[str, int, int, bytes]] = field(default_factory=list)
    emptied: list[tuple[str, int, int]] = field(default_factory=list)
    taken: list[tuple[str, int]] = field(default_factory=list)


@dataclass
class _Moved:
    """Where the changed files were indexed and where they are now, under their slots."""

    now: dict[str, Words]
    was: dict[str, Words]
    slots: dict[str, int]

    def slots_of(self, words: Words) -> np.ndarray:
        import numpy as np

        return np.array([self.slots[one] for one in words.ids], dtype=np.int64)

    def members(self, side: Mapping[str, Words], method: str) -> tuple[np.ndarray, np.ndarray]:
        """This method's changed files on one side as bucket members, none if it has none."""
        import numpy as np

        if method not in side:
            return np.zeros(0, dtype=np.uint64), np.zeros(0, dtype=np.int64)
        return _members(side[method].words, self.slots_of(side[method]))

    def keys(self, method: str, which: int) -> np.ndarray:
        """Every bucket this method's changed files are in, were in, or are measured against."""
        import numpy as np

        old, _ = self.members(self.was, method)
        new, _ = self.members(self.now, method)
        near = (_lane(new, which)[:, None] ^ _block_masks()[None, :]).reshape(-1)
        return np.unique(np.concatenate([_lane(old, which), near]))


def _wanted(moved: _Moved) -> dict[tuple[str, int], str]:
    """The buckets each block's read asks for, as the JSON list it binds."""
    return {
        (method, which): json.dumps(moved.keys(method, which).tolist())
        for method in sorted({*moved.now, *moved.was})
        for which in range(_BLOCKS)
    }


def _moved(now_rows: Sequence[Fingerprint], was_rows: Sequence[Row], top: int) -> _Moved:
    """The changed files as read now and as indexed before; a file new to the index gets a slot."""
    import numpy as np

    now = {method: words for method, words in comparable(now_rows).items() if words.ids}
    slots = {str(row["asset_id"]): int(row["slot"]) for row in was_rows}
    was: dict[str, Words] = {}
    for method in {str(row["method"]) for row in was_rows}:
        rows = [row for row in was_rows if row["method"] == method]
        blob = b"".join(bytes(row["words"]) for row in rows)
        held = np.frombuffer(blob, dtype="<u8").reshape(len(rows), -1).astype(np.uint64)
        was[method] = Words([str(row["asset_id"]) for row in rows], held)
    for words in now.values():
        for one in words.ids:
            if one not in slots:
                top += 1
                slots[one] = top
    return _Moved(now=now, was=was, slots=slots)


def _changed_files(moved: _Moved, edits: Edits) -> None:
    """The files rows: each changed file as it is indexed now, or gone from the index."""
    before = {
        one: (method, words.words[at].tobytes())
        for method, words in moved.was.items()
        for at, one in enumerate(words.ids)
    }
    staying: set[str] = set()
    for method, words in moved.now.items():
        for at, one in enumerate(words.ids):
            staying.add(one)
            row = (method, words.words[at].tobytes())
            if before.get(one) != row:
                edits.files.append((moved.slots[one], one, *row))
    edits.dropped.extend((moved.slots[one],) for one in before if one not in staying)


def _rebucket(moved: _Moved, method: str, which: int, rows: Sequence[Row], edits: Edits) -> _Block:
    """One block's buckets as read, each a changed file left or joined made again and written
    where it differs; returned whole, to be searched."""
    import numpy as np

    held = {int(row["key"]): bytes(row["members"]) for row in rows}
    old = moved.members(moved.was, method)
    new, owners = moved.members(moved.now, method)
    added = _lane(new, which)
    touched = np.unique(np.concatenate([_lane(old[0], which), added]))
    keys, words, slots = _unpacked([(key, held.get(key, b"")) for key in touched.tolist()])
    stays = ~np.isin(slots, np.array(sorted(moved.slots.values()), dtype=np.int64))
    block = _block(
        np.concatenate([keys[stays], added]),
        np.concatenate([words[stays], new]),
        np.concatenate([slots[stays], owners]),
    )
    for key, members in _packed(block, touched):
        if held.get(key, b"") == members:
            continue
        if members:
            held[key] = members
            edits.buckets.append((method, which, key, members))
        else:
            del held[key]
            edits.emptied.append((method, which, key))
    return _joined(held)


def _search(
    moved: _Moved, method: str, blocks: Sequence[_Block]
) -> tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    """Each pair of a changed file of this method and any indexed file, by slot, lower slot
    first where both changed: (prober, partner, bits) and how many were measured."""
    import numpy as np

    words = moved.now[method]
    probing, owners = _members(words.words, moved.slots_of(words))
    limit = NEAR_FRAME_BITS if method == _FRAMES else WIDEST[method]
    found: list[tuple[np.ndarray, np.ndarray, np.ndarray]] = [
        (np.zeros(0, np.int64), np.zeros(0, np.int64), np.zeros(0, np.int64))
    ]
    measured = 0
    for which, block in enumerate(blocks):
        for one, two, bits, total in _probe(block, probing, owners, which, limit):
            found.append((one, two, bits))
            measured += total
    one, two, bits = (np.concatenate([part[at] for part in found]) for at in range(3))
    changed = moved.slots_of(words)
    # A pair of two changed files is found from both sides; the lower slot keeps it.
    keep = (one != two) & ~(np.isin(two, changed) & (two < one))
    return one[keep], two[keep], bits[keep], measured


def _loops(
    candidates: Iterator[tuple[int, int]], words_of: Mapping[int, np.ndarray]
) -> list[tuple[int, int, int]]:
    """The GIF pairs `matcher` files: at least `NEAR_VIDEO_FRAMES` frames of each near a frame of
    the other, then within `WIDEST` by `_apart`."""
    import numpy as np

    found: list[tuple[int, int, int]] = []
    for one, two in candidates:
        first, second = words_of[one], words_of[two]
        agree = np.bitwise_count(first[:, None] ^ second[None, :]) <= NEAR_FRAME_BITS
        if min(int(agree.any(axis=1).sum()), int(agree.any(axis=0).sum())) < NEAR_VIDEO_FRAMES:
            continue
        differing = _apart(first, second)
        if differing <= WIDEST[_FRAMES]:
            found.append((one, two, differing))
    return found


@dataclass
class Compared:
    """What comparing the changed files found, before the pairs are named."""

    #: (slot, slot, method, distance) for stills and videos, a GIF's candidates apart.
    found: list[tuple[int, int, str, int]] = field(default_factory=list)
    loops: set[tuple[int, int]] = field(default_factory=set)
    edits: Edits = field(default_factory=Edits)
    measured: int = 0


def _compare(moved: _Moved, read: Mapping[tuple[str, int], Sequence[Row]]) -> Compared:
    """The index edits and the pairs of every changed file, off the loop."""
    result = Compared()
    _changed_files(moved, result.edits)
    for method in sorted({*moved.now, *moved.was}):
        blocks = [
            _rebucket(moved, method, which, read[method, which], result.edits)
            for which in range(_BLOCKS)
        ]
        if method not in moved.now:
            continue
        one, two, bits, measured = _search(moved, method, blocks)
        result.measured += measured
        if method == _FRAMES:
            result.loops.update(zip(one.tolist(), two.tolist(), strict=True))
            continue
        result.found.extend(
            (a, b, method, d)
            for a, b, d in zip(one.tolist(), two.tolist(), bits.tolist(), strict=True)
        )
    return result


def _whole(
    sets: Mapping[str, Words],
) -> tuple[list[tuple[int, str, str, bytes]], list[tuple[str, int, int, bytes]]]:
    """Every file row and bucket row of the index over these files, slots from one."""
    import numpy as np

    files: list[tuple[int, str, str, bytes]] = []
    buckets: list[tuple[str, int, int, bytes]] = []
    top = 0
    for method, words in sets.items():
        slots = np.arange(top + 1, top + 1 + len(words.ids), dtype=np.int64)
        top += len(words.ids)
        files.extend(
            (slot, one, method, words.words[at].tobytes())
            for at, (slot, one) in enumerate(zip(slots.tolist(), words.ids, strict=True))
        )
        members, owners = _members(words.words, slots)
        for which in range(_BLOCKS):
            block = _block(_lane(members, which), members, owners)
            occupied = np.flatnonzero(block.counts)
            buckets.extend((method, which, key, packed) for key, packed in _packed(block, occupied))
    return files, buckets


def _named(
    compared: Compared,
    loops: Sequence[tuple[int, int, int]],
    ids_of: Mapping[int, str],
    prints: Mapping[str, Fingerprint],
) -> list[Pair]:
    """The pairs found, by asset, the same bytes left out as `matcher` leaves them out."""
    every = [*compared.found, *((a, b, _FRAMES, d) for a, b, d in loops)]
    sides = [(prints.get(ids_of[a]), prints.get(ids_of[b]), method, d) for a, b, method, d in every]
    pairs = [
        _pair(one, two, method, d, gap=_length_gap(one, two) if method == "video_phash" else None)
        for one, two, method, d in sides
        # Gone since the list was read: its own removal is listed for the next scan.
        if one is not None and two is not None
    ]
    return [pair for pair in pairs if pair is not None]


class KeptIndex:
    """The index a scan keeps; `rows_read` counts the bucket rows read, which a test holds down."""

    def __init__(self, database: Database, reads: DuplicateReads) -> None:
        self._db = database
        self._reads = reads
        self.rows_read = 0
        self.measured = 0

    async def indexed(self) -> int | None:
        """The highest slot, about how many files the index holds, or None where it is not whole:
        never built, built by another version, or its triggers gone from `assets`."""
        row = await self._db.fetch_one(_KEPT, {"triggers": json.dumps(schema.MARK_TRIGGERS)})
        if row is None or row["version"] != INDEX_VERSION:
            return None
        if row["triggers"] != len(schema.MARK_TRIGGERS):
            return None
        return int(row["files"] or 0)

    async def changed(self) -> list[tuple[str, int]]:
        """The files listed as moved, with their marks: read before any fingerprint is."""
        return [
            (str(row["asset_id"]), int(row["mark"])) for row in await self._db.fetch_all(_CHANGED)
        ]

    async def rebuild(
        self, fingerprints: Sequence[Fingerprint], taken: Sequence[tuple[str, int]]
    ) -> None:
        """Build the index whole from these fingerprints, read after `taken` was."""
        sets = await asyncio.to_thread(comparable, fingerprints)
        files, buckets = await asyncio.to_thread(_whole, sets)
        await self._apply([(_UNKEPT, [()]), (_FORGET_FILES, [()]), (_FORGET_BLOCKS, [()])])
        for start in range(0, len(files), BUILT_PER_WRITE):
            await self._apply([(_PUT_FILE, files[start : start + BUILT_PER_WRITE])])
        for start in range(0, len(buckets), BUILT_PER_WRITE):
            await self._apply([(_PUT_BUCKET, buckets[start : start + BUILT_PER_WRITE])])
        await self._apply([(_TAKEN, list(taken)), (_KEPT_AT, [(INDEX_VERSION,)])])

    async def compare(
        self, taken: Sequence[tuple[str, int]], *, top: int
    ) -> tuple[list[Pair], Edits]:
        """The pairs of every listed file against everything indexed, and the edits that bring the
        index up to date; nothing is written. `top` is the highest slot, from `indexed`."""
        ids = json.dumps([one for one, _ in taken])
        now = await self._reads.fingerprints(within=(_FINGERPRINTS_OF, {"ids": ids}))
        was = await self._db.fetch_all(_FILES_OF_ASSETS, (ids,))
        moved = await asyncio.to_thread(_moved, now, was, top)
        read: dict[tuple[str, int], Sequence[Row]] = {}
        wanted = await asyncio.to_thread(_wanted, moved)
        for (method, which), keys in wanted.items():
            read[method, which] = await self._db.fetch_all(_BUCKETS, (method, which, keys))
            self.rows_read += len(read[method, which])
        compared = await asyncio.to_thread(_compare, moved, read)
        self.measured += compared.measured
        compared.edits.taken.extend(taken)
        ids_of = {slot: one for one, slot in moved.slots.items()}
        words_of = {
            ids_of_slot: words.words[at]
            for words in moved.now.values()
            for at, ids_of_slot in enumerate(moved.slots_of(words).tolist())
        }
        partners = sorted(
            {side for pair in compared.found for side in pair[:2]}
            | {side for pair in compared.loops for side in pair}
        )
        unknown = [slot for slot in partners if slot not in ids_of]
        if unknown:
            for row in await self._db.fetch_all(_FILES_OF_SLOTS, (json.dumps(unknown),)):
                ids_of[int(row["slot"])] = str(row["asset_id"])
                words_of[int(row["slot"])] = _words(row)
        loops = await asyncio.to_thread(_loops, iter(sorted(compared.loops)), words_of)
        named = sorted({ids_of[slot] for slot in partners})
        prints = {}
        if named:
            rows = await self._reads.fingerprints(
                within=(_FINGERPRINTS_OF, {"ids": json.dumps(named)})
            )
            prints = {row.asset_id: row for row in rows}
        return _named(compared, loops, ids_of, prints), compared.edits

    async def keep(self, edits: Edits) -> None:
        """Write a scan's edits and take its files off the list, in one write."""
        await self._apply(
            [
                (_DROP_FILE, edits.dropped),
                (_PUT_FILE, edits.files),
                (_DROP_BUCKET, edits.emptied),
                (_PUT_BUCKET, edits.buckets),
                (_TAKEN, edits.taken),
            ]
        )

    async def restore(self, missing: Sequence[str]) -> None:
        """Put back these mark triggers, gone from `assets` while the process ran; the index is
        built again by the next scan (`schema.restoring`)."""
        log.error("dedup.triggers_restored", missing=list(missing), at="scan")
        await self._apply([(statement, None) for statement in schema.restoring(missing)])

    async def _apply(self, work: Sequence[tuple[str, Sequence[Sequence[object]] | None]]) -> None:
        """The index's only writer, and its triggers' while a process runs. No screen draws the
        index, so nobody is told. Rows of None: the statement once, without values."""
        async with self._db.write() as connection:
            for statement, rows in work:
                if rows is None:
                    await connection.execute(statement)
                elif rows:
                    await connection.executemany(statement, rows)


def _words(row: Row) -> np.ndarray:
    import numpy as np

    return np.frombuffer(bytes(row["words"]), dtype="<u8").astype(np.uint64)
