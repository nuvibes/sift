# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np

KEY_SCHEME = 1

KEY_SHIFT = 12

CANDIDATE_KEYS = 5

KEYS_PER_SECOND = 0.2

CANDIDATE_LIMIT = 200

SECONDS_PER_VALUE = 1365 / 11025

WINDOW_SECONDS = 30.0
STEP_SECONDS = 15.0

MATCH = 0.25

_BITS = 32


@dataclass(frozen=True, slots=True)
class Match:
    ber: float
    offset_s: float
    windows: int
    matching: int
    short: bool

    @property
    def matches(self) -> bool:
        return self.ber < MATCH


def keys_of(values: Sequence[int]) -> set[int]:
    return {int(value) >> KEY_SHIFT for value in values}


def is_candidate(shared: int, first_ms: int, second_ms: int) -> bool:
    shorter_seconds = min(first_ms, second_ms) / 1000
    return shared >= max(CANDIDATE_KEYS, math.ceil(KEYS_PER_SECOND * shorter_seconds))


def as_array(values: Sequence[int]) -> np.ndarray:
    import numpy as np

    return np.asarray(values, dtype=np.uint32)


def _popcount_rows(x: np.ndarray) -> np.ndarray:
    import numpy as np

    return np.bitwise_count(x).sum(axis=1, dtype=np.int64)


def _best_offset(window: np.ndarray, reference: np.ndarray) -> tuple[float, int]:
    from numpy.lib.stride_tricks import sliding_window_view

    size = len(window)
    if len(reference) < size:
        ber, position = _best_offset(reference, window)
        return ber, -position
    views = sliding_window_view(reference, size)
    errors = _popcount_rows(views ^ window[None, :])
    best = int(errors.argmin())
    return float(errors[best]) / (_BITS * size), best


def compare(query: np.ndarray, reference: np.ndarray) -> Match:
    if not len(query) or not len(reference):
        return Match(ber=1.0, offset_s=0.0, windows=0, matching=0, short=False)
    width = round(WINDOW_SECONDS / SECONDS_PER_VALUE)
    step = round(STEP_SECONDS / SECONDS_PER_VALUE)
    short = len(query) < width
    starts = [0] if short else range(0, len(query) - width + 1, step)
    scored: list[tuple[float, float]] = []
    for start in starts:
        window = query if short else query[start : start + width]
        ber, position = _best_offset(window, reference)
        scored.append((ber, (position - start) * SECONDS_PER_VALUE))
    best_ber, best_offset = min(scored)
    return Match(
        ber=round(best_ber, 4),
        offset_s=round(best_offset, 1),
        windows=len(scored),
        matching=sum(1 for ber, _ in scored if ber < MATCH),
        short=short,
    )


def pair(first: np.ndarray, second: np.ndarray) -> Match:
    forward = compare(first, second)
    backward = compare(second, first)
    if backward.ber < forward.ber:
        return Match(
            ber=backward.ber,
            offset_s=-backward.offset_s or 0.0,
            windows=backward.windows,
            matching=backward.matching,
            short=backward.short,
        )
    return forward
