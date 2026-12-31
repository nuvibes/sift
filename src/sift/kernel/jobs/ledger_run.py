# SPDX-License-Identifier: AGPL-3.0-or-later
"""One family's run while it is going on: what it has counted so far, and the row it is kept as."""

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

#: A minute's seconds: stepped back, with work due, with another long pass's work due beside it;
#: and 1 where a job of the run was being worked in it (a paused pass has work due and none is).
STEPPED, DUE, BESIDE, WORKED = 0, 1, 2, 3
Minute = tuple[float, Counter[Key], list[float]]


def by_itself(one: Minute) -> bool:
    """Whether no other long pass had work due for most of this minute's work."""
    return 2 * one[2][BESIDE] <= one[2][DUE]


@dataclass
class Run:
    """One family's run, as it accumulates."""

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
    #: What a Build made, per product: files that got it, and the worker time. See `built`.
    products: dict[str, StageCount] = field(default_factory=dict)
    #: What the graphics card was doing when this was last written: `on`, `off`, `latched_off`, or
    #: empty from a process that had nothing to ask. Re-read on every flush rather than stamped at
    #: the start, because the one value worth having is the one that CHANGES mid-run: a card given
    #: up on halfway through a pass is the explanation for the second half being slower.
    accelerator: str = ""
    #: The user whose press this run is carrying out, or None while nobody's is. See `started`.
    requested_by: str | None = None
    #: Seconds of this run spent with the work stepped back, for either cause.
    stepped_seconds: float = 0.0
    #: Which products this run's jobs were for. See `started` and `_ADD_MADE_FOR`.
    made_for: set[str] = field(default_factory=set)
    #: When the first job for each product began and the last ended, in wall seconds: a run is
    #: shared, and a task's own part of it is from one to the other.
    spans: dict[str, tuple[int, int]] = field(default_factory=dict)
    #: Why its jobs failed, in plain words, with how many of each.
    ended_with: dict[str, int] = field(default_factory=dict)
    #: The files behind them, for the run's History line.
    failures: RunFailures = field(default_factory=RunFailures)
    #: The one file it was about, for the same line.
    only: OnlyFile = field(default_factory=OnlyFile)
    #: The newest files it finished, for the same line where it was about several.
    done: FilesDone = field(default_factory=FilesDone)
    #: Files its jobs brought into the library for the first time (`JobContext.arrived`). Said on
    #: a scan's line in History and not kept on the row: the line is where it is read.
    arrived: int = 0
    #: Failed jobs whose file is gone, said once on the run's last line (`JobFailedPermanently.expected`).
    gone: int = 0
    #: Which of them a PRESS asked for: the products of the jobs that carried somebody's press.
    #: What names a run made for several tasks' products after the one that was pressed. Not kept
    #: on the row: it is read once, when the run's line is written. See `Ledger.run_name`.
    pressed_for: set[str] = field(default_factory=set)
    #: The presses for named products it carries out, by the id of each one's top task, while they
    #: have work left; `pressed` once it had one.
    presses: set[str] = field(default_factory=set)
    pressed: bool = False
    #: Each minute's finished items by type and kind, and its seconds (`STEPPED` and the rest),
    #: for the pace.
    minutes: deque[Minute] = field(default_factory=lambda: deque(maxlen=MINUTES_KEPT))
    #: When its last job finished (`time.monotonic`), when it last said its time left, its words.
    last_done: float | None = None
    said_at: float | None = None
    said_words: tuple[object, ...] | None = None
    #: How often its time left held the finish (`time_left.score`), once it has ended.
    scored: dict[str, object] | None = None
    last_flushed: float = 0.0
    began: float = field(default_factory=lambda: time.monotonic())
    """When this run started, on the clock that only goes forwards.

    `started_at` is the wall clock and is what the row records; this is what the rate divides by.
    They are not interchangeable: the wall clock steps backwards whenever the machine resynchronises
    its time, and a window that can come out negative would make a pace of infinity."""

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
        """What its History line is told of a job's files; only a long pass writes one."""
        if self.family in LONG_PASSES:
            self.only.add(asset_id, units)
            self.done.add(asset_id, units, new=new)

    def spanned(self, products: Iterable[str]) -> None:
        """A job for these products began or ended now."""
        now = int(time.time())
        for one in products:
            self.spans[one] = (self.spans.get(one, (now, now))[0], now)

    def _products(self) -> dict[str, dict[str, int]]:
        made = {k: {"n": v.n, "ms": int(v.ms)} for k, v in self.products.items()}
        for key, (first, last) in self.spans.items():
            made.setdefault(key, {}).update({BEGAN: first, ENDED: last})
        return made

    def worked(self, now: float, seconds: float) -> None:
        """A job that ended `now` (`time.monotonic`) was being worked for these seconds."""
        since = (now - seconds - self.began) // 60
        for one in reversed(self.minutes):
            if one[0] < since:
                break
            one[2][WORKED] = 1.0

    def took_each(self) -> dict[str, float]:
        """The elapsed seconds a file of each kind took of this run, for the next run's price:
        fitted over its whole minutes at work, those with no other pass beside it where there are
        enough. Empty under `PACE_AT_LEAST` of them."""
        prices = {
            (ANY_KIND, kind): one.ms / 1000 / one.read
            for kind, one in self.files.items()
            if one.n > 0 and one.ms > 0
        }
        # The newest minute is still going.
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
        # The minutes count frames; a file of the kind is as many as this run's were.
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
