# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import time
from collections import Counter, deque
from collections.abc import Iterable
from dataclasses import dataclass, field

from sift.kernel.jobs.families import LONG_PASSES, Family
from sift.kernel.jobs.ledger_counts import FileCount, StageCount
from sift.kernel.jobs.ledger_store import MINUTES_KEPT, STEPPED_BACK
from sift.kernel.jobs.run_failures import FilesDone, OnlyFile, RunFailures
from sift.kernel.jobs.run_records import BEGAN, ENDED, TOOK
from sift.kernel.jobs.time_left import (
    ANY_KIND,
    FIT_FEWEST,
    PACE_AT_LEAST,
    Key,
    fitted_elapsed,
)

STEPPED, DUE, BESIDE, WORKED = 0, 1, 2, 3
Minute = tuple[float, Counter[Key], list[float]]


def by_itself(one: Minute) -> bool:
    return 2 * one[2][BESIDE] <= one[2][DUE]


@dataclass
class Run:
    id: str
    family: Family
    started_at: int
    machine: str
    profile: str
    version: str
    settings: dict[str, object] = field(default_factory=dict)
    finished_at: int | None = None
    stopped: bool = False
    jobs_done: int = 0
    jobs_failed: int = 0
    worker_ms: float = 0.0
    files: dict[str, FileCount] = field(default_factory=dict)
    stages: dict[str, StageCount] = field(default_factory=dict)
    products: dict[str, StageCount] = field(default_factory=dict)
    accelerator: str = ""
    requested_by: str | None = None
    stepped_seconds: float = 0.0
    made_for: set[str] = field(default_factory=set)
    spans: dict[str, tuple[int, int]] = field(default_factory=dict)
    ended_with: dict[str, int] = field(default_factory=dict)
    failures: RunFailures = field(default_factory=RunFailures)
    only: OnlyFile = field(default_factory=OnlyFile)
    done: FilesDone = field(default_factory=FilesDone)
    arrived: int = 0
    gone: int = 0
    pressed_for: set[str] = field(default_factory=set)
    presses: set[str] = field(default_factory=set)
    pressed: bool = False
    minutes: deque[Minute] = field(default_factory=lambda: deque(maxlen=MINUTES_KEPT))
    last_done: float | None = None
    said_at: float | None = None
    said_words: tuple[object, ...] | None = None
    scored: dict[str, object] | None = None
    last_flushed: float = 0.0
    began: float = field(default_factory=lambda: time.monotonic())

    @property
    def seconds(self) -> int | None:
        if self.finished_at is None:
            return None
        return max(0, self.finished_at - self.started_at)

    @property
    def files_total(self) -> int:
        return sum(one.n for one in self.files.values())

    @property
    def bytes_total(self) -> int:
        return sum(one.bytes for one in self.files.values())

    def finished_file(self, asset_id: str | None, units: int, *, new: bool) -> None:
        if self.family in LONG_PASSES:
            self.only.add(asset_id, units)
            self.done.add(asset_id, units, new=new)

    def spanned(self, products: Iterable[str]) -> None:
        now = int(time.time())
        for one in products:
            self.spans[one] = (self.spans.get(one, (now, now))[0], now)

    def _products(self) -> dict[str, dict[str, int]]:
        made = {k: {"n": v.n, "ms": int(v.ms)} for k, v in self.products.items()}
        for key, (first, last) in self.spans.items():
            made.setdefault(key, {}).update({BEGAN: first, ENDED: last})
        return made

    def worked(self, now: float, seconds: float) -> None:
        since = (now - seconds - self.began) // 60
        for one in reversed(self.minutes):
            if one[0] < since:
                break
            one[2][WORKED] = 1.0

    def took_each(self) -> dict[str, float]:
        prices = {
            (ANY_KIND, kind): one.ms / 1000 / one.read
            for kind, one in self.files.items()
            if one.n > 0 and one.ms > 0
        }
        whole = [one for one in list(self.minutes)[:-1] if one[2][WORKED]]
        alone = [one for one in whole if by_itself(one)]
        rows = []
        for _index, done, seconds in alone if len(alone) >= FIT_FEWEST else whole:
            counts: Counter[Key] = Counter()
            for (_type, kind), n in done.items():
                counts[(ANY_KIND, kind)] += n
            rows.append((counts, seconds[DUE]))
        fit = fitted_elapsed(rows, prices, max(1, len(rows)))
        if fit is None or fit.busy < PACE_AT_LEAST:
            return {}
        return {
            kind: fit.elapsed[(any_type, kind)] * self.files[kind].read / self.files[kind].n
            for any_type, kind in prices
        }

    def _files(self) -> dict[str, dict[str, int]]:
        took = self.took_each()
        return {
            kind: {"n": one.n, "bytes": one.bytes, "ms": int(one.ms)}
            | ({TOOK: round(took[kind] * 1e6)} if kind in took else {})
            for kind, one in self.files.items()
        }

    def as_row(self, now: int) -> tuple[object, ...]:
        return (
            self.id,
            self.family.value,
            self.started_at,
            now,
            self.finished_at,
            1 if self.stopped else 0,
            self.jobs_done,
            self.jobs_failed,
            int(self.worker_ms),
            json.dumps(self._files()),
            json.dumps({k: {"n": v.n, "ms": int(v.ms)} for k, v in self.stages.items()}),
            self.machine,
            self.profile,
            json.dumps(
                {**self.settings, STEPPED_BACK: int(self.stepped_seconds)}
                if self.stepped_seconds >= 1
                else self.settings
            ),
            self.version,
            json.dumps(self._products()),
            self.accelerator,
            self.requested_by,
            json.dumps(sorted(self.made_for)),
            json.dumps(self.ended_with) if self.ended_with else None,
        )
