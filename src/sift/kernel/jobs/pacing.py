# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from sift.kernel.db import Row
from sift.kernel.jobs.run_records import TOOK, RunRecord

FEWEST_ITEMS = 20

STRETCH_ITEMS = 10

RUN_TO_RUN = 3.0**0.5


@dataclass(frozen=True, slots=True)
class Pace:
    items: int
    quick: float
    middle: float
    slow: float
    from_items: bool

    def priced(self, left: float, workers: int) -> Estimate:
        quick = left * self.quick / workers
        return Estimate(
            int(quick), int(max(left * self.slow / workers, quick)), self.items, workers
        )


@dataclass(frozen=True, slots=True)
class Estimate:
    quick_seconds: int
    slow_seconds: int
    items: int
    at_once: int
    floor: bool = False


@dataclass(frozen=True, slots=True)
class KindPrices:
    paces: dict[str, Pace]
    busy: float | None
    elapsed: dict[str, float] = field(default_factory=dict)


def priced(sample: Sequence[tuple[float, int]]) -> Pace | None:
    items = sum(weight for _cost, weight in sample)
    if items < FEWEST_ITEMS:
        return None
    stretches = _stretches(sample, STRETCH_ITEMS)
    middle = _mean(sample)
    return Pace(
        items=items,
        quick=min(*stretches, middle),
        middle=middle,
        slow=max(*stretches, middle),
        from_items=False,
    )


def _shares(kinds: Mapping[str, float] | None) -> dict[str, float]:
    wanted = {kind: float(n) for kind, n in (kinds or {}).items() if n > 0}
    total = sum(wanted.values())
    return {kind: n / total for kind, n in wanted.items()} if total > 0 else {}


def _quantile(sample: Sequence[tuple[float, int]], at: float) -> float:
    ordered = sorted(sample)
    total = sum(weight for _cost, weight in ordered)
    wanted = at * total
    seen = 0
    for cost, weight in ordered[:-1]:
        seen += weight
        if seen >= wanted:
            return cost
    return ordered[-1][0]


def _mean(sample: Sequence[tuple[float, int]]) -> float:
    total = sum(weight for _cost, weight in sample)
    return sum(cost * weight for cost, weight in sample) / total if total else 0.0


def _stretches(sample: Sequence[tuple[float, int]], size: int) -> list[float]:
    means: list[float] = []
    held: list[tuple[float, int]] = []
    count = 0
    for cost, weight in sample:
        held.append((cost, weight))
        count += weight
        if count >= size:
            means.append(_mean(held))
            held, count = [], 0
    return means or [_mean(sample)]


def _timed_runs(runs: Iterable[RunRecord], kind: str) -> list[list[int]]:
    return [
        [run.files_total, int(run.files[kind].get("n", 0)), int(run.files[kind][TOOK])]
        for run in runs
        if TOOK in run.files.get(kind, {})
    ]


def _took_each(timed: Iterable[Sequence[int]], at_once: int) -> float | None:
    for files, n, micros in timed:
        if n >= FEWEST_ITEMS and files >= 2 * max(1, at_once):
            return micros / 1e6
    return None


def _price_row(
    family: str, profile: str, kind: str, pace: Pace | None, runs: list[list[int]] | None = None
) -> tuple[object, ...]:
    figures = (None,) * 4 if pace is None else (pace.items, pace.quick, pace.middle, pace.slow)
    made = int(pace is not None and pace.from_items)
    return (family, profile, kind, *figures, made, json.dumps(runs or []))


def _pace_of_runs(runs: Iterable[RunRecord], since: int) -> Pace | None:
    sample = [
        (run.worker_ms / 1000 / run.files_total, run.files_total)
        for run in runs
        if run.started_at >= since and run.files_total > 0 and run.worker_ms > 0
    ]
    if sum(weight for _cost, weight in sample) < FEWEST_ITEMS:
        return None
    return Pace(
        items=sum(weight for _cost, weight in sample),
        quick=min(cost for cost, _weight in sample),
        middle=_mean(sample),
        slow=max(cost for cost, _weight in sample),
        from_items=False,
    )


def _kept_pace(row: Row | None) -> Pace | None:
    if row is None or row["items"] is None:
        return None
    return Pace(
        int(row["items"]),
        float(row["quick"]),
        float(row["middle"]),
        float(row["slow"]),
        from_items=bool(row["from_items"]),
    )


def _kept_kind_prices(kept: Mapping[str, Row], at_once: int) -> KindPrices:
    paces = {kind: row for kind, row in kept.items() if kind and not kind.startswith("*")}
    busy_ms = wall_ms = 0
    for files, worker_ms, seconds in json.loads(str(kept[""]["runs"])) if "" in kept else []:
        if seconds and files >= 2 * max(1, at_once):
            busy_ms += worker_ms
            wall_ms += seconds * 1000
    return KindPrices(
        paces={kind: found for kind, row in paces.items() if (found := _kept_pace(row))},
        busy=busy_ms / wall_ms if wall_ms > 0 else None,
        elapsed={
            kind: took
            for kind, row in paces.items()
            if (took := _took_each(json.loads(str(row["runs"])), at_once)) is not None
        },
    )
