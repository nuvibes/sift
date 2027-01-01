# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import dataclass, field

from sift.kernel.db import Database
from sift.kernel.jobs import ledger as ledger_module
from sift.kernel.jobs import (
    ledger_estimates,
    ledger_run,
    register_handler,
    registered_families,
    time_left,
)
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.queue_rows import LiveWork
from sift.kernel.jobs.switchboard import Switchboard
from sift.kernel.jobs.time_left import task_of
from sift.slices.media_jobs import pooled
from sift.slices.media_jobs.activity_families import _families
from sift.slices.media_jobs.job_types import PROBE
from sift.slices.media_jobs.presses import Presses
from sift.slices.media_jobs.router import KindOfWork
from sift.slices.media_jobs.tests.replay import TICK, Clock, _nothing, _Pool

PAGE = 1000
VERDICT = 0.05


@dataclass
class Backlog:
    family: Family
    page: str
    task: str
    counted: str
    product: str
    left: int
    cost: float
    workers: float
    kept_after: float = 0.0
    folders: bool = False
    weighing: bool = False
    also: tuple[str, str, float] | None = None
    verdicts: float = 0.0
    pictures: int = 0
    picture_cost: float = 0.0
    unread: int = 0
    total: int = 0
    live: int = 0
    handed: int = 0
    owed: float = 0.0
    said: list[tuple[float, int, int | None, int | None, str | None]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.total = self.left

    @property
    def pace(self) -> float:
        return ((1 - self.verdicts) * self.cost + self.verdicts * VERDICT) / self.workers

    @property
    def kind(self) -> str:
        return "video" if self.left > self.pictures and self.pictures else "image"

    def by_kind(self, files: int, left: int | None = None) -> dict[str, float]:
        videos = max(0, (self.left if left is None else left) - self.pictures)
        if not self.pictures:
            return {"image": float(files)}
        found = {"video": float(min(files, videos)), "image": float(max(0, files - videos))}
        return {kind: n for kind, n in found.items() if n}

    def seconds_left(self) -> float:
        kinds = self.by_kind(self.left)
        if not self.pictures:
            return self.left * self.pace
        videos = kinds.get("video", 0.0) * self.cost
        return (videos + kinds.get("image", 0.0) * self.picture_cost) / self.workers

    def next_cost(self) -> float:
        n = self.total - self.left
        quick = int((n + 1) * self.verdicts) > int(n * self.verdicts)
        return VERDICT if quick else self.cost

    @property
    def products(self) -> tuple[str, ...]:
        return (self.product,) if self.also is None else (self.product, self.also[1])


def register(runs: list[Backlog]) -> None:
    for run in runs:
        if run.also is not None and run.also[0] not in registered_families():
            register_handler(run.also[0], _nothing, name=run.also[0], family=run.family)
        for job_type in (run.page, run.task):
            if job_type not in registered_families():
                register_handler(
                    job_type, _nothing, name=job_type, family=run.family, carries_products=True
                )
        if run.counted not in registered_families():
            register_handler(run.counted, _nothing, name=run.counted, family=run.family)
        if run.unread and PROBE not in registered_families():
            register_handler(PROBE, _nothing, name=PROBE, family=Family.SCAN)


def _hand_out(run: Backlog) -> bool:
    if run.live == 0 and run.left > 0:
        run.live = min(PAGE, run.left)
        run.handed += run.live
        return True
    return False


async def play(
    runs: list[Backlog],
    database: Database,
    *,
    minutes: int,
    every: float = 1,
    before: tuple[tuple[str, float, int], ...] = (),
    old: bool = False,
) -> list[Backlog]:
    register(runs)
    clock = Clock()
    clock.now = 0.0
    timed = (vars(ledger_module), vars(ledger_estimates), vars(ledger_run), vars(pooled))
    kept = [one["time"] for one in timed]
    steady = pooled._STEADY
    pooled._STEADY = time_left.Steady()
    for one in timed:
        one["time"] = clock
    try:
        await database.initialize_schema()
        book = ledger_module.Ledger(database, families_of=registered_families())
        await book.start()
        for job_type, seconds, n in before:
            book.started(job_type)
            for _ in range(n):
                book.finished(job_type, duration_ms=seconds * 1000, ok=True, media_type="image")
        pool = _Pool(sum(round(run.workers) for run in runs))
        step = 0
        while clock.now < minutes * 60 and any(run.left for run in runs):
            clock.now += TICK
            step += 1
            for run in runs:
                if _hand_out(run):
                    book.started(run.page, products=[run.product])
                    book.finished(run.page, duration_ms=500, ok=True, units=0)
                if run.verdicts:
                    _work_mixed(run, book)
                    continue
                if run.pictures:
                    _work_by_kind(run, book)
                    continue
                run.owed += TICK * run.workers / run.cost
                while run.owed >= 1 and run.live > 0:
                    run.owed -= 1
                    run.live -= 1
                    run.left -= 1
                    book.started(run.task, products=[run.product])
                    book.finished(
                        run.task,
                        duration_ms=run.cost * 1000,
                        ok=True,
                        media_type="image",
                        products=run.products,
                    )
            await book.settle(
                {run.task: run.live + (1 if run.left else 0) for run in runs}, settings={}
            )
            if step % round(60 * every / TICK) == 0:
                await _read(runs, book, pool, clock.now, old)
    finally:
        for one, was in zip(timed, kept, strict=True):
            one["time"] = was
        pooled._STEADY = steady
    return runs


def _work_mixed(run: Backlog, book: ledger_module.Ledger) -> None:
    run.owed += TICK * run.workers
    while run.live > 0 and run.owed >= (cost := run.next_cost()):
        run.owed -= cost
        run.live -= 1
        run.left -= 1
        book.started(run.task, products=[run.product])
        book.finished(run.task, duration_ms=cost * 1000, ok=True, media_type="image")


def _work_by_kind(run: Backlog, book: ledger_module.Ledger) -> None:
    run.owed += TICK * run.workers
    while run.live > 0:
        kind = run.kind
        cost = run.cost if kind == "video" else run.picture_cost
        if run.owed < cost:
            return
        run.owed -= cost
        run.live -= 1
        run.left -= 1
        book.started(run.task, products=[run.product])
        book.finished(
            run.task, duration_ms=cost * 1000, ok=True, media_type=kind, products=run.products
        )


async def _read(
    runs: list[Backlog], book: ledger_module.Ledger, pool: _Pool, now: float, old: bool = False
) -> None:
    work: dict[str, KindOfWork] = {}
    live: list[LiveWork] = []
    presses: dict[Family, Presses] = {}
    standing: dict[str, int] = {}
    arriving: dict[str, dict[str, float]] = {}
    kinds: dict[str, dict[str, float]] = {}
    states: dict[str, dict[str, int]] = {}
    known = all(now >= run.kept_after for run in runs if not run.folders)
    for run in runs:
        done = run.total - run.left
        work[run.counted] = KindOfWork(
            done=done, outstanding=0, failed=0, waiting=run.left, total=run.total
        )
        work[run.task] = KindOfWork(done=done, outstanding=run.live, failed=0)
        work[run.page] = KindOfWork(done=0, outstanding=1 if run.left else 0, failed=0)
        live += [
            LiveWork(
                run.task,
                False,
                run.products,
                run.live,
                0,
                run.folders,
                running=round(run.workers),
            ),
            LiveWork(run.page, False, run.products, 1 if run.left else 0, 0, run.folders),
        ]
        weighing = run.weighing and now < run.kept_after
        rows = run.live + (1 if run.left else 0)
        presses[run.family] = (
            Presses(
                folders=rows,
                folders_done={run.counted: done},
                folders_total={run.counted: run.handed if weighing else run.total},
                weighing=weighing and not old,
                tasks={task_of(run.task, run.products): run.live, task_of(run.page): 1},
            )
            if run.folders
            else Presses(library=rows)
        )
        standing[run.counted] = max(0, run.left - run.live)
        arriving[run.counted] = run.by_kind(run.live)
        kinds[run.counted] = run.by_kind(run.left)
        if run.also is not None:
            counted, _product, share = run.also
            lacking, live_too = round(run.left * share), round(run.live * share)
            work[counted] = KindOfWork(
                done=round(done * share),
                outstanding=0,
                failed=0,
                waiting=lacking,
                total=round(run.total * share),
            )
            standing[counted] = max(0, lacking - live_too)
            arriving[counted] = {"image": float(live_too)}
            kinds[counted] = {"image": float(lacking)}
        states[run.task] = {"running": round(run.workers)}
    if unread := sum(run.unread for run in runs):
        work[PROBE] = KindOfWork(done=0, outstanding=0, failed=0, waiting=unread, total=unread)
    answer = await _families(
        work,
        book,
        Switchboard(),
        pool,  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        states,
        held={},
        kinds=kinds,
        standing=standing,
        arriving=arriving,
        presses=presses,
        live=[one for one in live if one.count],
        known=known,
    )
    for run in runs:
        row = answer[run.family.value]
        run.said.append((now, run.left, row.quick_seconds, row.slow_seconds, row.time_unknown))
