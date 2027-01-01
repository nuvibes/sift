# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import itertools
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from enum import StrEnum
from functools import cache
from typing import TYPE_CHECKING

from sift.kernel.content import perceptual
from sift.kernel.content.duplicates import Fingerprint
from sift.kernel.media import MAX_DURATION_GAP_MS

if TYPE_CHECKING:
    import numpy as np

FRAME_HEX = 16

VIDEO_FRAMES = 30

VIDEO_HEX = FRAME_HEX * VIDEO_FRAMES

_IMAGE = "image"
_GIF = "gif"
_VIDEO = "video"

NEAR_FRAME_BITS = perceptual.NEAR_FRAME_BITS

NEAR_VIDEO_FRAMES = 24

_BLOCKS = 4
_BLOCK_BITS = 64 // _BLOCKS
_BLOCK_RADIUS = 2

BATCH_PAIRS = 1 << 18

LOOP_SIDES = 1 << 22

_PARSE_ROWS = 1 << 14

_BUCKETS_PER_STEP = 4096


class Accuracy(StrEnum):
    EXACT = "exact"

    HIGH = "high"

    MEDIUM = "medium"

    LOW = "low"


LEVELS: dict[str, dict[Accuracy, int]] = {
    "phash": {
        Accuracy.EXACT: 0,
        Accuracy.HIGH: 2,
        Accuracy.MEDIUM: 4,
        Accuracy.LOW: NEAR_FRAME_BITS,
    },
    "video_phash": {
        Accuracy.EXACT: 0,
        Accuracy.HIGH: 2,
        Accuracy.MEDIUM: 4,
        Accuracy.LOW: 6,
    },
    "videohash": {
        Accuracy.EXACT: 0,
        Accuracy.HIGH: 2,
        Accuracy.MEDIUM: 4,
        Accuracy.LOW: VIDEO_FRAMES - NEAR_VIDEO_FRAMES,
    },
}

WIDEST: dict[str, int] = {kind: table[Accuracy.LOW] for kind, table in LEVELS.items()}

DEFAULT_ACCURACY = Accuracy.MEDIUM

DEFAULT_MAX_DURATION_GAP_MS = MAX_DURATION_GAP_MS


@dataclass(frozen=True, slots=True)
class Pair:
    asset_a: str
    asset_b: str
    method: str
    distance: int
    duration_gap_ms: int | None = None


class Matcher:
    def __init__(self) -> None:
        self.comparisons = 0

    def find(self, fingerprints: Sequence[Fingerprint]) -> list[Pair]:
        stills = [row for row in fingerprints if row.media_type == _IMAGE]
        loops = [row for row in fingerprints if row.media_type == _GIF]
        scenes = [row for row in fingerprints if row.media_type == _VIDEO]
        return self._still_pairs(stills) + self._loop_pairs(loops) + self._scene_pairs(scenes)

    def _still_pairs(self, stills: Sequence[Fingerprint]) -> list[Pair]:
        kept, words = _parsed([row.phash for row in stills], FRAME_HEX)
        first, second, apart = self._near(words[:, 0], WIDEST["phash"])
        return _pairs(
            [stills[at] for at in kept.tolist()], first, second, apart, "phash", gaps=False
        )

    def _scene_pairs(self, scenes: Sequence[Fingerprint]) -> list[Pair]:
        kept, words = _parsed([row.video_phash for row in scenes], FRAME_HEX)
        first, second, apart = self._near(words[:, 0], WIDEST["video_phash"])
        return _pairs(
            [scenes[at] for at in kept.tolist()], first, second, apart, "video_phash", gaps=True
        )

    def _loop_pairs(self, loops: Sequence[Fingerprint]) -> list[Pair]:
        import numpy as np

        kept, words = _parsed([row.videohash for row in loops], VIDEO_HEX)
        gated = _loop_candidates(words)
        firsts: list[int] = []
        seconds: list[int] = []
        aparts: list[int] = []
        for one, two in gated:
            self.comparisons += 1
            differing = _apart(words[one], words[two])
            if differing <= WIDEST["videohash"]:
                firsts.append(one)
                seconds.append(two)
                aparts.append(differing)
        return _pairs(
            [loops[at] for at in kept.tolist()],
            np.array(firsts, dtype=np.int64),
            np.array(seconds, dtype=np.int64),
            np.array(aparts, dtype=np.int64),
            "videohash",
            gaps=False,
        )

    def _near(self, words: np.ndarray, limit: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        first, second, apart, compared = _near_pairs(words, limit)
        self.comparisons += compared
        return first, second, apart

    def _frames_apart(self, first: str, second: str) -> int | None:
        kept, words = _parsed([first, second], VIDEO_HEX)
        if len(kept) != 2:
            return None
        return _apart(words[0], words[1])


@cache
def _hex_digits() -> np.ndarray:
    import numpy as np

    table = np.full(256, 16, dtype=np.uint8)
    for digits in ("0123456789abcdef", "0123456789ABCDEF"):
        for value, digit in enumerate(digits):
            table[ord(digit)] = value
    return table


def _parsed(values: Sequence[str | None], width: int) -> tuple[np.ndarray, np.ndarray]:
    import numpy as np

    per_row = width // FRAME_HEX
    usable = [at for at, value in enumerate(values) if value is not None and len(value) == width]
    kept_parts: list[np.ndarray] = [np.zeros(0, dtype=np.int64)]
    word_parts: list[np.ndarray] = [np.zeros((0, per_row), dtype=np.uint64)]
    digits = _hex_digits()
    for start in range(0, len(usable), _PARSE_ROWS):
        rows = usable[start : start + _PARSE_ROWS]
        text = "".join(str(values[at]) for at in rows).encode("ascii", "replace")
        nibbles = digits[np.frombuffer(text, dtype=np.uint8).reshape(len(rows), width)]
        good = (nibbles < 16).all(axis=1)
        wide = nibbles[good].reshape(-1, per_row, FRAME_HEX).astype(np.uint64)
        words = np.zeros(wide.shape[:2], dtype=np.uint64)
        for at in range(FRAME_HEX):
            words = (words << np.uint64(4)) | wide[:, :, at]
        kept_parts.append(np.array(rows, dtype=np.int64)[good])
        word_parts.append(words)
    return np.concatenate(kept_parts), np.concatenate(word_parts)


@cache
def _block_masks() -> np.ndarray:
    import numpy as np

    masks = [0]
    for first in range(_BLOCK_BITS):
        masks.append(1 << first)
        masks.extend((1 << first) | (1 << second) for second in range(first + 1, _BLOCK_BITS))
    return np.array(masks, dtype=np.int64)


def _near_pairs(words: np.ndarray, limit: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    import numpy as np

    firsts: list[np.ndarray] = [np.zeros(0, dtype=np.int64)]
    seconds: list[np.ndarray] = [np.zeros(0, dtype=np.int64)]
    aparts: list[np.ndarray] = [np.zeros(0, dtype=np.int64)]
    compared = 0
    for block in range(_BLOCKS):
        for first, second, apart, measured in _block_pairs(words, block, limit):
            firsts.append(first)
            seconds.append(second)
            aparts.append(apart)
            compared += measured
    return np.concatenate(firsts), np.concatenate(seconds), np.concatenate(aparts), compared


def _lane(words: np.ndarray, block: int) -> np.ndarray:
    import numpy as np

    shifted = words >> np.uint64(block * _BLOCK_BITS)
    lane: np.ndarray = (shifted & np.uint64((1 << _BLOCK_BITS) - 1)).astype(np.int64)
    return lane


def _block_pairs(
    words: np.ndarray, block: int, limit: int
) -> Iterator[tuple[np.ndarray, np.ndarray, np.ndarray, int]]:
    import numpy as np

    index = np.int32 if len(words) < 1 << 31 else np.int64
    keys = _lane(words, block)
    order = np.argsort(keys, kind="stable").astype(index)
    ordered = words[order]
    counts = np.bincount(keys, minlength=1 << _BLOCK_BITS).astype(index)
    starts = (np.cumsum(counts) - counts).astype(index)
    occupied = np.flatnonzero(counts)
    masks = _block_masks()
    for at in range(0, len(occupied), _BUCKETS_PER_STEP):
        here = occupied[at : at + _BUCKETS_PER_STEP]
        there = here[:, None] ^ masks[None, :]
        mine = np.broadcast_to(here[:, None], there.shape)
        wanted = (there >= mine) & (counts[there] > 0)
        for run in _runs(mine[wanted], there[wanted], counts=counts, starts=starts):
            yield _measured(ordered, order, run, block, limit)


def _runs(
    here: np.ndarray, there: np.ndarray, *, counts: np.ndarray, starts: np.ndarray
) -> Iterator[tuple[np.ndarray, np.ndarray, np.ndarray]]:
    import numpy as np

    size = counts[here]
    ends = np.cumsum(size)
    position = np.repeat(starts[here] - (ends - size), size) + np.arange(
        int(ends[-1]) if len(ends) else 0, dtype=counts.dtype
    )
    alone = np.repeat(here == there, size)
    first = np.where(alone, position + 1, np.repeat(starts[there], size))
    last = np.repeat(starts[there] + counts[there], size)
    length = last - first
    some = length > 0
    yield from _batched(position[some], first[some], length[some])


def _batched(
    position: np.ndarray, first: np.ndarray, length: np.ndarray
) -> Iterator[tuple[np.ndarray, np.ndarray, np.ndarray]]:
    import numpy as np

    if len(length) and int(length.max()) > BATCH_PAIRS:
        cuts = -(-length // BATCH_PAIRS)
        run = np.repeat(np.arange(len(length)), cuts)
        part = (np.arange(len(run)) - np.repeat(np.cumsum(cuts) - cuts, cuts)) * BATCH_PAIRS
        position, first = position[run], first[run] + part
        length = np.minimum(BATCH_PAIRS, length[run] - part)
    batch = (np.cumsum(length, dtype=np.int64) - length) // BATCH_PAIRS
    bounds = [0, *(np.flatnonzero(np.diff(batch)) + 1).tolist(), len(length)]
    for begin, end in itertools.pairwise(bounds):
        if end > begin:
            yield position[begin:end], first[begin:end], length[begin:end]


def _measured(
    ordered: np.ndarray,
    order: np.ndarray,
    run: tuple[np.ndarray, np.ndarray, np.ndarray],
    block: int,
    limit: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    import numpy as np

    position, first, length = run
    ends = np.cumsum(length)
    total = int(ends[-1])
    theirs = _stepped(first, first[:-1] + length[:-1] - 1, ends, total, along=1)
    mine = _stepped(position, position[:-1], ends, total, along=0)
    differing = np.bitwise_count(ordered[mine] ^ ordered[theirs])
    hit = np.flatnonzero(differing <= limit)
    mine = mine[hit]
    theirs = theirs[hit]
    apart = ordered[mine] ^ ordered[theirs]
    fresh = np.ones(len(hit), dtype=bool)
    for earlier in range(block):
        fresh &= np.bitwise_count(_lane(apart, earlier)) > _BLOCK_RADIUS
    one = order[mine[fresh]].astype(np.int64)
    two = order[theirs[fresh]].astype(np.int64)
    return (
        np.minimum(one, two),
        np.maximum(one, two),
        differing[hit[fresh]].astype(np.int64),
        total,
    )


def _stepped(
    starts: np.ndarray, previous: np.ndarray, ends: np.ndarray, total: int, *, along: int
) -> np.ndarray:
    import numpy as np

    steps = np.full(total, along, dtype=starts.dtype)
    steps[0] = starts[0]
    steps[ends[:-1]] = starts[1:] - previous
    stepped: np.ndarray = np.cumsum(steps, dtype=starts.dtype)
    return stepped


def _loop_candidates(words: np.ndarray) -> list[tuple[int, int]]:
    import numpy as np

    count = len(words)
    owners = np.repeat(np.arange(count), VIDEO_FRAMES)
    flat = words.reshape(-1)
    pairs = np.unique(np.stack([owners, flat.view(np.int64)], axis=1), axis=0, return_counts=True)
    distinct, held = pairs
    owner = distinct[:, 0]
    frame = np.ascontiguousarray(distinct[:, 1]).view(np.uint64)
    load = np.zeros(count, dtype=np.int64)
    every: _Sides | None = _Sides(count, bounded=True)
    for first, second in _frame_hits(frame, owner):
        load += np.bincount(owner[first], minlength=count)
        load += np.bincount(owner[second], minlength=count)
        if every is not None:
            every.add(first, owner[second])
            every.add(second, owner[first])
            if every.over:
                every = None
    if every is not None:
        lookup = _enough(every.keys(), owner, held, count)
    else:
        lookup = set()
        for share in _shares(load):
            sides = _Sides(count, bounded=False)
            for first, second in _frame_hits(frame, owner):
                mine = share[owner[first]]
                sides.add(first[mine], owner[second[mine]])
                theirs = share[owner[second]]
                sides.add(second[theirs], owner[first[theirs]])
            lookup |= _enough(sides.keys(), owner, held, count)
    return sorted((a, b) for a, b in lookup if a < b and (b, a) in lookup)


def _frame_hits(frame: np.ndarray, owner: np.ndarray) -> Iterator[tuple[np.ndarray, np.ndarray]]:
    for block in range(_BLOCKS):
        for first, second, _, _ in _block_pairs(frame, block, NEAR_FRAME_BITS):
            across = owner[first] != owner[second]
            yield first[across], second[across]


class _Sides:
    def __init__(self, count: int, *, bounded: bool) -> None:
        self._count = count
        self._bounded = bounded
        self._parts: list[np.ndarray] = []
        self._held = 0
        self.over = False

    def add(self, frames: np.ndarray, others: np.ndarray) -> None:
        import numpy as np

        self._parts.append(frames.astype(np.int64) * self._count + others)
        self._held += len(frames)
        if self._held > 2 * LOOP_SIDES:
            kept = self.keys()
            self._parts, self._held = [kept], len(kept)
            if self._bounded and len(kept) > LOOP_SIDES:
                self.over = True
                self._parts, self._held = [], 0

    def keys(self) -> np.ndarray:
        import numpy as np

        keys: np.ndarray = np.unique(np.concatenate([np.zeros(0, dtype=np.int64), *self._parts]))
        return keys


def _enough(
    keys: np.ndarray, owner: np.ndarray, held: np.ndarray, count: int
) -> set[tuple[int, int]]:
    import numpy as np

    frames = keys // count
    spans = owner[frames] * count + keys % count
    together, where = np.unique(spans, return_inverse=True)
    covered = np.bincount(where.reshape(-1), weights=held[frames], minlength=len(together))
    enough = together[covered >= NEAR_VIDEO_FRAMES]
    return set(zip((enough // count).tolist(), (enough % count).tolist(), strict=True))


def _shares(load: np.ndarray) -> Iterator[np.ndarray]:
    import numpy as np

    share = (np.cumsum(load) - load) // LOOP_SIDES
    for one in np.unique(share).tolist():
        yield share == one


def _apart(first: np.ndarray, second: np.ndarray) -> int:
    import numpy as np

    agree = np.bitwise_count(first[:, None] ^ second[None, :]) <= NEAR_FRAME_BITS
    in_place = int(np.trace(agree))
    if in_place >= NEAR_VIDEO_FRAMES:
        return VIDEO_FRAMES - in_place
    as_a_set = min(_paired_off(agree.tolist()), _paired_off(agree.T.tolist()))
    return VIDEO_FRAMES - max(in_place, as_a_set)


def _paired_off(agree: list[list[bool]]) -> int:
    taken = [False] * VIDEO_FRAMES
    paired = 0
    for row in agree:
        for at, near in enumerate(row):
            if near and not taken[at]:
                taken[at] = True
                paired += 1
                break
    return paired


def _pairs(
    rows: Sequence[Fingerprint],
    first: np.ndarray,
    second: np.ndarray,
    apart: np.ndarray,
    method: str,
    *,
    gaps: bool,
) -> list[Pair]:
    import numpy as np

    order = np.lexsort((first, second))
    found: list[Pair] = []
    for one, two, bits in zip(
        first[order].tolist(), second[order].tolist(), apart[order].tolist(), strict=True
    ):
        gap = _length_gap(rows[one], rows[two]) if gaps else None
        pair = _pair(rows[one], rows[two], method, bits, gap=gap)
        if pair is not None:
            found.append(pair)
    return found


def _length_gap(first: Fingerprint, second: Fingerprint) -> int | None:
    if first.duration_ms is None or second.duration_ms is None:
        return None
    return abs(first.duration_ms - second.duration_ms)


def _pair(
    first: Fingerprint,
    second: Fingerprint,
    method: str,
    apart: int,
    *,
    gap: int | None = None,
) -> Pair | None:
    if first.identity == second.identity:
        return None
    asset_a, asset_b = sorted((first.asset_id, second.asset_id))
    return Pair(
        asset_a=asset_a, asset_b=asset_b, method=method, distance=apart, duration_gap_ms=gap
    )
