# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the ledger's runs say about the work left: the open run's rate, and a pass's price."""

from __future__ import annotations

import json
import time
from collections import Counter, deque
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence

from sift.kernel.db import Database, Row
from sift.kernel.jobs import time_left
from sift.kernel.jobs.families import LONG_PASSES, Family, products_of
from sift.kernel.jobs.ledger_counts import Timed
from sift.kernel.jobs.ledger_run import DUE, STEPPED, Run, by_itself
from sift.kernel.jobs.ledger_store import (
    _LAST_RUNS_OF_FAMILY,
    _PER_ITEM_SECONDS,
    _PRICES_OF,
    _RUNS_FOR_KIND,
    _RUNS_FOR_KINDS,
    _SAY,
    KIND_OVER_RUNS,
    PACE_OVER_RUNS,
    STEPPED_BACK_PRICED,
)
from sift.kernel.jobs.ledger_store import BUILD_STAGE_PREFIX as BUILD_STAGE_PREFIX
from sift.kernel.jobs.ledger_store import PACE_OVER_ITEMS as PACE_OVER_ITEMS
from sift.kernel.jobs.pacing import FEWEST_ITEMS as FEWEST_ITEMS
from sift.kernel.jobs.pacing import RUN_TO_RUN as RUN_TO_RUN
from sift.kernel.jobs.pacing import STRETCH_ITEMS as STRETCH_ITEMS
from sift.kernel.jobs.pacing import Estimate as Estimate
from sift.kernel.jobs.pacing import KindPrices as KindPrices
from sift.kernel.jobs.pacing import Pace as Pace
from sift.kernel.jobs.pacing import (
    _kept_kind_prices,
    _kept_pace,
    _mean,
    _pace_of_runs,
    _quantile,
    _shares,
    _stretches,
    _timed_runs,
    _took_each,
)
from sift.kernel.jobs.pacing import priced as priced
from sift.kernel.jobs.run_records import LAST_RUN_FOR_PRODUCTS as LAST_RUN_FOR_PRODUCTS
from sift.kernel.jobs.run_records import RunRecord as RunRecord
from sift.kernel.jobs.run_records import run_record
from sift.kernel.jobs.time_left import (
    ANY_KIND,
    FEWEST_PRICED,
    Key,
    Rate,
    Throughput,
)
from sift.kernel.log import get_logger

log = get_logger(__name__)

#: The end given a stretch still open: later than any job.
_OPEN_SPAN = 1 << 62


class Estimates:
    """What the ledger's runs, open and kept, price the remaining work at, and what it said of it."""

    _db: Database
    _profile: str
    _families: dict[str, Family]
    _open: dict[Family, Run]
    _priced: dict[Key, deque[Timed]]
    _priced_alone: dict[Key, deque[Timed]]
    _throughput: dict[Family, Throughput]
    _tasks: time_left.TaskPace
    _spans: deque[list[int | None]]
    _settings_changed_at: int | None
    first_prices: Callable[[], Awaitable[Mapping[str, float]]] | None

    def open_run(self, family: Family) -> Run | None:
        return self._open.get(family)

    def run_making(self, family: Family) -> Run | None:
        """The pass's open run, else the open one of another whose tasks make its products too:
        Generate's task for a file makes its fingerprint beside its pictures."""
        products = products_of(family)
        others = (one for one in self._open.values() if any(key in one.spans for key in products))
        return self._open.get(family) or next(others, None)

    def made_since(self, moment: float) -> set[str]:
        """The products of the open runs a job for which began or ended since this moment (wall
        seconds): one task makes several, and its type names none of them."""
        return {
            product
            for run in self._open.values()
            for product, (_began, last) in run.spans.items()
            if last >= int(moment)
        }

    def prices(self, *, alone: bool = False) -> dict[Key, float]:
        """Seconds a worker spent on one frame an item read (`frames_read`; a picture is one), by
        type and kind, where enough items were timed; `alone`, of those finished with no read
        going beside them. Of items left, each counts as the frames it will read."""
        return {
            key: sum(job.seconds for job in one) / sum(job.frames for job in one)
            for key, one in (self._priced_alone if alone else self._priced).items()
            if sum(job.files for job in one) >= FEWEST_PRICED
        }

    def timed(self, job_type: str) -> list[float]:
        """The seconds a worker spent on a frame of each of the type's newest items, however few."""
        return [job.seconds / job.frames for job in self._priced.get((job_type, ANY_KIND), ())]

    def frames_each(self, item: Key) -> float:
        """The mean frames the newest items of this type and kind read, 1 before any."""
        found = self._priced.get(item, ())
        return sum(job.frames for job in found) / sum(job.files for job in found) if found else 1.0

    def throughput(self, family: Family) -> Throughput:
        return self._throughput.setdefault(family, Throughput())

    def rate(
        self,
        family: Family,
        of: int = time_left.ITEMS,
        over: float = time_left.RATE_OVER,
        *,
        filling: bool = True,
    ) -> Rate | None:
        """What the family's work has finished per second it had work due over its newest `over`
        busy seconds, or None. See `Throughput.rate` for `filling`."""
        found = self._throughput.get(family)
        return None if found is None else found.rate(time.monotonic(), of, over, filling=filling)

    def ready_in(self, family: Family) -> float | None:
        """Seconds until the family's rate is quoted, or None. See `Throughput.ready_in`."""
        return self.throughput(family).ready_in(time.monotonic())

    def life(self, family: Family) -> float | None:
        """Seconds the family's open run has gone, or None with none open."""
        run = self._open.get(family)
        return None if run is None else time.monotonic() - run.began

    def stopped_for(self, family: Family) -> float | None:
        """Seconds since the family's open run last finished a job, or None with none open."""
        run = self._open.get(family)
        if run is None:
            return None
        return time.monotonic() - (run.began if run.last_done is None else run.last_done)

    def realized(self, family: Family, prices: Mapping[Key, float], within: float) -> float | None:
        """Worker seconds of work the family's run finished per unpaused second, over whole
        minutes back from now covering at most `within`."""
        run = self._open.get(family)
        if run is None:
            return None
        gone = time.monotonic() - run.began
        first = max(0, int(-(-(gone - within) // 60)))
        minutes = [one for one in run.minutes if one[0] >= first]
        unpaused = gone - first * 60 - sum(one[2][STEPPED] for one in minutes)
        if unpaused < 60:
            return None
        done = sum(
            n * prices.get(key, prices.get((key[0], ANY_KIND), 0.0))
            for one in minutes
            for key, n in one[1].items()
        )
        return done / unpaused if done > 0 else None

    def fitted(
        self,
        family: Family,
        prices: Mapping[Key, float],
        within: float = time_left.PACE_AT_LEAST,
        job_type: str | None = None,
    ) -> time_left.Fit | None:
        """What an item of each key costs in the family's open run (of `job_type` alone where
        given), fitted to its newest whole minutes at the pace of those covering `within`
        (`time_left.fitted_elapsed`); None before any. A kind that keeps fewer workers busy takes
        more of the pass's time than its worker seconds say. Once it has gone by itself again for
        most of the newest minutes, those with another pass's work beside it are left out, where
        there are enough without: all went slower in them, and none of what is left will."""
        run = self._open.get(family)
        if run is None:
            return None
        whole = int((time.monotonic() - run.began) // 60)
        held = {one[0]: one for one in run.minutes}
        minutes: list[tuple[Mapping[Key, float], float]] = []
        alone: list[bool] = []
        for index in range(max(0, whole - time_left.FIT_OVER), whole):
            one = held.get(index)
            if one is None:
                continue
            counts: Mapping[Key, float] = one[1]
            if job_type is not None:
                counts = {key: n for key, n in counts.items() if key[0] == job_type}
            # Its seconds with work due, as the pace counts them.
            minutes.append((counts, one[2][DUE]))
            alone.append(by_itself(one))
        now = alone[-time_left.FIT_HELD :]
        if sum(alone) >= time_left.FIT_FEWEST and 2 * sum(now) > len(now):
            minutes = [one for one, quiet in zip(minutes, alone, strict=True) if quiet]
        return time_left.fitted_elapsed(minutes, prices, max(1, int(-(-within // 60))))

    def quicker_alone(self, family: Family, prices: Mapping[Key, float]) -> float | None:
        """How many times faster the family's items go by themselves than beside the pass going
        with them now, by its open run's minutes of each; None while it goes by itself, or with
        under `time_left.PACE_AT_LEAST` of either."""
        run = self._open.get(family)
        found = self.fitted(family, prices)
        if run is None or found is None:
            return None
        whole = [one for one in list(run.minutes)[-time_left.FIT_OVER - 1 : -1] if one[2][DUE] > 0]
        if 2 * sum(map(by_itself, whole[-time_left.FIT_HELD :])) > time_left.FIT_HELD:
            return None

        def a_second(quiet: bool) -> float | None:
            """The items done a second of those minutes, each counted as the seconds it takes."""
            mine = [one for one in whole if by_itself(one) is quiet]
            busy = sum(one[2][DUE] for one in mine)
            if busy < time_left.PACE_AT_LEAST:
                return None
            took = found.elapsed
            return sum(n * took.get(key, 0.0) for one in mine for key, n in one[1].items()) / busy

        alone, beside = a_second(True), a_second(False)
        return max(1.0, alone / beside) if alone and beside else None

    def type_seconds(
        self, family: Family, left: Mapping[Key, float], prices: Mapping[Key, float], within: float
    ) -> dict[str, float]:
        """The seconds each type's items `left` take at what it finished over the newest whole
        minutes covering `within`, each kind at its fitted share of the type's time; a type with
        under `time_left.PACE_AT_LEAST` of them, or a kind with no price, is not timed."""
        out: dict[str, float] = {}
        for job_type in {key[0] for key, n in left.items() if n > 0}:
            found = self.fitted(family, prices, within, job_type)
            if found is None or found.busy < time_left.PACE_AT_LEAST:
                continue
            mine = {key: n for key, n in left.items() if key[0] == job_type}
            took = time_left.work(mine, found.elapsed)
            if took is not None:
                out[job_type] = took
        return out

    def kinds_done(
        self, family: Family, within: float = time_left.RATE_OVER, *, frames: bool = False
    ) -> dict[str, float]:
        """The family's tasks finished by kind of file, or the `frames` they read, over the
        minutes its rate is read over."""
        found = self._throughput.get(family)
        return {} if found is None else found.kinds(time.monotonic(), within, frames=frames)

    def hours_explained(
        self, family: Family, job_type: str, prices: Mapping[Key, float], hours: int
    ) -> list[float]:
        """For each of the run's newest `hours`, newest first and back to one with under
        `time_left.PACE_AT_LEAST` of it or none of the type: the seconds its items of `job_type`
        take at their fitted prices, over the seconds it took. Hours of other mixes at one pace
        are alike here, where their items a second are not. Back to where another pass's work
        beside it began or ended, too: the pace moved there for that."""
        found = self.fitted(family, prices, job_type=job_type)
        out: list[float] = []
        now_alone: bool | None = None
        for hour in range(hours if found is not None else 0):
            done = self._done(family, 3600.0, ending=3600.0 * hour)
            if done is None or done[1] < time_left.PACE_AT_LEAST:
                break
            if now_alone is None:
                now_alone = done[2]
            if done[2] is not now_alone:
                break
            mine = {key: float(n) for key, n in done[0].items() if key[0] == job_type}
            took, _whole = time_left.priced_part(mine, found.elapsed if found else {})
            if took <= 0:
                break
            out.append(took / done[1])
        return out

    def _done(
        self, family: Family, within: float, ending: float = 0.0
    ) -> tuple[Counter[Key], float, bool] | None:
        """The items the family's run finished, by type and kind, over whole minutes covering at
        most `within` back from `ending` seconds ago (now: to this moment), the unpaused seconds
        they cover, and whether most went with no other pass beside them; None under a minute."""
        run = self._open.get(family)
        if run is None:
            return None
        upto = time.monotonic() - run.began - ending
        first = max(0, int(-(-(upto - within) // 60)))
        last = int(upto // 60) if ending else None
        minutes = [
            one for one in run.minutes if one[0] >= first and (last is None or one[0] < last)
        ]
        covered = (upto if last is None else last * 60) - first * 60
        unpaused = covered - sum(one[2][STEPPED] for one in minutes)
        if unpaused < 60:
            return None
        done: Counter[Key] = Counter()
        for one in minutes:
            done.update(one[1])
        return done, unpaused, 2 * sum(map(by_itself, minutes)) >= len(minutes)

    async def said(
        self,
        family: Family,
        quick: int | None,
        slow: int | None,
        window: tuple[int, int] | None,
        left: int,
        *,
        done: int = 0,
        pace: float | None = None,
        work: float | None = None,
        freed: float | None = None,
        seconds: float | None = None,
        read: float | None = None,
        at_least: bool = False,
        measuring: bool = False,
        files_left: int | None = None,
    ) -> None:
        """A live run's row's words, each change and once a minute: a `ledger.said` line with its
        figures, and a minute's window for the score (none: stopped; a floor or still measuring is
        not scored). `pace`: worker seconds a second priced at; `work`: worker seconds left;
        `freed`: what the read's end hands the pass; `done`: files with the work; `seconds`: the
        figure before range and steadying; `read`: the read's seconds left; `files_left`: its files
        (`left` counts each product a file lacks). It adds `each`, the run's wall seconds a file:
        `files_left` times `each` checks the range."""
        run = self._open.get(family)
        now = time.monotonic()
        words = (window, at_least, measuring)
        minute = run is not None and (run.said_at is None or now - run.said_at >= 60)
        if run is None or (not minute and words == run.said_words):
            return
        run.said_words, run.said_at = words, now if minute else run.said_at
        low, high = window if window is not None else (None, None)
        # Nothing left (a rescan that found nothing) is done, not stalled.
        stalled = window is None and not (at_least or measuring or left == 0 == (files_left or 0))
        # The run's own wall seconds a file so far, the pool's sharing in it: its range's check.
        files = run.files_total
        each = (now - run.began) / files if files else None
        log.info(
            "ledger.said",
            family=family.value,
            run_id=run.id,
            quick=quick,
            slow=slow,
            low=low,
            high=high,
            left=left,
            files_left=files_left,
            done=done,
            pace=None if pace is None else round(pace, 3),
            work=None if work is None else int(work),
            freed=None if freed is None else round(freed, 3),
            seconds=None if seconds is None else int(seconds),
            read=None if read is None else int(read),
            each=None if each is None else round(each, 3),
            at_least=at_least,
            stalled=stalled,
        )
        if at_least or measuring or not minute:
            return
        await self._db.execute(
            _SAY, (run.id, int(time.time()), quick, slow, low, high, left, int(stalled))
        )

    async def pace(self, family: Family, job_types: Sequence[str]) -> Pace | None:
        """What one item of this family's work costs on this machine, or None when nothing can say.

        From the job rows when their whole-second clock can resolve the median item; otherwise from
        the runs' `worker_ms`, a mean per run, so one run is one figure (`Pace.from_items` False).
        Either sample needs `FEWEST_ITEMS` and stops at the last settings change.
        """
        if job_types:
            sample = await self._item_costs(job_types)
            items = sum(weight for _cost, weight in sample)
            # The median decides whether the whole-second clock can resolve these items at all.
            if items >= FEWEST_ITEMS and _quantile(sample, 0.5) >= 1.0:
                stretches = _stretches(sample, STRETCH_ITEMS)
                return Pace(
                    items=items,
                    quick=min(stretches),
                    middle=_mean(sample),
                    slow=max(stretches),
                    from_items=True,
                )
        return await self._pace_from_runs(family)

    async def _item_costs(self, job_types: Sequence[str]) -> list[tuple[float, int]]:
        """The per-item seconds of the last few hundred finished jobs of these types, with the
        number of items each row covered."""
        spans = [[start, _OPEN_SPAN if end is None else end] for start, end in self._spans]
        rows = await self._db.fetch_all(
            _PER_ITEM_SECONDS,
            (
                json.dumps(sorted(job_types)),
                self._settings_changed_at or 0,
                json.dumps(spans),
                PACE_OVER_ITEMS,
            ),
        )
        return [(float(row["each"]), int(row["weight"])) for row in rows]

    async def _pace_from_runs(self, family: Family) -> Pace | None:
        rows = await self._db.fetch_all(
            _LAST_RUNS_OF_FAMILY,
            (family.value, self._profile, STEPPED_BACK_PRICED, PACE_OVER_RUNS),
        )
        return _pace_of_runs(map(run_record, rows), self._settings_changed_at or 0)

    async def _kept(self, family: Family) -> dict[str, Row] | None:
        """A long pass's kept prices by kind, or None where none were kept: then the runs are read."""
        if family not in LONG_PASSES:
            return None
        rows = await self._db.fetch_all(_PRICES_OF, (family.value, self._profile))
        return {str(row["kind"]): row for row in rows} or None

    async def kind_prices(
        self, family: Family, *, at_once: int, kinds: Iterable[str] | None = None
    ) -> KindPrices:
        """What one file of each media kind (`kinds`, else those of the newest runs) costs this
        family: each from the newest runs that did it, up to `PACE_OVER_ITEMS` of its files."""
        busy_ms = 0
        wall_ms = 0
        recent = await self.recent_runs(family)
        for run in recent:
            took = run.seconds
            # A run too small to fill the pool says how many files it had, not how many workers
            # the work can keep busy.
            if took and run.files_total >= 2 * max(1, at_once):
                busy_ms += run.worker_ms
                wall_ms += took * 1000
        paces: dict[str, Pace] = {}
        elapsed: dict[str, float] = {}
        for kind in sorted(
            set(kinds) if kinds is not None else {k for r in recent for k in r.files}
        ):
            sample: list[tuple[float, int]] = []
            runs = await self._runs_for_kind(family, kind)
            if (each := _took_each(_timed_runs(runs, kind), at_once)) is not None:
                elapsed[kind] = each
            for run in runs:
                n = int(run.files[kind].get("n", 0))
                if sum(weight for _cost, weight in sample) < PACE_OVER_ITEMS:
                    sample.append((int(run.files[kind].get("ms", 0)) / 1000 / n, n))
            if found := priced(sample):
                paces[kind] = found
        return KindPrices(paces, busy_ms / wall_ms if wall_ms > 0 else None, elapsed)

    async def _runs_for_kind(self, family: Family, kind: str) -> list[RunRecord]:
        rows = await self._db.fetch_all(
            _RUNS_FOR_KIND,
            (
                family.value,
                self._profile,
                STEPPED_BACK_PRICED,
                self._settings_changed_at or 0,
                kind,
                KIND_OVER_RUNS,
            ),
        )
        return [run_record(row) for row in rows]

    async def recent_runs(self, family: Family) -> list[RunRecord]:
        """The newest finished runs of a family on this machine since the settings last moved,
        stopped ones included, newest first: the sample every price by kind or product reads."""
        rows = await self._db.fetch_all(
            _RUNS_FOR_KINDS, (family.value, self._profile, STEPPED_BACK_PRICED, KIND_OVER_RUNS)
        )
        runs = [run_record(row) for row in rows]
        changed = self._settings_changed_at
        return [run for run in runs if changed is None or run.started_at >= changed]

    async def estimate(
        self,
        family: Family,
        job_types: Sequence[str],
        *,
        left: float,
        at_once: int,
        kinds: Mapping[str, float] | None = None,
        tasks: Mapping[time_left.Task, int] | None = None,
        since: float = 0.0,
        frames: Mapping[time_left.Task, float] | None = None,
    ) -> Estimate | None:
        """How long the family's remaining work will take, between two bounds, or None.

        The history's pace, by kind where `kinds` is given; where the history cannot price it (a
        first pass, which no closed run has priced), the open run's own finished items at its
        measured rate; else a floor from the benchmark's `first_prices` for the videos left.
        A press's own `tasks` going, begun at `since` (seconds), are priced by themselves, each
        at the `frames` one of it reads where they are known.
        """
        if left <= 0:
            return None
        workers = max(1, at_once)
        if tasks:
            return await self._of_tasks(tasks, left, workers, since, frames)
        shares = _shares(kinds)
        kept = await self._kept(family)
        if shares:
            history = await self._estimate_by_kind(family, left, shares, workers, kept)
        else:
            found = (
                await self.pace(family, job_types)
                if kept is None
                else _kept_pace(kept.get("*")) or _kept_pace(kept.get(""))
            )
            history = None if found is None or found.slow <= 0 else found.priced(left, workers)
        videos = left * shares.get("video", 0.0) if shares else left
        return (
            history
            or self._live(family, job_types, left, shares, workers)
            or await self._first_price(family, videos, workers)
        )

    async def _of_tasks(
        self,
        tasks: Mapping[time_left.Task, int],
        left: float,
        workers: int,
        since: float,
        frames: Mapping[time_left.Task, float] | None = None,
    ) -> Estimate | None:
        """A press's `left` tasks at what its own cost and how many went at once. A kind none of
        its own has priced yet is taken at what tasks of its type cost in the runs before."""
        now = time.monotonic()
        began = now - max(0.0, time.time() - since)
        found = self._tasks.seconds(tasks, left, workers, began, press=since, frames=frames)
        if found is not None:
            low, high = time_left.band(found[0])
            return Estimate(int(low), int(high), items=found[1], at_once=workers)
        cheap: dict[time_left.Task, float] = {}
        dear: dict[time_left.Task, float] = {}
        items: dict[str, int] = {}
        own = self._tasks.prices({one[0] for one in tasks}, began, frames)
        for task in tasks:
            if task in own:
                cheap[task], dear[task] = time_left.band(own[task])
                continue
            kept = await self._kept(self._families.get(task[0], Family.OTHER)) or {}
            if (pace := _kept_pace(kept.get(f"*{task[0]}"))) is not None:
                cheap[task] = min(pace.quick, pace.middle / time_left.RATIO)
                dear[task] = max(pace.slow, pace.middle * time_left.RATIO)
                items[task[0]] = pace.items
        quick = time_left.each_task(tasks, cheap, workers)
        slow = time_left.each_task(tasks, dear, workers)
        if quick is None or slow is None:
            return None
        return Estimate(
            int(left * quick / workers), int(left * slow / workers), sum(items.values()), workers
        )

    def _live(
        self,
        family: Family,
        job_types: Sequence[str],
        left: float,
        shares: Mapping[str, float],
        workers: int,
    ) -> Estimate | None:
        """The open run's own finished items, at its measured rate, or None with too few timed."""
        prices = self.prices()
        # A pass of one type has each kind at its share of its time, as `pooled` prices it.
        found = (
            self.fitted(family, prices, time_left.PACE_AT_LEAST, job_types[0])
            if len(job_types) == 1
            else None
        )
        a_frame = prices if found is None else found.prices
        a_file = {item: price * self.frames_each(item) for item, price in a_frame.items()}
        each = time_left.each_item(a_file, job_types, shares)
        if family not in self._open or each is None:
            return None
        rate = self.realized(family, prices, time_left.PACE_AT_LEAST)
        low, high = time_left.measured(left * each, rate, workers)
        timed = sum(job.files for one in job_types for job in self._priced.get((one, ANY_KIND), ()))
        return Estimate(low, high, items=timed, at_once=workers)

    async def _estimate_by_kind(
        self,
        family: Family,
        left: float,
        shares: Mapping[str, float],
        workers: int,
        stored: Mapping[str, Row] | None = None,
    ) -> Estimate | None:
        """What is left priced kind by kind from the history, or None when a kind has no price.

        At the elapsed seconds a file of each kind took of the runs before, where they say. Else
        the quick end divides by every worker the family can occupy; the slow end by the workers
        its big runs actually kept busy, where that is fewer.
        """
        prices = (
            await self.kind_prices(family, at_once=workers, kinds=shares)
            if stored is None
            else _kept_kind_prices(stored, workers)
        )
        quick = 0.0
        slow = 0.0
        middle = 0.0
        items = 0
        for kind, share in shares.items():
            found = prices.paces.get(kind)
            if found is None:
                return None
            quick += left * share * found.quick
            slow += left * share * found.slow
            middle += left * share * found.middle
            items += found.items
        if all(kind in prices.elapsed for kind in shares):
            took = sum(left * share * prices.elapsed[kind] for kind, share in shares.items())
            # Never sooner than its work over every worker: the runs before may have had more.
            took = max(took, middle / workers)
            quick, slow = took / RUN_TO_RUN, took * RUN_TO_RUN
            return Estimate(int(quick), int(slow), items=items, at_once=workers)
        kept = min(float(workers), prices.busy) if prices.busy else float(workers)
        return Estimate(
            quick_seconds=int(quick / workers),
            slow_seconds=int(max(slow / max(kept, 1.0), quick / workers)),
            items=items,
            at_once=workers,
        )

    async def _first_price(self, family: Family, files: float, workers: int) -> Estimate | None:
        each = (await self.first_prices()).get(family.value) if self.first_prices else None
        least = int(files * (each or 0) / workers)
        return Estimate(least, least, 0, workers, floor=True) if least > 0 else None
