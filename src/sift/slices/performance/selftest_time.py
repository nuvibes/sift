# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

from sift.slices.performance.budget import WHOLE_SHARES, Budget
from sift.slices.performance.selftest import LEVELS, planned_levels


def planned_rounds(cores: int, levels: Sequence[int] = LEVELS) -> int:
    return len(planned_levels(cores, levels))


def stage_lengths(budget: Budget, *, kind: str) -> dict[str, float]:
    if not budget.stages:
        return {}
    ends = [*(one.began for one in budget.stages[1:]), budget.clock()]
    return {
        f"{kind}.{one.name}": round(end - one.began, 1)
        for one, end in zip(budget.stages, ends, strict=True)
    }


def seconds_left(budget: Budget) -> float | None:
    return None if math.isinf(budget.seconds) else budget.left()


def estimated_left(budget: Budget, lengths: Mapping[str, float], *, kind: str) -> float | None:
    if not budget.stages:
        return None
    kept = {name: lengths.get(f"{kind}.{name}") for name in WHOLE_SHARES}
    current = budget.stages[-1]
    took = kept.get(current.name)
    if took is None:
        return None
    begun = {one.name for one in budget.stages}
    rest = max(0.0, took - (budget.clock() - current.began))
    return rest + sum(value or 0.0 for name, value in kept.items() if name not in begun)


def left_or_limit(budget: Budget, lengths: Mapping[str, float], *, kind: str) -> float | None:
    if kind not in lengths:
        return seconds_left(budget)
    return estimated_left(budget, lengths, kind=kind)
