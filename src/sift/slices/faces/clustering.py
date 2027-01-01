# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Iterator, Sequence

import numpy as np

from sift.kernel.log import get_logger
from sift.slices.faces import tuning
from sift.slices.faces.models import Vector

log = get_logger(__name__)


_BLOCK_VALUES = 4_000_000

_LARGE_ISLAND = 4_000


def pairs_above(
    vectors: Sequence[Vector] | np.ndarray, *, floor: float
) -> Iterator[tuple[int, int]]:
    if len(vectors) == 0:
        return
    matrix = np.asarray(vectors, dtype=np.float32)
    count = len(matrix)
    band = max(1, _BLOCK_VALUES // max(count, 1))
    for start in range(0, count, band):
        stop = min(start + band, count)
        block = matrix[start:stop] @ matrix.T
        for offset, first in enumerate(range(start, stop)):
            ahead = block[offset, first + 1 :]
            for second in np.nonzero(ahead >= floor)[0]:
                yield first, first + 1 + int(second)


def _islands(count: int, pairs: Iterator[tuple[int, int]]) -> list[list[int]]:
    home = list(range(count))

    def root(index: int) -> int:
        while home[index] != index:
            home[index] = home[home[index]]
            index = home[index]
        return index

    for first, second in pairs:
        left, right = root(first), root(second)
        if left != right:
            home[max(left, right)] = min(left, right)

    gathered: dict[int, list[int]] = {}
    for index in range(count):
        gathered.setdefault(root(index), []).append(index)
    return [gathered[key] for key in sorted(gathered)]


def _merge(likeness: np.ndarray, *, join_above: float, most: int | None) -> list[list[int]]:
    count = len(likeness)
    groups: list[list[int]] = [[index] for index in range(count)]
    if count < 2:
        return groups

    scores = np.array(likeness, dtype=np.float64, copy=True)
    np.fill_diagonal(scores, -np.inf)
    sizes = np.ones(count, dtype=np.float64)
    alive = np.ones(count, dtype=bool)
    living = count

    closest = np.argmax(scores, axis=1)
    strength = scores[np.arange(count), closest]

    def look_again(at: int) -> None:
        closest[at] = int(np.argmax(scores[at]))
        strength[at] = scores[at, closest[at]]

    while living > 1:
        ranked = np.where(alive, strength, -np.inf)
        first = int(np.argmax(ranked))
        best = float(ranked[first])
        found = int(closest[first])
        first, second = min(first, found), max(first, found)

        if best < join_above and (most is None or living <= most):
            break

        kept, gone = sizes[first], sizes[second]
        blended = (kept * scores[first] + gone * scores[second]) / (kept + gone)
        scores[first] = blended
        scores[:, first] = blended
        scores[first, first] = -np.inf
        scores[first, second] = -np.inf
        scores[second, first] = -np.inf

        groups[first] = groups[first] + groups[second]
        sizes[first] = kept + gone
        alive[second] = False
        living -= 1
        scores[second, :] = -np.inf
        scores[:, second] = -np.inf

        look_again(first)
        for other in np.nonzero(alive)[0]:
            index = int(other)
            if index != first and closest[index] in (first, second):
                look_again(index)

    return [groups[index] for index in range(count) if alive[index]]


def agglomerate(
    vectors: Sequence[Vector] | np.ndarray, *, join_above: float, most: int | None = None
) -> list[list[int]]:
    if len(vectors) == 0:
        return []
    matrix = np.asarray(vectors, dtype=np.float32)

    if most is not None:
        return _merge(matrix @ matrix.T, join_above=join_above, most=most)

    groups: list[list[int]] = []
    for island in _islands(len(matrix), pairs_above(vectors, floor=join_above)):
        if len(island) == 1:
            groups.append(list(island))
            continue
        if len(island) >= _LARGE_ISLAND:
            log.info("faces.cluster.large_island", faces=len(island))
        members = np.asarray(island, dtype=np.intp)
        block = matrix[members]
        for found in _merge(block @ block.T, join_above=join_above, most=None):
            groups.append([island[position] for position in found])

    groups.sort(key=min)
    return groups


def pile_up(
    vectors: Sequence[Vector] | np.ndarray, *, join_above: float = tuning.PILE_JOIN
) -> list[list[int]]:
    return agglomerate(vectors, join_above=join_above)


def nearest_pile(
    vector: Vector, centroids: Sequence[Vector], *, join_above: float = tuning.PILE_JOIN
) -> int | None:
    if not centroids:
        return None
    matrix = np.asarray(centroids, dtype=np.float32)
    scores = matrix @ np.asarray(vector, dtype=np.float32)
    best = int(scores.argmax())
    return best if float(scores[best]) >= join_above else None


def nearest_piles(
    vectors: Sequence[Vector],
    centroids: Sequence[Vector] | np.ndarray,
    *,
    join_above: float = tuning.PILE_JOIN,
) -> list[int | None]:
    if not vectors:
        return []
    if len(centroids) == 0:
        return [None] * len(vectors)
    scores = np.asarray(vectors, dtype=np.float32) @ np.asarray(centroids, dtype=np.float32).T
    best = scores.argmax(axis=1)
    return [
        int(index) if float(scores[row, index]) >= join_above else None
        for row, index in enumerate(best)
    ]


def carry_identities(
    previous: Sequence[Vector] | np.ndarray,
    current: Sequence[Vector] | np.ndarray,
    *,
    join_above: float = tuning.PILE_JOIN,
) -> dict[int, int]:
    if len(previous) == 0 or len(current) == 0:
        return {}
    scores = np.asarray(current, dtype=np.float32) @ np.asarray(previous, dtype=np.float32).T
    rows, columns = np.nonzero(scores >= join_above)
    order = np.argsort(scores[rows, columns], kind="stable")[::-1]
    carried: dict[int, int] = {}
    used: set[int] = set()
    for row, column in zip(rows[order].tolist(), columns[order].tolist(), strict=True):
        if row in carried or column in used:
            continue
        carried[row] = column
        used.add(column)
    return carried


def worth_showing(size: int) -> bool:
    return size >= tuning.MIN_PILE_SIZE
