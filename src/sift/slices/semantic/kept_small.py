# SPDX-License-Identifier: AGPL-3.0-or-later
"""Descriptions held a byte a number, for a library whose numbers do not fit in memory whole.

The rounding moves a distance by a few thousandths, so a ranking here is rough: it is taken deeper
than the page, and `kept.Kept` reads those rows' own numbers again to order them exactly.
"""

from __future__ import annotations

import math
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, ClassVar

import numpy as np
import numpy.typing as npt

from sift.slices.semantic.kept import Ranked, Ranking, Rows

#: One number of a unit vector, from -1 to 1, as a signed byte.
SCALE = 127.0

#: How much deeper than the page a rough ranking is taken, and never less deep than this.
DEEPER = 1.5
LEAST_DEEP = 400

#: Rows turned back into floats at a time: few enough to stay in the processor's cache.
PIECE = 256

#: Threads that read the rows of a large copy together, and the rows that make one worth it.
READERS = min(4, os.cpu_count() or 1)
ROWS_A_READER = 50_000


@dataclass(slots=True)
class SmallRows(Rows):
    """Rows of a quarter the size, ranked roughly."""

    number: ClassVar[type[np.generic]] = np.int8

    def stored(self, vectors: npt.NDArray[np.float32]) -> npt.NDArray[Any]:
        return np.clip(np.rint(vectors * SCALE), -SCALE, SCALE).astype(np.int8)

    def depth(self, want: int) -> int:
        return max(math.ceil(want * DEEPER), LEAST_DEEP)

    def ranking(
        self,
        query: npt.NDArray[np.float32],
        want: int,
        keep: npt.NDArray[np.bool_] | None = None,
    ) -> Ranking:
        """The `want` rows roughly nearest `query`, with the keys to read them again by."""
        size = self.size
        want = min(want, size if keep is None else int(keep.sum()))
        if want <= 0:
            return Ranking([], [])
        apart = self.squares[:size] + float(query @ query) - (2.0 / SCALE) * self._products(query)
        if keep is not None:
            apart[~keep] = np.inf
        rows = np.argpartition(apart, want - 1)[:want]
        rows = rows[np.lexsort((self.keys[rows], apart[rows]))]
        far = np.sqrt(np.maximum(apart[rows], 0.0))
        near: list[Ranked] = [
            (self.owners[row], int(self.moments[row]), float(one))
            for row, one in zip(rows, far, strict=True)
        ]
        return Ranking(near, [int(key) for key in self.keys[rows]])

    def _products(self, query: npt.NDArray[np.float32]) -> npt.NDArray[np.float32]:
        """Every row's product with `query`, a piece at a time, by several threads where large."""
        size = self.size
        found = np.empty(size, np.float32)

        def read(start: int, end: int) -> None:
            piece = np.empty((PIECE, self.width), np.float32)
            for first in range(start, end, PIECE):
                last = min(first + PIECE, end)
                floats = piece[: last - first]
                floats[:] = self.vectors[first:last]
                np.dot(floats, query, out=found[first:last])

        readers = min(READERS, size // ROWS_A_READER)
        if readers < 2:
            read(0, size)
            return found
        edges = [size * n // readers for n in range(readers + 1)]
        with ThreadPoolExecutor(readers, thread_name_prefix="sift-semantic-small") as threads:
            list(threads.map(read, edges[:-1], edges[1:]))
        return found
