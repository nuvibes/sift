# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
import math
import tempfile
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from sift.kernel import measured as in_use
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce_now
from sift.kernel.config import Settings
from sift.kernel.content.mounts import storage_of
from sift.kernel.hardware import HardwareReport
from sift.kernel.log import get_logger
from sift.kernel.media import FFmpegError, ReadRates
from sift.kernel.wiring import Part
from sift.slices.performance import (
    choosing,
    measure_encoder,
    measure_models,
    measure_together,
    mixes,
    selftest,
    selftest_time,
)
from sift.slices.performance.budget import (
    DECODER,
    ENCODING,
    GRACE_SECONDS,
    MODELS,
    PREVIEWS,
    STORAGE,
    TOGETHER,
    TUNING,
    WHOLE_SECONDS,
    WHOLE_SHARES,
    Budget,
    Deadline,
)
from sift.slices.performance.measure_encoder import CardCurve, PreviewCommand
from sift.slices.performance.measure_models import ModelCurve, ModelPass
from sift.slices.performance.measure_together import Machine, Readings, Together
from sift.slices.performance.rates import (
    FailedRun,
    MachineRates,
    Pending,
    RatesStore,
    Told,
    now,
    storage_rate,
)
from sift.slices.performance.selftest import (
    OUT_OF_TIME,
    Measurement,
    SelfTest,
    StorageCurve,
    StorageToMeasure,
)
from sift.slices.performance.selftest_advice import AS_MEASURED, Recommendation
from sift.slices.performance.settings import resolve_worker_count

if TYPE_CHECKING:
    from sift.slices.performance.tuning import Tuning

log = get_logger(__name__)

NO_FOLDER = "You don't have a library folder yet, so Sift didn't measure any drives."


SOURCE_SHARE = 10.0

WHOLE_KIND = "whole"

SHORT_RESULT_LEFT = frozenset({selftest.GENERATION_LIMIT_KEY})

TUNE_NEW_SECONDS = 120.0

MOVES: dict[str, frozenset[str]] = {
    ENCODING: frozenset({selftest.WORKER_COUNT_KEY, selftest.GENERATION_LIMIT_KEY}),
    STORAGE: frozenset({selftest.SHARE_READS_KEY}),
    PREVIEWS: frozenset({selftest.GENERATION_LIMIT_KEY}),
    TUNING: frozenset(),
    MODELS: frozenset({measure_models.RECOGNITION_SHARE_KEY}),
    TOGETHER: frozenset({selftest.WORKER_COUNT_KEY, selftest.GENERATION_LIMIT_KEY}),
}

STAGES_SAID = {
    ENCODING: "the encoding rounds",
    DECODER: "the decoder",
    STORAGE: "reading your drives and shares",
    PREVIEWS: "previews on the GPU",
    TUNING: "the models' sizes on the GPU",
    MODELS: "the installed models",
    TOGETHER: "everything run together",
}


def cut_said(stages: Sequence[str]) -> str:
    said = [STAGES_SAID[one] for one in stages]
    listed = said[0] if len(said) == 1 else f"{', '.join(said[:-1])} and {said[-1]}"
    return f"The benchmark ran out of time for {listed}, so Automatic keeps its previous numbers."


class _HasRoots(Protocol):
    async def roots(self) -> Sequence[_Root]: ...


class _Root(Protocol):
    @property
    def name(self) -> str: ...
    @property
    def abs_path(self) -> str: ...


class _ReadsSettings(Protocol):
    async def get_app(self, key: str) -> object: ...


async def current_settings(hub: _ReadsSettings) -> dict[str, int]:
    wanted = (
        selftest.WORKER_COUNT_KEY,
        selftest.GENERATION_LIMIT_KEY,
        selftest.SHARE_READS_KEY,
        measure_models.RECOGNITION_SHARE_KEY,
    )
    current: dict[str, int] = {}
    for key in wanted:
        with contextlib.suppress(TypeError, ValueError):
            current[key] = int(await hub.get_app(key) or 0)  # type: ignore[call-overload]
    return current


async def storages_to_measure(library: _HasRoots) -> list[StorageToMeasure]:
    return await asyncio.to_thread(_grouped, await library.roots())


def _grouped(roots: Sequence[_Root]) -> list[StorageToMeasure]:
    grouped: dict[str, StorageToMeasure] = {}
    for root in roots:
        where = storage_of(Path(root.abs_path))
        known = grouped.get(where.key)
        if known is None:
            grouped[where.key] = StorageToMeasure(
                storage=where.key,
                label=root.name,
                remote=where.remote,
                roots=(Path(root.abs_path),),
            )
        else:
            grouped[where.key] = StorageToMeasure(
                storage=known.storage,
                label=f"{known.label}, {root.name}",
                remote=known.remote,
                roots=(*known.roots, Path(root.abs_path)),
            )
    return list(grouped.values())


@dataclass
class Found:
    notes: list[str] = field(default_factory=list)
    card: CardCurve | None = None
    models: tuple[ModelCurve, ...] = ()
    together: Together | None = None

    def said(self) -> list[str]:
        card = self.card.said() if self.card is not None else []
        together = self.together.said() if self.together is not None else []
        return [*card, *(line for one in self.models for line in one.said()), *together]


class SelfTestRunner:
    def __init__(
        self,
        *,
        settings: Settings,
        hardware: HardwareReport,
        worst_lag: Callable[[], float],
        worst_wait: Callable[[], float],
        current: Callable[[], Awaitable[dict[str, int]]],
        storages: Callable[[], Awaitable[Sequence[StorageToMeasure]]],
        rates: RatesStore,
        ask: Callable[[str | None], Awaitable[str | None]],
        preview: PreviewCommand | None = None,
        passes: Callable[[], Awaitable[Sequence[ModelPass]]] | None = None,
        together: Callable[..., Awaitable[Together]] | None = None,
        tune: Callable[..., Awaitable[Sequence[Tuning]]] | None = None,
        fell_behind: Callable[[], int] = lambda: 0,
        stalls: Callable[[], tuple[int, int]] = lambda: (0, 0),
    ) -> None:
        self._settings = settings
        self._hardware = hardware
        self._worst_lag = worst_lag
        self._worst_wait = worst_wait
        self._current = current
        self._storages = storages
        self._rates = rates
        self._ask = ask
        self._preview = preview
        self._passes = passes
        self._together = together
        self._tune = tune
        self._fell_behind = fell_behind
        self._stalls = stalls
        self.caused = (0, 0)
        self.card: CardCurve | None = None
        self.models: tuple[ModelCurve, ...] = ()
        self.together: Together | None = None
        self.state = SelfTest()
        self.progress: Measurement | None = None
        self.stood: int | None = None
        self.notes: list[str] = []
        self.unsure: frozenset[str] = frozenset()
        self._task: asyncio.Task[None] | None = None
        self._recalled = False
        self.budget: Budget | None = None
        self._held = Pending(Measurement(cores=hardware.cpu_count))
        self._holding: list[asyncio.Future[None]] = []
        self._one_at_a_time = asyncio.Lock()
        self.unmeasured: dict[str, str] = {}

    def start(self, *, since: float | None = None) -> bool:
        if self.state.running:
            return False
        self.state.running = True
        self.progress = None
        self._task = asyncio.create_task(self._run(since=since))
        return True

    async def ask(self, requested_by: str | None) -> str | None:
        return await self._ask(requested_by)

    async def recall(self) -> None:
        if self._recalled or self.state.measurement is not None:
            return
        self._recalled = True
        kept = await self._rates.load(self._hardware.profile)
        if kept is not None and kept.measurement is not None:
            await self._show_kept(kept, kept.measurement)

    async def _show_kept(self, kept: MachineRates, measurement: Measurement) -> None:
        found = Found(card=kept.card, models=kept.models, together=kept.together)
        found.notes = found.said()
        current = await self._current()
        self.unsure = unsure_of(kept, measurement)
        self._show(measurement, self.recommend(measurement, current=current, run=found), found)

    async def automatic(self) -> dict[str, int]:
        kept = await self._rates.load(self._hardware.profile)
        if kept is None:
            return {}
        numbers = dict(kept.numbers)
        if kept.measurement is not None:
            unsure = unsure_of(kept, kept.measurement)
            advised = await self.advised({})
            numbers.update({key: one for key, one in advised.items() if key not in unsure})
        return {key: number for key, number in numbers.items() if number != AS_MEASURED}

    async def advised(self, stored: dict[str, int]) -> dict[str, int]:
        kept = await self._rates.load(self._hardware.profile)
        if kept is None or kept.measurement is None:
            return {}
        run = Found(card=kept.card, models=kept.models, together=kept.together)
        advice = self.recommend(kept.measurement, current=stored, run=run)
        return {one.key: one.suggested for one in advice}

    async def use_measured(self) -> None:
        numbers = await self.automatic()
        if in_use.install(numbers):
            log.info("performance.automatic.numbers", numbers=numbers)
            announce_now(EVERY_ADMIN, About.SETTINGS)

    async def keep_number(self, key: str, number: int) -> None:
        kept = await self._rates.load(self._hardware.profile)
        if kept is not None and key not in await self.automatic():
            await self._rates.save(replace(kept, numbers={**kept.numbers, key: number}))

    def _show(self, measurement: Measurement, advice: list[Recommendation], found: Found) -> None:
        self.card, self.models, self.together = found.card, found.models, found.together
        self.notes = found.notes
        self.state.measurement = measurement
        self.state.recommendations = advice
        self.state.finished_at = time.monotonic()

    def recommend(
        self, measurement: Measurement, *, current: dict[str, int], run: Found | None = None
    ) -> list[Recommendation]:
        run = run or Found(card=self.card, models=self.models, together=self.together)
        found = selftest.recommend(measurement, current=current)
        tasks = next((one for one in found if one.key == selftest.WORKER_COUNT_KEY), None)
        if tasks is None:
            return found
        for at, one in enumerate(found):
            if one.key == selftest.GENERATION_LIMIT_KEY:
                card = measure_encoder.recommend_previews(
                    run.card, tasks=tasks.suggested, current=current, key=one.key, label=one.label
                )
                found[at] = card or one
        if run.together is not None:
            found = run.together.applied(found)
            tasks = next(one for one in found if one.key == selftest.WORKER_COUNT_KEY)
        share = measure_models.recommend_share(run.models, tasks=tasks.suggested, current=current)
        return [*found, share] if share is not None else found

    async def prices(self) -> dict[str, float]:
        kept = await self._rates.load(self._hardware.profile)
        if kept is None:
            return measure_models.prices(self.models)
        return measure_models.prices(kept.models, seek_seconds=kept.seek_seconds or 0.0)

    async def measured(self) -> bool:
        return await self._rates.load(self._hardware.profile) is not None

    async def answered(self) -> bool:
        if await self.measured():
            return True
        failed = await self._rates.failed_run(self._hardware.profile)
        return failed is not None and failed.stands_for(_folders_of(await self._storages()))

    async def cannot_measure(self, one: StorageToMeasure) -> str | None:
        failed = await self._rates.failed_run(self._hardware.profile, one.storage)
        if failed is None or not failed.stands_for(_folders_of((one,))):
            return None
        return failed.failed

    async def _remember(self, one: StorageToMeasure, curve: StorageCurve) -> None:
        lasting = curve.failed if curve.lasting else None
        run = None if lasting is None else FailedRun(lasting, _folders_of((one,)), now())
        await self._rates.remember_failed(self._hardware.profile, run, one.storage)

    async def reasons_told(self, storage: str) -> frozenset[str]:
        kept = await self._rates.load(self._hardware.profile)
        told = None if kept is None else kept.told.get(storage)
        if told is None or not set(await self._folders_on(storage)) <= set(told.folders):
            return frozenset()
        return frozenset(told.reasons)

    async def keep_told(self, storage: str, reason: str) -> None:
        before = await self.reasons_told(storage)
        kept = await self._rates.load(self._hardware.profile)
        if kept is None or reason in before:
            return
        told = Told(tuple(sorted({*before, reason})), await self._folders_on(storage))
        await self._rates.save(replace(kept, told={**kept.told, storage: told}))

    async def _folders_on(self, storage: str) -> tuple[str, ...]:
        return _folders_of([one for one in await self._storages() if one.storage == storage])

    async def whole_to_come(self) -> bool:
        kept = await self._rates.load(self._hardware.profile)
        return kept is not None and again(kept)

    async def whole_due(self) -> bool:
        kept = await self._rates.load(self._hardware.profile)
        if kept is None or kept.whole_stopped:
            return False
        return again(kept)

    async def hold_whole(self) -> None:
        kept = await self._rates.load(self._hardware.profile)
        if kept is not None:
            await self._rates.save(replace(kept, whole_stopped=True))

    async def rates(self) -> MachineRates | None:
        return await self._rates.load(self._hardware.profile)

    async def storages(self) -> Sequence[StorageToMeasure]:
        return await self._storages()

    async def read_rates(self, path: Path) -> ReadRates | None:
        rates = await self._rates.load(self._hardware.profile)
        if rates is None:
            return None
        where = await asyncio.to_thread(storage_of, path)
        return rates.for_reading(where.key if where.remote else None)

    async def measure(self) -> None:
        await self._ask(None)

    async def run(self, *, since: float | None = None) -> None:
        async with self._one_at_a_time:
            self.start(since=since)
        if self._task is not None:  # pragma: no branch
            await self._task

    def shares(self) -> dict[str, float]:
        unused: set[str] = set()
        if self._passes is None:
            unused |= {TUNING, MODELS}
        if self._tune is None:
            unused.add(TUNING)
        if self._together is None:
            unused.add(TOGETHER)
        shares = {name: share for name, share in WHOLE_SHARES.items() if name not in unused}
        if self._preview is None:
            shares[PREVIEWS] = SOURCE_SHARE if self._passes is not None else 0.0
        return {name: share for name, share in shares.items() if share}

    async def _run(self, *, since: float | None = None) -> None:
        budget = Budget(WHOLE_SECONDS, self.shares(), started=since)
        await self.recall()
        kept = await self._rates.load(self._hardware.profile)
        self.budget = budget
        state = self.state
        current = await self._current()
        storages = await self._storages()
        found = Found(notes=[] if storages else [NO_FOLDER])
        workspace = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="sift-selftest-"))
        before = self._stalls()
        try:
            carried = carried_on(kept)
            self._held = carried or Pending(Measurement(cores=self._hardware.cpu_count))

            def reached(so_far: Measurement) -> None:
                self.progress = so_far
                if so_far.why is not None:
                    self._hold(measurement=so_far)

            measurement = await selftest.measure(
                workspace=workspace,
                settings=self._settings,
                cores=self._hardware.cpu_count,
                worst_lag=self._worst_lag,
                worst_wait=self._worst_wait,
                report=reached,
                storages=storages,
                fell_behind=self._fell_behind,
                budget=budget,
                kept=kept.measurement if kept is not None else None,
                done=None if carried is None else carried.measurement,
            )
            if measurement.failed:
                source = None
                await self.hold_whole()
                if measurement.failed != OUT_OF_TIME:
                    failed = FailedRun(measurement.failed, _folders_of(storages), now())
                    await self._rates.remember_failed(self._hardware.profile, failed)
                log.info("performance.benchmark.whole_held", why=measurement.failed)
            else:
                source = await self._measure_more(workspace, found, budget, carried)
            advice = self.recommend(measurement, current=current, run=found)
            self.unsure = cut_or_not_sure(budget, measurement, found.card)
            if measurement.failed is None:
                try:
                    if await self._measure_together(
                        measurement, advice, workspace, source, storages, current, found, budget
                    ):
                        measurement = with_searched_reads(measurement, found.together)
                        advice = self.recommend(measurement, current=current, run=found)
                except Exception:
                    await self._settle(measurement, advice, found, storages)
                    raise
            self.unsure = cut_or_not_sure(budget, measurement, found.card)
            found.notes.extend([cut_said(budget.cut())] if budget.cut() else [])
            found.notes.extend(line for one in measurement.storages for line in one.archives_said())
            await self._settle(measurement, advice, found, storages)
        finally:
            state.running = False
            self.progress = None
            self.budget = None
            self._count_caused(before)
            await asyncio.gather(*self._holding, return_exceptions=True)
            self._holding.clear()
            await asyncio.to_thread(_discard, workspace)

    def _hold(
        self,
        *,
        measurement: Measurement | None = None,
        card: CardCurve | None = None,
        models: tuple[ModelCurve, ...] | None = None,
    ) -> None:
        held = self._held
        self._held = Pending(
            measurement if measurement is not None else held.measurement,
            card if card is not None else held.card,
            models if models is not None else held.models,
            at=now(),
        )
        self._holding.append(asyncio.ensure_future(self._save_held(self._held)))

    async def _save_held(self, pending: Pending) -> None:
        kept = await self._rates.load(self._hardware.profile)
        if kept is not None:
            await self._rates.save(replace(kept, pending=pending))

    def step(self) -> str | None:
        return self.budget.stages[-1].name if self.budget and self.budget.stages else None

    def left(self) -> float | None:
        return None if self.budget is None else selftest_time.seconds_left(self.budget)

    async def estimated_left(self) -> float | None:
        budget = self.budget
        if budget is None:
            return None
        kept = await self._rates.load(self._hardware.profile)
        lengths = kept.lengths if kept is not None else {}
        return selftest_time.left_or_limit(budget, lengths, kind=WHOLE_KIND)

    async def whole_length(self) -> tuple[float, bool]:
        last = await self.lasted(WHOLE_KIND)
        return (WHOLE_SECONDS, False) if last is None else (min(last, WHOLE_SECONDS), True)

    def _count_caused(self, before: tuple[int, int]) -> None:
        loop, threads = self._stalls()
        self.caused = (self.caused[0] + loop - before[0], self.caused[1] + threads - before[1])

    async def lasted(self, kind: str) -> float | None:
        kept = await self._rates.load(self._hardware.profile)
        return None if kept is None else kept.lengths.get(kind)

    async def keep_length(self, kind: str, seconds: float) -> None:
        kept = await self._rates.load(self._hardware.profile)
        if kept is not None:
            await self._rates.save(replace(kept, lengths={**kept.lengths, kind: round(seconds, 1)}))

    async def _settle(
        self,
        measurement: Measurement,
        advice: list[Recommendation],
        found: Found,
        storages: Sequence[StorageToMeasure],
    ) -> None:
        self.stood = None
        if measurement.failed is None:
            await asyncio.gather(*self._holding, return_exceptions=True)
            self._holding.clear()
            kept = await self._rates.load(self._hardware.profile)
            earlier = kept.measurement if kept is not None else None
            if kept and earlier and earlier.best is not None and measurement.best is None:
                await self._rates.save(replace(kept, pending=None))
                await self._show_kept(kept, earlier)
                self.stood = kept.measured_at
                log.info("performance.selftest.kept_result_stands", why=measurement.why)
                return
            await self._keep(measurement, found, storages, kept)
        self._show(measurement, advice, found)

    async def _keep(
        self,
        measurement: Measurement,
        found: Found,
        storages: Sequence[StorageToMeasure],
        kept: MachineRates | None,
    ) -> None:
        stages = selftest_time.stage_lengths(self.budget, kind=WHOLE_KIND) if self.budget else {}
        rates = MachineRates.from_measurement(
            self._hardware.profile,
            measurement,
            now=now(),
            card=found.card,
            models=found.models,
            together=found.together,
            lengths={**(kept.lengths if kept is not None else {}), **stages},
        )
        if kept is not None:
            rates = replace(rates, storages={**kept.storages, **rates.storages})
        await self._rates.save(
            replace(rates, numbers=await self.automatic(), unsure=frozenset(self.unsure))
        )
        await self.use_measured()
        curves = {curve.storage: curve for curve in measurement.storages}
        for one in storages:
            if one.storage in curves:
                await self._remember(one, curves[one.storage])
        log.info(
            "performance.selftest.rates_kept",
            profile=rates.profile,
            decode_fps=rates.decode_fps,
            seek_seconds=rates.seek_seconds,
            storages=len(rates.storages),
            together=rates.together is not None,
        )

    async def _measure_together(
        self,
        measurement: Measurement,
        advice: list[Recommendation],
        workspace: Path,
        source: Path | None,
        storages: Sequence[StorageToMeasure],
        current: dict[str, int],
        found: Found,
        budget: Budget | None = None,
    ) -> bool:
        plan = measure_together.plan_for(
            advice,
            card=found.card,
            models=found.models,
            storages=measurement.storages,
            current=current,
        )
        if self._together is None or plan is None:
            return False
        machine = Machine(
            clip=workspace / selftest.CLIP_NAME,
            source=source,
            workspace=workspace,
            settings=self._settings,
            hardware=self._hardware,
            preview_command=self._preview,
            card=found.card,
        )
        passes = await self._passes() if self._passes is not None else ()
        stage = (budget or Budget()).stage(TOGETHER)
        left = stage.at - stage.clock() if math.isfinite(stage.at) else 0.0
        found.together = await stage.within(
            self._together(
                plan,
                machine,
                passes=passes,
                to_read=storages,
                readings=Readings(self._worst_lag, self._worst_wait, self._fell_behind),
                room=room_for(measurement, found.card, current, self._hardware.cpu_count),
                ceilings={
                    one.storage: one.ceiling
                    for one in measurement.storages
                    if one.ceiling is not None
                },
                search_seconds=max(0.0, left - measure_together.TOGETHER_SECONDS - SEARCH_SPARE),
            ),
            grace=GRACE_SECONDS,
        )
        if found.together is None:
            return False
        found.notes.extend(found.together.said())
        return True

    async def _measure_more(
        self, workspace: Path, found: Found, budget: Budget, carried: Pending | None = None
    ) -> Path | None:
        if self._preview is None and self._passes is None:
            return None
        previews = budget.stage(PREVIEWS)
        source: Path | None = None
        try:
            source = await previews.within(measure_encoder.build_source(workspace, self._settings))
        except (FFmpegError, OSError) as error:
            log.warning("performance.selftest.no_source", error=str(error))
        if carried is not None and carried.card is not None and carried.card.why is not None:
            found.card = carried.card
        elif self._preview is not None:
            roots = [root for one in await self._storages() for root in one.roots]
            videos = await previews.within(measure_encoder.library_videos(roots, self._settings))
            card = measure_encoder.measure_card(
                source=source,
                videos=videos or (),
                workspace=workspace,
                settings=self._settings,
                hardware=self._hardware,
                preview=self._preview,
                worst_lag=self._worst_lag,
                worst_wait=self._worst_wait,
                fell_behind=self._fell_behind,
                deadline=previews,
                kept=_kept_previews(await self._rates.load(self._hardware.profile)),
            )
            found.card = await previews.within(card, grace=GRACE_SECONDS) or CardCurve(
                encoder="", decodes_on_card=False, failed=OUT_OF_TIME
            )
            if found.card.why is not None:
                self._hold(card=found.card)
        if carried is not None and carried.models:
            found.models = carried.models
        elif self._passes is not None:
            passes = await self._passes()
            if self._tune is not None and passes:
                tuning = budget.stage(TUNING)
                told = await tuning.within(
                    self._tuned(passes, carried=carried is not None, until=tuning.at),
                    grace=GRACE_SECONDS,
                )
                found.notes.extend(told or [])
            found.models = await self._measure_models(source, budget.stage(MODELS), passes)
            if found.models and not any(one.failed == OUT_OF_TIME for one in found.models):
                self._hold(models=found.models)
        found.notes.extend(found.said())
        return source

    async def _tuned(
        self, passes: Sequence[ModelPass], *, carried: bool = False, until: float | None = None
    ) -> list[str]:
        if self._tune is None or not passes:
            return []
        tasks = (await self._current()).get(selftest.WORKER_COUNT_KEY, 0)
        side_by_side = resolve_worker_count(tasks, self._hardware)
        timed = {} if until is None or not math.isfinite(until) else {"until": until}
        found = await self._tune(passes, skip_measured=carried, side_by_side=side_by_side, **timed)
        return [line for one in found for line in one.said]

    async def tune_new(self, names: Sequence[str], seconds: float = TUNE_NEW_SECONDS) -> list[str]:
        if self._passes is None:
            return []
        passes = [one for one in await self._passes() if one.name in names]
        del seconds
        return await self._tuned(passes, carried=True)

    async def _measure_models(
        self, source: Path | None, models: Deadline, passes: Sequence[ModelPass]
    ) -> tuple[ModelCurve, ...]:
        curves: list[ModelCurve] = []
        for index, one in enumerate(passes):
            part = models.part(len(passes) - index)
            measuring = measure_models.measure_pass(
                one,
                source=source,
                seconds=measure_encoder.SOURCE_SECONDS,
                settings=self._settings,
                deadline=part,
            )
            curve = await part.within(measuring, grace=GRACE_SECONDS)
            models.cut = models.cut or part.cut
            gone = ModelCurve(one.name, one.family, one.device, failed=OUT_OF_TIME)
            curves.append(curve or replace(gone, share_key=one.share_key))
        return tuple(curves)

    async def measure_storage(self, storage: str) -> StorageCurve | None:
        async with self._one_at_a_time:
            one = next((each for each in await self._storages() if each.storage == storage), None)
            if one is None or self.state.running:
                return None
            return await self._measure_one(one)

    async def _measure_one(self, one: StorageToMeasure) -> StorageCurve:
        storage = one.storage
        state = self.state
        state.running = True
        before = self._stalls()
        try:
            curve = await _alone(one)
            kept = await self._rates.load(self._hardware.profile)
            earlier = kept.measurement if kept is not None else None
            if earlier is None:
                earlier = Measurement(cores=self._hardware.cpu_count)
            merged = replace(
                earlier,
                storages=(*(c for c in earlier.storages if c.storage != storage), curve),
            )
            found = Found()
            if kept is not None:
                found = Found(card=kept.card, models=kept.models, together=kept.together)
                found.notes = found.said()
            current = await self._current()
            self._show(merged, self.recommend(merged, current=current, run=found), found)
            await self._remember(one, curve)
            rate = storage_rate(curve)
            if kept is not None and rate is not None:
                await self._rates.save(
                    replace(
                        kept,
                        measured_at=now(),
                        storages={**kept.storages, storage: rate},
                        measurement=merged,
                        told={key: one for key, one in kept.told.items() if key != storage},
                    )
                )
                log.info("performance.selftest.storage_kept", storage=storage, at_once=rate.at_once)
            return curve
        finally:
            state.running = False
            self._count_caused(before)


SEARCH_SPARE = 10.0


async def _alone(one: StorageToMeasure) -> StorageCurve:
    quiet = selftest.StorageQuiet(one.storage, count_ours=False, give_up=selftest.GIVE_UP_SECONDS)
    try:
        return await selftest.measure_storage(one, quiet=quiet)
    except selftest.ReadByOthers:
        log.info("performance.selftest.storage_read_by_others", storage=one.storage)
        return StorageCurve(one.storage, one.label, one.remote, why=choosing.BUSY, sure=False)


def room_for(
    measurement: Measurement, card: CardCurve | None, current: dict[str, int], threads: int
) -> mixes.Room:
    widest = max((one.at_once for one in card.levels if one.counted), default=1) if card else 1
    typed = {
        name
        for name, key in (
            ("tasks", selftest.WORKER_COUNT_KEY),
            ("previews", selftest.GENERATION_LIMIT_KEY),
        )
        if current.get(key, 0)
    }
    if current.get(selftest.SHARE_READS_KEY, 0):
        typed |= {one.storage for one in measurement.storages if one.remote}
    return mixes.Room(
        most_tasks=max(1, threads - 1),
        most_previews=widest,
        readers={
            one.storage: tuple(
                level.at_once for level in one.eligible if level.megabytes_per_second > 0
            )
            for one in measurement.storages
        },
        typed=frozenset(typed),
    )


def _folders_of(storages: Sequence[StorageToMeasure]) -> tuple[str, ...]:
    return tuple(sorted(str(root) for one in storages for root in one.roots))


def with_searched_reads(measurement: Measurement, together: Together | None) -> Measurement:
    search = together.search if together is not None else None
    if search is None:
        return measurement
    widths = dict(search.settled.reads)
    storages = tuple(
        replace(one, searched=widths[one.storage])
        if one.storage in widths
        and one.used is not None
        and widths[one.storage] != one.used.at_once
        and one.why is not None
        and any(level.at_once == widths[one.storage] for level in one.levels)
        else one
        for one in measurement.storages
    )
    return replace(measurement, storages=storages)


CARRY_ON_SECONDS = 2 * 24 * 3600


def carried_on(kept: MachineRates | None) -> Pending | None:
    pending = kept.pending if kept is not None else None
    if pending is None or now() - pending.at > CARRY_ON_SECONDS:
        return None
    return pending


def again(kept: MachineRates) -> bool:
    return kept.measurement is not None and kept.first_part


def cut_or_not_sure(
    budget: Budget, measurement: Measurement, card: CardCurve | None
) -> frozenset[str]:
    cut = {key for one in budget.cut() for key in MOVES.get(one, ())}
    return frozenset(cut) | not_sure(measurement, card)


def unsure_of(kept: MachineRates, measurement: Measurement) -> frozenset[str]:
    unsure = not_sure(measurement, kept.card) if kept.unsure is None else kept.unsure
    return unsure | SHORT_RESULT_LEFT if kept.first_part else unsure


def not_sure(measurement: Measurement, card: CardCurve | None) -> frozenset[str]:
    keys: set[str] = set()
    if measurement.why is not None and not measurement.sure:
        keys |= MOVES[ENCODING]
    if any(one.why is not None and not one.sure for one in measurement.storages):
        keys |= MOVES[STORAGE]
    if card is not None and card.why is not None and not card.sure:
        keys |= MOVES[PREVIEWS]
    return frozenset(keys)


def _kept_previews(kept: MachineRates | None) -> int | None:
    card = kept.card if kept is not None else None
    return card.chosen if card is not None and card.why is not None else None


def _discard(workspace: Path) -> None:
    import shutil

    shutil.rmtree(  # nosemgrep: sift-no-file-removal-outside-delete-trash
        workspace, ignore_errors=True
    )


SELF_TEST_RUNNER: Part[SelfTestRunner] = Part("self_test_runner")
