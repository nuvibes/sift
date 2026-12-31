# SPDX-License-Identifier: AGPL-3.0-or-later
"""Play a recorded import through the ledger and Activity's rows on a stand-in clock, and score
the time left each row said against when its work really ended."""

from __future__ import annotations

import gzip
import math
import statistics
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path

# The `ran` event lands in the workbench's table.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.db import Database
from sift.kernel.jobs import ledger as ledger_module
from sift.kernel.jobs import ledger_estimates, ledger_run, register_handler, time_left
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.frames_read import frames_read
from sift.kernel.jobs.holding import Holding, Pause
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.jobs.queue_rows import FilesToRead, LiveWork
from sift.kernel.jobs.switchboard import Switchboard
from sift.slices.media_jobs import activity_families, pooled
from sift.slices.media_jobs.activity_families import _families
from sift.slices.media_jobs.frames_left import VideoLengths
from sift.slices.media_jobs.router import KindOfWork

DATA = Path(__file__).parent / "data"
FAMILIES = {
    "probe": Family.SCAN,
    "scan": Family.SCAN,
    "scan_count": Family.SCAN,
    "thumbnail": Family.GENERATE,
    "preview": Family.GENERATE,
    "sprite": Family.GENERATE,
    "fingerprint_file": Family.FINGERPRINT,
    "fingerprint_stash_box": Family.FINGERPRINT,
    "face_scan": Family.IDENTIFY,
    "watermark_read": Family.IDENTIFY,
    "semantic_describe": Family.SEMANTIC,
    "semantic_describe_beside": Family.SEMANTIC,
    "identify_file": Family.IDENTIFY,
}
WALKS = ("scan", "scan_count")
#: A pass's catch-up, a page of its files a task, which no count of files left is of.
PAGES = ("fingerprint_stash_box",)
COUNTED = {
    "fingerprint_file": "files fingerprinted",
    "fingerprint_stash_box": "files fingerprinted",
}
#: A task that makes several products of a file in one job, and the types of those products.
CARRIED = {"identify_file": ("face_scan", "watermark_read")}
#: The products it names, by the types they are counted under.
NAMED = {"face_scan": "faces", "watermark_read": "watermarks", "semantic_describe": "meaning"}
STEP = 10.0
TICK = 3.0


async def _kept(_pause: Pause) -> None:
    return None


def _unkept_holding() -> Holding:
    """A pause nobody keeps: the fake pool reads none back."""
    return Holding(lambda: None, keep=_kept)


@dataclass(slots=True)
class Job:
    type: str
    kind: str
    queued: float | None
    claimed: float | None
    ended: float | None
    ok: bool
    #: The file's bytes, where the recording has them.
    size: int | None = None
    #: When its file came to be known of; None: from the start.
    known: float | None = None
    #: A video's length in whole seconds, where the recording has it.
    seconds: int | None = None
    #: How many files it does itself.
    files: int = 1

    @property
    def frames(self) -> int:
        carried = CARRIED.get(self.type, ())
        products = [NAMED[one] for one in carried] or None
        return frames_read(self.type, products, (self.seconds or 0) * 1000)


@dataclass
class Recording:
    jobs: list[Job]
    marks: list[tuple[str, float, int]]
    #: Items still to do at the start that its jobs do not hold, by type and kind (a slice of a run).
    left: Counter[tuple[str, str]] = field(default_factory=Counter)

    @property
    def whole(self) -> bool:
        return not self.left


def load(name: str) -> Recording:
    jobs: list[Job] = []
    marks: list[tuple[str, float, int]] = []
    left: Counter[tuple[str, str]] = Counter()
    with gzip.open(DATA / name, "rt") as lines:
        for line in lines:
            part = line.rstrip("\n").split(",")
            if part[0] == "mark":
                marks.append((part[1], int(part[2]) / 1000, int(part[3] or 0)))
            elif part[0] == "left":
                left[(part[1], part[2])] = int(part[3])
            elif part[0] == "job":
                at = [None if not one else int(one) / 1000 for one in part[3:6]]
                size = int(part[7]) if len(part) > 7 and part[7] else None
                long = int(part[8]) if len(part) > 8 and part[8] else None
                jobs.append(
                    Job(part[1], part[2], at[0], at[1], at[2], part[6] == "1", size, seconds=long)
                )
    return Recording(jobs, marks, left)


class Clock:
    now = 0.0
    #: Where the recording being played starts, after any played before it.
    offset = 0.0

    def time(self) -> float:
        return 1_800_000_000 + self.offset + self.now

    def monotonic(self) -> float:
        return 1_000_000 + self.offset + self.now


@dataclass
class _Pool:
    concurrency: int
    limits: dict[str, int] = field(default_factory=dict)
    holding: Holding = field(default_factory=_unkept_holding)

    def found_nothing_within(self, seconds: float) -> bool:
        return False


@dataclass(frozen=True, slots=True)
class Said:
    at: float
    family: str
    quick: int | None
    slow: int | None
    unknown: str | None
    waiting: int
    #: The time is the least the work takes, not a window.
    at_least: bool = False
    #: Why the row is not running, where it says.
    reason: str | None = None


async def _nothing(_context: object) -> None:
    return None


def _spans(
    record: Recording, on: tuple[str, ...], off: tuple[str, ...]
) -> list[tuple[float, float]]:
    spans, opened = [], None
    for name, at, _workers in record.marks:
        if name in on and opened is None:
            opened = at
        elif name in off and opened is not None:
            spans.append((opened, at))
            opened = None
    return spans + ([(opened, float("inf"))] if opened is not None else [])


async def replay(
    record: Recording,
    database: Database,
    *,
    workers: int,
    pool_bound: Callable[[float], bool] = lambda _at: True,
    after: Recording | None = None,
    kinds_counted: bool = True,
    named: bool = False,
) -> list[Said]:
    """Every claim and end into the ledger, the pool's tick every 3 s, a page every 10 s; `after`
    is played first, unscored, as the run this machine did before. Without `kinds_counted` the
    files left are counted with no media kind; `named` gives the page the carriers' rows too."""
    for job_type, family in FAMILIES.items():
        carries = job_type in CARRIED
        register_handler(
            job_type,
            _nothing,
            name=job_type,
            family=family,
            carries_products=carries,
            counts=COUNTED.get(job_type),
            alone=job_type in PAGES,
        )
    clock = Clock()
    timed = (
        vars(ledger_module),
        vars(ledger_estimates),
        vars(ledger_run),
        vars(pooled),
        vars(activity_families),
    )
    pooled.LAST_RAN.clear()
    pooled.FIRST_PRICED.clear()
    pooled.POOL_HELD[0] = False
    pooled.READ_LEFT.clear()
    pooled.READ_FELL[0] = -math.inf
    kept = [one["time"] for one in timed]
    for one in timed:
        one["time"] = clock
    # A fresh hold on the shown figures: one left by an earlier play would hold this one's.
    steady, pooled._STEADY = pooled._STEADY, time_left.Steady()
    try:
        await database.initialize_schema()
        book = Ledger(database, families_of=FAMILIES)
        await book.start()
        if after is not None:
            await _play(after, book, clock, workers, pool_bound, pages=False)
            await book.settle({}, settings={})
            clock.offset, clock.now = clock.offset + clock.now + 3600, 0.0
        return await _play(
            record, book, clock, workers, pool_bound, kinds_counted=kinds_counted, named=named
        )
    finally:
        pooled._STEADY = steady
        for one, was in zip(timed, kept, strict=True):
            one["time"] = was


async def _play(
    record: Recording,
    book: Ledger,
    clock: Clock,
    workers: int,
    pool_bound: Callable[[float], bool],
    *,
    pages: bool = True,
    kinds_counted: bool = True,
    named: bool = False,
) -> list[Said]:
    events = sorted(
        [(job.claimed, 0, job) for job in record.jobs if job.claimed is not None]
        + [(job.ended, 1, job) for job in record.jobs if job.ended is not None],
        key=lambda one: (one[0], one[1]),
    )
    end = max(at for at, _kind, _job in events)
    eco = _spans(record, ("eco_on",), ("eco_off", "full"))
    eco_workers = {at: n for name, at, n in record.marks if name == "eco_on"}
    bench = _spans(record, ("bench_on",), ("bench_off",))
    holds = [at for name, at, _n in record.marks if name == "hold"]
    said: list[Said] = []
    tick, page, index = TICK, STEP, 0
    while page <= end:
        upto = min(tick, page)
        while index < len(events) and events[index][0] <= upto:
            at, kind, job = events[index]
            clock.now = at
            if kind == 0:
                book.started(job.type)
            else:
                took = (at - (job.claimed or at)) * 1000
                units = 0 if job.type in WALKS else job.files
                book.finished(
                    job.type,
                    duration_ms=took,
                    ok=job.ok,
                    media_type=job.kind,
                    size_bytes=job.size,
                    units=units,
                    frames=job.frames,
                )
            index += 1
        clock.now = upto
        state = _State(record, upto, holds, kinds_counted, named)
        if upto == tick:
            stepped = any(a <= upto < b for a, b in eco)
            await book.settle(state.unfinished(), settings={}, stepped_back=stepped)
            tick += TICK
        if upto == page:
            now_workers = workers
            for a, b in eco:
                if a <= upto < b:
                    now_workers = eco_workers.get(a, workers)
            if pages:
                bench_on = any(a <= upto < b for a, b in bench)
                said += await state.page(book, now_workers, pool_bound(upto), bench_on)
            page += STEP
    return said


class _State:
    """The queue and the library's counts at one moment of the recording."""

    def __init__(
        self,
        record: Recording,
        at: float,
        holds: list[float],
        kinds_counted: bool = True,
        named: bool = False,
    ) -> None:
        self.at = at
        self.named = named
        self.whole = record.whole
        self.kinds_counted = kinds_counted
        self.left: Counter[tuple[str, str]] = Counter(record.left)
        #: The videos left of a known length, by type and then by their seconds.
        self.lengths: dict[str, Counter[int]] = {}
        self.active: Counter[str] = Counter()
        self.running: Counter[str] = Counter()
        self.waiting: Counter[str] = Counter()
        self.done: Counter[str] = Counter()
        #: The bytes of the files the read has left, and how many files they are of.
        self.unread_bytes = 0.0
        self.sized = 0
        #: The images the walks still had to read at the newest `unread` mark: files they settle
        #: with no task of their own (an archive found as it was), which only a walk's count shows.
        self.unread: float | None = None
        for name, mark_at, files in record.marks:
            if name == "unread" and mark_at <= at:
                self.unread = float(files)
        walking = counting = False
        for job in record.jobs:
            ended = job.ended is not None and job.ended <= at
            claimed = job.claimed is not None and job.claimed <= at
            if job.type in WALKS:
                if claimed and not ended:
                    walking = walking or job.type == "scan"
                    # A walk under way is the read's work due, as the queue counts it.
                    self.active[job.type] += 1
                if (job.queued is None or job.queued <= at or claimed) and not ended:
                    counting = counting or job.type == "scan_count"
                continue
            if job.type in PAGES:
                self.active[job.type] += claimed and not ended
                self.running[job.type] += claimed and not ended
                continue
            if job.known is not None and job.known > at:
                continue
            if ended:
                self.done[job.type] += 1
                if not record.whole:
                    self.left[(job.type, job.kind)] -= 1
            elif record.whole:
                self.left[(job.type, job.kind)] += 1
                if job.seconds is not None:
                    self.lengths.setdefault(job.type, Counter())[job.seconds] += 1
                if job.type == "probe" and job.size is not None:
                    self.unread_bytes += job.size
                    self.sized += 1
            if not ended and (claimed or job.queued is None or job.queued <= at):
                self.active[job.type] += 1
                self.running[job.type] += claimed
                self.waiting[job.type] += not claimed
        self.uncounted = counting
        self.held = walking and any(one <= at for one in holds)

    def unfinished(self) -> dict[str, int]:
        if not self.held:
            return dict(self.active)
        return {t: n - (self.waiting[t] if t != "probe" else 0) for t, n in self.active.items()}

    async def page(self, book: Ledger, workers: int, bound: bool, bench: bool) -> list[Said]:
        kinds: dict[str, dict[str, float]] = {}
        for (job_type, kind), n in self.left.items():
            if n > 0:
                kinds.setdefault(job_type, {})[kind] = float(n)
        work = {
            job_type: KindOfWork(
                done=self.done[job_type],
                outstanding=self.active[job_type],
                failed=0,
                waiting=round(sum(mix.values())),
                total=round(sum(mix.values())) + self.done[job_type],
            )
            for job_type, mix in kinds.items()
        }
        # A walk under way is outstanding work nothing counts, as the queue's tally has it.
        for walk in (*WALKS, *PAGES):
            if self.active[walk]:
                work[walk] = KindOfWork(done=0, outstanding=self.active[walk], failed=0)
        if not self.kinds_counted:
            kinds = {one: {time_left.ANY_KIND: sum(mix.values())} for one, mix in kinds.items()}
        if self.unread is not None:
            # The read's own count, there with nothing waiting, as the library's has it.
            work.setdefault("probe", KindOfWork(done=self.done["probe"], outstanding=0, failed=0))
            work["probe"] = work["probe"].model_copy(
                update={"waiting": work["probe"].waiting or 0, "total": work["probe"].total or 0}
            )
        self._carried(work, kinds)
        answer = await _families(
            work,
            book,
            Switchboard(),
            _Pool(workers),  # type: ignore[arg-type]
            object() if self.named else None,  # type: ignore[arg-type]
            {t: {"running": n} for t, n in self.running.items()},
            held={},
            live=self._lines(),
            # A file with no task yet: the read has still to hand it on.
            coming={
                one: max(0, (kind.waiting or 0) - self.active[one])
                for one, kind in work.items()
                if self.whole
            },
            kinds=kinds,
            videos=VideoLengths(self.lengths, {}),
            unread=FilesToRead(
                by_kind={} if self.unread is None else {"image": self.unread},
                uncounted=int(self.uncounted),
                bytes=self.unread_bytes,
                sized=self.sized,
            ),
            benchmark=bench,
            pool_bound=bound,
        )
        return [
            Said(
                self.at,
                key,
                row.quick_seconds,
                row.slow_seconds,
                row.time_unknown,
                row.waiting,
                False,
                row.reason,
            )
            for key, row in answer.items()
            if row.waiting > 0
        ]

    def _lines(self) -> list[LiveWork]:
        """The carrier's tasks as the queue groups them, where the replay names their products."""
        return [
            LiveWork(
                type=carrier,
                pressed=False,
                products=tuple(NAMED[one] for one in CARRIED[carrier]),
                count=self.active[carrier],
                since=0,
                running=self.running[carrier],
                named=False,
            )
            for carrier in CARRIED
            if self.named and self.active[carrier]
        ]

    def _carried(self, work: dict[str, KindOfWork], kinds: dict[str, dict[str, float]]) -> None:
        """A carrier's files as each of its products' files left, as the library counts them,
        with the carrier's media kinds where the recording has them; the carrier's own count is
        the same files, as the library counts its runs' files, with no kind."""
        for carrier, products in CARRIED.items():
            mix = kinds.pop(carrier, None)
            if mix is None:
                continue
            left = round(sum(mix.values()))
            done = self.done[carrier]
            for product in products:
                self.lengths[product] = self.lengths.get(carrier, Counter())
                kinds[product] = dict(mix) if self.kinds_counted else {time_left.ANY_KIND: left}
                work[product] = KindOfWork(
                    done=done,
                    # The queue tallies the carrier's tasks under the carrier alone.
                    outstanding=0 if self.named else self.active[carrier],
                    failed=0,
                    waiting=left,
                    total=left + done,
                )
            work[carrier] = KindOfWork(
                done=done,
                outstanding=self.active[carrier],
                failed=0,
                waiting=left,
                total=left + done,
            )


def ends(record: Recording) -> dict[str, float]:
    """When each row's last job ended."""
    out: dict[str, float] = {}
    for job in record.jobs:
        family = FAMILIES[job.type].value
        if job.type not in WALKS and job.ended is not None:
            out[family] = max(out.get(family, 0.0), job.ended)
    return out


def scored(record: Recording, said: list[Said]) -> dict[str, dict[str, float | None]]:
    """Per row: minutes with a time, words holding the real end (within a minute) overall and by
    third, the numbers holding it, minutes stopped, word changes an hour, and the ends' move a minute."""
    finish = ends(record)
    counted = max(
        (job.ended or 0.0 for job in record.jobs if job.type == "scan_count"), default=0.0
    )
    out: dict[str, dict[str, float | None]] = {}
    for family, end in finish.items():
        mine = [one for one in said if one.family == family and one.at >= counted and one.at < end]
        if not mine:
            continue
        thirds: list[list[int]] = [[0, 0], [0, 0], [0, 0]]
        timed = numbers = stalled = 0
        windows: list[tuple[int, int] | None] = []
        moves: list[float] = []
        before = {one.at: one for one in mine}
        for one in mine:
            if one.unknown == pooled.STALLED:
                stalled += 1
            if one.quick is None or one.slow is None:
                windows.append(None)
                continue
            truth = end - one.at
            low, high = time_left.window_of(one.quick, one.slow)
            windows.append((low, high))
            third = thirds[min(2, int(3 * (one.at - counted) / (end - counted)))]
            # A floor holds while the real finish is no sooner than it.
            if one.at_least:
                high = int(truth + time_left.TOLERANCE)
            right = low - time_left.TOLERANCE <= truth <= high + time_left.TOLERANCE
            third[0] += 1
            third[1] += right
            timed += 1
            numbers += one.quick <= truth <= (truth if one.at_least else one.slow)
            then = before.get(one.at - 60)
            if then is not None and then.slow:
                moves.append(abs(one.slow - (then.slow - 60)) / then.slow)
        changes = sum(1 for a, b in pairwise(windows) if a != b)
        hours = len(mine) * STEP / 3600
        out[family] = {
            "said": 100 * timed / len(mine),
            "words": 100 * sum(t[1] for t in thirds) / timed if timed else None,
            "thirds": [100 * t[1] / t[0] if t[0] else None for t in thirds],  # type: ignore[dict-item]
            "numbers": 100 * numbers / timed if timed else None,
            "stalled": stalled * STEP / 60,
            "changes_an_hour": changes / hours,
            "move": 100 * statistics.median(moves) if moves else None,
        }
    return out


def horizon(record: Recording, said: list[Said], family: str, items: int) -> float | None:
    """For a slice of a run: how often the next `items` items took a time inside the said range,
    scaled from what was left."""
    types = {t for t, f in FAMILIES.items() if f.value == family and t not in WALKS}
    ended = sorted(j.ended for j in record.jobs if j.type in types and j.ended is not None)
    hit = n = 0
    for one in said:
        if one.family != family or one.quick is None or one.slow is None or not one.waiting:
            continue
        done = sum(1 for at in ended if at <= one.at)
        if done + items > len(ended):
            continue
        took = ended[done + items - 1] - one.at
        n += 1
        hit += one.quick * items / one.waiting <= took <= one.slow * items / one.waiting
    return 100 * hit / n if n else None


def steadiness(said: list[Said], family: str) -> dict[str, float | None]:
    """Minutes with a time, word changes an hour, and the slow end's move a minute beyond the clock."""
    mine = [one for one in said if one.family == family]
    windows = [
        None if one.quick is None or one.slow is None else time_left.window_of(one.quick, one.slow)
        for one in mine
    ]
    before = {one.at: one for one in mine}
    moves = [
        abs(one.slow - (then.slow - 60)) / then.slow
        for one in mine
        if one.slow and (then := before.get(one.at - 60)) is not None and then.slow
    ]
    return {
        "said": 100 * sum(one is not None for one in windows) / len(mine) if mine else None,
        "changes_an_hour": sum(1 for a, b in pairwise(windows) if a != b)
        / (len(mine) * STEP / 3600)
        if mine
        else None,
        "move": 100 * statistics.median(moves) if moves else None,
    }


#: The bar a row's time left is held to, read once a minute as the ledger says it. After a row's
#: first `MARK_AFTER` seconds, its words hold the real finish (within the ledger's minute) and are
#: TIGHT: the high end at most `MARK_TIGHT` times the low (a low under a minute counts as one) or
#: the two at most `MARK_SPAN` apart. From the first figure on, none is WILD, its middle off the
#: real finish by more than `MARK_OFF` times and by more than `MARK_OFF_GRACE` seconds, and none
#: RISES past `MARK_RISE` times what the last one counted down to (and five minutes) while the
#: files left did not grow.
MARK_AFTER = 120.0
#: The share of a row's minutes, in percent, that are held and tight to meet the bar.
MARK_SHARE = 80
MARK_TIGHT = 3.0
MARK_SPAN = 600.0
MARK_OFF = 3.0
MARK_OFF_GRACE = 300.0
MARK_RISE = 1.5


def _per_minute(said: list[Said]) -> list[Said]:
    first: dict[str, float] = {}
    return [one for one in said if round(one.at - first.setdefault(one.family, one.at)) % 60 == 0]


def marked(record: Recording, said: list[Said]) -> dict[str, dict[str, int | None]]:
    """Per row, its minutes against the bar: how many were scored, the share held, tight, both
    and still measuring (in percent), and how many were wild or rose."""
    begun: dict[str, float] = {}
    for job in record.jobs:
        at = job.queued if job.queued is not None else job.claimed
        if job.type not in WALKS and at is not None:
            family = FAMILIES[job.type].value
            begun[family] = min(begun.get(family, at), at)
    out: dict[str, dict[str, int | None]] = {}
    for family, end in ends(record).items():
        mine = [one for one in _per_minute(said) if one.family == family and one.at < end]
        scored = held = tight = both = measuring = wild = rises = 0
        last: tuple[float, int, int] | None = None
        for one in mine:
            truth = end - one.at
            late = one.at >= begun.get(family, 0.0) + MARK_AFTER
            scored += late
            if one.quick is None or one.slow is None or one.at_least:
                measuring += late
                last = None
                continue
            low, high = time_left.window_of(one.quick, one.slow)
            middle = (max(low, 60) * high) ** 0.5
            wild += abs(middle - truth) > MARK_OFF_GRACE and not (
                truth / MARK_OFF <= middle <= truth * MARK_OFF
            )
            if last is not None:
                was_at, was_high, was_waiting = last
                counted = was_high - (one.at - was_at)
                rose = high > max(counted * MARK_RISE, counted + 300)
                rises += rose and one.waiting <= was_waiting
            last = (one.at, high, one.waiting)
            if late:
                is_held = low - time_left.TOLERANCE <= truth <= high + time_left.TOLERANCE
                is_tight = high <= MARK_TIGHT * max(low, 60) or high - low <= MARK_SPAN
                held += is_held
                tight += is_tight
                both += is_held and is_tight
        out[family] = {
            "minutes": scored,
            "held": _percent(held, scored),
            "tight": _percent(tight, scored),
            "held_and_tight": _percent(both, scored),
            "measuring": _percent(measuring, scored),
            "wild": wild,
            "rises": rises,
        }
    return out


#: A slice of a run is scored on the time its next this many files took, scaled to what was left.
HORIZON = 300


def ranged(record: Recording, said: list[Said]) -> dict[str, tuple[int, float]]:
    """Per row, of its minutes with a range after its first `MARK_AFTER` seconds: the share whose
    words held the real finish (within the ledger's minute) in percent, and the median width of
    those words, the high end over the low (a low under a minute counts as one)."""
    finish = ends(record)
    begun: dict[str, float] = {}
    for job in record.jobs:
        at = job.queued if job.queued is not None else job.claimed
        if job.type not in WALKS and at is not None:
            family = FAMILIES[job.type].value
            begun[family] = min(begun.get(family, at), at)
    out: dict[str, tuple[int, float]] = {}
    for family in sorted({one.family for one in said}):
        ended = sorted(
            job.ended
            for job in record.jobs
            if job.type not in WALKS and FAMILIES[job.type].value == family and job.ended
        )
        held, widths = 0, []
        for one in _per_minute(said):
            truth = _truth(record, one, finish.get(family, 0.0), ended)
            late = one.at >= begun.get(family, 0.0) + MARK_AFTER
            if one.family != family or truth is None or not late:
                continue
            if one.quick is None or one.slow is None:
                continue
            low, high = time_left.window_of(one.quick, one.slow)
            held += low - time_left.TOLERANCE <= truth <= high + time_left.TOLERANCE
            widths.append(high / max(low, 60))
        if widths:
            out[family] = (_percent(held, len(widths)) or 0, statistics.median(widths))
    return out


def _truth(record: Recording, one: Said, end: float, ended: list[float]) -> float | None:
    """The time the row's work really took from this minute: to its end, or for a slice of a run
    the next `HORIZON` files' time scaled to the files left; None past what the recording holds."""
    if record.whole:
        return end - one.at if one.at < end else None
    done = sum(1 for at in ended if at <= one.at)
    if not one.waiting or done + HORIZON > len(ended):
        return None
    return (ended[done + HORIZON - 1] - one.at) * one.waiting / HORIZON


def flips(said: list[Said]) -> dict[str, int]:
    """Per row, how often its words with no range went back, a page later, to what they said
    the page before the one between (A, B, A, each a sentence): a row taking turns on screen."""
    out: dict[str, int] = {}
    for family in sorted({one.family for one in said}):
        mine = [one for one in said if one.family == family]
        words = [
            None if one.quick is not None and one.slow is not None else (one.reason, one.unknown)
            for one in mine
        ]
        out[family] = sum(
            1
            for a, b, c in zip(words, words[1:], words[2:], strict=False)
            if a is not None and b is not None and a == c != b
        )
    return out


def _percent(part: int, whole: int) -> int | None:
    return round(100 * part / whole) if whole else None
