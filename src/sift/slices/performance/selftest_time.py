# SPDX-License-Identifier: AGPL-3.0-or-later
"""How many rounds a run here can publish, how long each of its stages took, and its time left."""

from __future__ import annotations

import math
from collections.abc import Sequence

from sift.slices.performance.budget import Budget
from sift.slices.performance.selftest import LEVELS, planned_levels


def planned_rounds(cores: int, levels: Sequence[int] = LEVELS) -> int:
    """How many encode widths a run here reads in turns."""
    return len(planned_levels(cores, levels))


def stage_lengths(budget: Budget, *, kind: str) -> dict[str, float]:
    """How long each stage begun took, under `kind`'s keys: to the next one's start, the last to now."""
    if not budget.stages:
        return {}
    ends = [*(one.began for one in budget.stages[1:]), budget.clock()]
    return {
        f"{kind}.{one.name}": round(end - one.began, 1)
        for one, end in zip(budget.stages, ends, strict=True)
    }


def seconds_left(budget: Budget) -> float | None:
    """The run's time left: to its fixed end, so it only ever counts down. None with no end."""
    return None if math.isinf(budget.seconds) else budget.left()
