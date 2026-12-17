# SPDX-License-Identifier: AGPL-3.0-or-later
"""The one self-test run there may be at a time, which the benchmark job calls. What a run reads is
handed in as callables, since the watches are built later in the boot."""

from __future__ import annotations

import asyncio
import contextlib
import math
import tempfile
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from sift.kernel.config import Settings
from sift.kernel.content.mounts import storage_of
from sift.kernel.hardware import HardwareReport
from sift.kernel.log import get_logger
from sift.kernel.media import FFmpegError, ReadRates
from sift.kernel.wiring import Part
from sift.slices.performance import (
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
    FIRST_PART_SECONDS,
    FIRST_PART_SHARES,
    GRACE_SECONDS,
    MODELS,
    OFF_CLOCK,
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
from sift.slices.performance.rates import MachineRates, Pending, RatesStore, StorageRate, now
from sift.slices.performance.selftest import (
    OUT_OF_TIME,
    Measurement,
    Recommendation,
    SelfTest,
    StorageCurve,
    StorageToMeasure,
)

if TYPE_CHECKING:
    from sift.slices.performance.tuning import Tuning

log = get_logger(__name__)

#: Said under a run that found no library folder to read.
NO_FOLDER = "No library folder yet, so no network share was measured."


#: Left by a first part to the full run, which measures previews the way they're built.
FULL_RUN_ONLY = frozenset({selftest.GENERATION_LIMIT_KEY})


def _ladders(first_part: bool) -> Callable[..., Awaitable[Measurement]]:
    """Each width read in turns; a first part reads fewer widths with shorter readings, and where
    it can't tell starts from careful numbers."""
    if not first_part:
        return selftest.measure
    return partial(
        selftest.measure,
        levels=selftest.FIRST_LEVELS,
        least_seconds=selftest.FIRST_ENCODE_READING_SECONDS,
        measure_one_storage=partial(
            selftest.measure_storage, least_seconds=selftest.FIRST_STORAGE_READING_SECONDS
        ),
    )


#: The most the short run after downloaded models takes.
TUNE_NEW_SECONDS = 120.0

#: The settings a stage's figures move: where it was cut short, they're only suggested.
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
    return (
        f"To finish in time, the benchmark stopped {listed} early. What it measured there comes "
        f"from fewer rounds, so Sift only suggests what it found."
    )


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
    """The stored settings, not the resolved ones: an automatic setting reads 0 beside its advice."""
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
    """Every storage the library sits on, with its folders: nine folders on one share are one
    share, and it's the share that serves a number of readers."""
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
    """What a run measured past the CPU and storage ladders, and its sentences for the screen."""

    notes: list[str] = field(default_factory=list)
    card: CardCurve | None = None
    models: tuple[ModelCurve, ...] = ()
    together: Together | None = None

    def said(self) -> list[str]:
        card = self.card.said() if self.card is not None else []
        together = self.together.said() if self.together is not None else []
        return [*card, *(line for one in self.models for line in one.said()), *together]


class SelfTestRunner:
    """Starts a run, keeps the one in flight, and files its rates when it finishes."""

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
        """The loop's and the threads' stalls since Sift started that a run caused on purpose."""
        self.card: CardCurve | None = None
        self.models: tuple[ModelCurve, ...] = ()
        self.together: Together | None = None
        self.state = SelfTest()
        """The result on screen: the last run that ended, or the one kept. Replaceable."""
        self.progress: Measurement | None = None
        """How far the run going has measured; None while it waits or when none is going."""
        self.notes: list[str] = []
        """What the last run could not measure or had to pause, in sentences for the screen."""
        self.unsure: frozenset[str] = frozenset()
        """The settings the last run measured only in part, which Sift never sets by itself."""
        self._task: asyncio.Task[None] | None = None
        self._recalled = False
        self.budget: Budget | None = None
        """The run going's clock and stages; None when none goes."""
        self.first_part = False
        self._typical: dict[str, float] = {}
        self._held = Pending(Measurement(cores=hardware.cpu_count))
        self._holding: list[asyncio.Future[None]] = []

    def start(self, *, first_part: bool = False, since: float | None = None) -> bool:
        """Begin a run unless one is going; `since` starts its clock, the drain included."""
        if self.state.running:
            return False
        self.state.running = True
        self.progress = None
        self._task = asyncio.create_task(self._run(first_part=first_part, since=since))
        return True

    async def ask(self, requested_by: str | None) -> str | None:
        """Queue a whole run that suggests, unless one is coming. The job's id, or None."""
        return await self._ask(requested_by)

    async def recall(self) -> None:
        """Put this hardware's kept measurement back on the screen, once, never over a newer run."""
        if self._recalled or self.state.measurement is not None:
            return
        self._recalled = True
        kept = await self._rates.load(self._hardware.profile)
        if kept is None or kept.measurement is None:
            return
        found = Found(card=kept.card, models=kept.models, together=kept.together)
        found.notes = found.said()
        current = await self._current()
        self._show(
            kept.measurement, self.recommend(kept.measurement, current=current, run=found), found
        )

    def _show(self, measurement: Measurement, advice: list[Recommendation], found: Found) -> None:
        self.card, self.models, self.together = found.card, found.models, found.together
        self.notes = found.notes
        self.state.measurement = measurement
        self.state.recommendations = advice
        self.state.finished_at = time.monotonic()

    def recommend(
        self, measurement: Measurement, *, current: dict[str, int], run: Found | None = None
    ) -> list[Recommendation]:
        """The CPU's advice, with previews from the GPU, held to what kept up together, and
        recognition's share from its model: the shown run's, or `run`'s."""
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
        """Seconds of one worker for one file, by family, from the models measured and kept."""
        kept = await self._rates.load(self._hardware.profile)
        if kept is None:
            return measure_models.prices(self.models)
        return measure_models.prices(kept.models, seek_seconds=kept.seek_seconds or 0.0)

    async def measured(self) -> bool:
        """Whether this hardware has rates on file from an earlier run."""
        return await self._rates.load(self._hardware.profile) is not None

    async def whole_to_come(self) -> bool:
        kept = await self._rates.load(self._hardware.profile)
        return kept is not None and (kept.first_part or again(kept))

    async def whole_due(self) -> bool:
        """Whether Sift runs a whole run by itself at the next quiet moment: after a first part,
        after a result measured the earlier way, or where the last run couldn't tell."""
        kept = await self._rates.load(self._hardware.profile)
        if kept is None or kept.whole_stopped:
            return False
        return kept.first_part or again(kept)

    async def hold_whole(self) -> None:
        kept = await self._rates.load(self._hardware.profile)
        if kept is not None:
            await self._rates.save(replace(kept, whole_stopped=True))

    async def first_values(self) -> dict[str, int]:
        """What the kept quick part set each setting to; a setting since moved is a person's."""
        kept = await self._rates.load(self._hardware.profile)
        measurement = kept.measurement if kept is not None else None
        if measurement is None:
            return {}
        advice = self.recommend(measurement, current={}, run=Found())
        return {one.key: one.suggested for one in advice if one.key not in FULL_RUN_ONLY}

    async def rates(self) -> MachineRates | None:
        """This hardware's rates, or None where it has never been measured."""
        return await self._rates.load(self._hardware.profile)

    async def folders(self) -> dict[str, str]:
        """The library folders on each storage now, which outlive no measurement."""
        return {one.storage: one.label for one in await self._storages()}

    async def read_rates(self, path: Path) -> ReadRates | None:
        """This machine's rates for reading `path`, its share's own where measured; None if never."""
        rates = await self._rates.load(self._hardware.profile)
        if rates is None:
            return None
        where = await asyncio.to_thread(storage_of, path)
        return rates.for_reading(where.key if where.remote else None)

    async def measure(self) -> None:
        """Ask for a run, as a Build on a machine never measured does: queued, not awaited."""
        await self._ask(None)

    async def run(self, *, first_part: bool = False, since: float | None = None) -> None:
        """Run the test and wait for it: the one in flight if there is one, a new one if not."""
        self.start(first_part=first_part, since=since)
        # Not shielded: a caller canceled cancels the run, and waits here while its tools end.
        if self._task is not None:  # pragma: no branch (the task is always held by here)
            await self._task

    async def _run(self, *, first_part: bool = False, since: float | None = None) -> None:
        """The test, on its own task; shown and kept only once it ends, so a cancel keeps the last."""
        budget = Budget(
            FIRST_PART_SECONDS if first_part else WHOLE_SECONDS,
            FIRST_PART_SHARES if first_part else WHOLE_SHARES,
            started=since,
            off_clock=frozenset() if first_part else OFF_CLOCK,
        )
        await self.recall()
        kept = await self._rates.load(self._hardware.profile)
        self._typical = dict(kept.lengths) if kept is not None else {}
        self.budget, self.first_part = budget, first_part
        state = self.state
        current = await self._current()
        storages = await self._storages()
        found = Found(notes=[] if storages else [NO_FOLDER])
        workspace = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="sift-selftest-"))
        before = self._stalls()
        try:
            carried = None if first_part else carried_on(kept)
            self._held = carried or Pending(Measurement(cores=self._hardware.cpu_count))

            def reached(partial: Measurement) -> None:
                self.progress = partial
                if not first_part and partial.why is not None:
                    self._hold(measurement=partial)

            measurement = await _ladders(first_part)(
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
                **({} if carried is None else {"done": carried.measurement}),
            )
            if first_part or measurement.failed:
                source = None
                if not first_part and measurement.failed:
                    # Asked again at every quiet moment it would fail the same way; the person's
                    # own Run now still runs it.
                    await self.hold_whole()
                    log.info("performance.benchmark.whole_held", why=measurement.failed)
            else:
                source = await self._measure_more(workspace, found, budget, carried)
            advice = self.recommend(measurement, current=current, run=found)
            if first_part and measurement.failed is None:
                await self._keep(measurement, found, first_part=True)
            elif measurement.failed is None:
                try:
                    if await self._measure_together(
                        measurement, advice, workspace, source, storages, current, found, budget
                    ):
                        measurement = with_searched_reads(measurement, found.together)
                        advice = self.recommend(measurement, current=current, run=found)
                except Exception:
                    # The combined run broke, not the run: the separate results stand.
                    await self._keep(measurement, found)
                    self._show(measurement, advice, found)
                    raise
                await self._keep(measurement, found)
            self.unsure = frozenset(
                {key for one in budget.cut() for key in MOVES.get(one, ())}
                | not_sure(measurement, found.card)
            )
            found.notes.extend([cut_said(budget.cut())] if budget.cut() else [])
            self._show(measurement, advice, found)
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
        """Keep what the whole run going has finished, so a stop carries on from it next time."""
        held = self._held
        self._held = Pending(
            measurement if measurement is not None else held.measurement,
            card if card is not None else held.card,
            models if models is not None else held.models,
            at=now(),
        )
        self._holding.append(asyncio.ensure_future(self._save_held(self._held)))

    async def _save_held(self, pending: Pending) -> None:
        # Never a first row: one holding only part of a run would make the device read as measured.
        kept = await self._rates.load(self._hardware.profile)
        if kept is not None:
            await self._rates.save(replace(kept, pending=pending))

    def step(self) -> str | None:
        """The stage the run going is in, by its budget name; None before the first or between runs."""
        return self.budget.stages[-1].name if self.budget and self.budget.stages else None

    def left(self) -> tuple[float, bool] | None:
        """The run going's seconds left, and whether this device's last run of its kind timed it."""
        if self.budget is None:
            return None
        kind = _kind(self.first_part)
        left = selftest_time.seconds_left(self.budget, self._typical, kind=kind)
        timed = any(name.startswith(f"{kind}.") for name in self._typical)
        return None if left is None else (left, timed)

    async def whole_length(self) -> tuple[float, bool]:
        """How long a whole run takes here, worked out as `left` is; the run's limit where untimed."""
        kept = await self._rates.load(self._hardware.profile)
        typical = kept.lengths if kept is not None else {}
        left = selftest_time.seconds_left(
            Budget(WHOLE_SECONDS, WHOLE_SHARES), typical, kind=_kind(False)
        )
        timed = any(name.startswith(f"{_kind(False)}.") for name in typical)
        return (WHOLE_SECONDS if left is None else left), timed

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

    async def _keep(
        self, measurement: Measurement, found: Found, *, first_part: bool = False
    ) -> None:
        # What was held part way is saved first, so the finished run replaces it.
        await asyncio.gather(*self._holding, return_exceptions=True)
        self._holding.clear()
        kept = await self._rates.load(self._hardware.profile)
        # Each stage's length, so the next run of this kind can say how long it has left.
        stages = (
            selftest_time.stage_lengths(self.budget, kind=_kind(first_part)) if self.budget else {}
        )
        rates = MachineRates.from_measurement(
            self._hardware.profile,
            measurement,
            now=now(),
            card=found.card,
            models=found.models,
            together=found.together,
            lengths={**(kept.lengths if kept is not None else {}), **stages},
            first_part=first_part,
        )
        if kept is not None:
            rates = replace(rates, storages={**kept.storages, **rates.storages})
        await self._rates.save(rates)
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
        """The last step, the recommended numbers all running at the same time; whether it ran."""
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
        """The card's previews and each installed model, on one 1080p clip, which is handed back.
        What a stopped run finished of them is `carried` on."""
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
            card = measure_encoder.measure_card(
                source=source,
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
            # Each model's size and device first: what the models are then priced at.
            passes = await self._passes()
            began = time.monotonic()
            found.notes.extend(await self._tuned(passes, carried=carried is not None))
            budget.outside(TUNING, time.monotonic() - began)
            found.models = await self._measure_models(source, budget.stage(MODELS), passes)
            if found.models and not any(one.failed == OUT_OF_TIME for one in found.models):
                self._hold(models=found.models)
        found.notes.extend(found.said())
        return source

    async def _tuned(self, passes: Sequence[ModelPass], *, carried: bool = False) -> list[str]:
        """Each installed model's size and device on its GPU, in steps each kept as it is done and
        with no length in all (`tuning.tune_all`); what could not be measured, in sentences. A
        stopped run carried on tunes only what it had not reached. The files described side by
        side are the tasks set; with the pictures each hands a model, the most a group can be."""
        if self._tune is None or not passes:
            return []
        tasks = (await self._current()).get(selftest.WORKER_COUNT_KEY, 0)
        side_by_side = tasks or self._hardware.worker_concurrency
        found = await self._tune(passes, skip_measured=carried, side_by_side=side_by_side)
        return [line for one in found for line in one.said]

    async def tune_new(self, names: Sequence[str], seconds: float = TUNE_NEW_SECONDS) -> list[str]:
        """The short run after a press that downloads models: only the passes named, each model's
        size and device on its GPU. What could not be measured, in sentences."""
        if self._passes is None:
            return []
        passes = [one for one in await self._passes() if one.name in names]
        del seconds  # the steps end on their answers, each kept as it is done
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
        """Measure one storage and keep its number beside this hardware's rates, the rest kept.
        None where no library folder is on it any more."""
        one = next((each for each in await self._storages() if each.storage == storage), None)
        if one is None:
            return None
        state = self.state
        state.running = True
        before = self._stalls()
        try:
            curve = await selftest.measure_storage(one)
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
            best = curve.best
            # Never a first row: one holding only a share would make the device read as measured.
            if kept is not None and best is not None:
                await self._rates.save(
                    replace(
                        kept,
                        measured_at=now(),
                        storages={
                            **kept.storages,
                            storage: StorageRate(
                                at_once=best.at_once,
                                megabytes_per_second=best.megabytes_per_second,
                                seek_seconds=best.seconds_per_seek,
                            ),
                        },
                        measurement=merged,
                    )
                )
                log.info("performance.selftest.storage_kept", storage=storage, at_once=best.at_once)
            return curve
        finally:
            state.running = False
            self._count_caused(before)


#: Seconds of the all-together stage kept back from the search, for its windows' ends.
SEARCH_SPARE = 10.0


def room_for(
    measurement: Measurement, card: CardCurve | None, current: dict[str, int], threads: int
) -> mixes.Room:
    """Where the search may move each number: tasks below the threads, previews to the widest the
    card counted, each storage's readers among the widths it was read at; a typed number stays."""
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
                level.at_once for level in one.levels if level.megabytes_per_second > 0
            )
            for one in measurement.storages
        },
        typed=frozenset(typed),
    )


def with_searched_reads(measurement: Measurement, together: Together | None) -> Measurement:
    """Each storage's readers as the search settled them, where it moved them to a width read."""
    search = together.search if together is not None else None
    if search is None:
        return measurement
    widths = dict(search.settled.reads)
    storages = tuple(
        replace(one, chosen=widths[one.storage])
        if one.storage in widths
        and widths[one.storage] != one.chosen
        and one.why is not None
        and any(level.at_once == widths[one.storage] for level in one.levels)
        else one
        for one in measurement.storages
    )
    return replace(measurement, storages=storages)


#: A stopped whole run is carried on by the next one started within this long; after, started over.
CARRY_ON_SECONDS = 2 * 24 * 3600


def carried_on(kept: MachineRates | None) -> Pending | None:
    """What a stopped whole run finished, where it is recent enough to carry on from."""
    pending = kept.pending if kept is not None else None
    if pending is None or now() - pending.at > CARRY_ON_SECONDS:
        return None
    return pending


#: A run that couldn't tell is tried again at a quiet moment no sooner than this after it.
AGAIN_AFTER_SECONDS = 6 * 3600


def again(kept: MachineRates) -> bool:
    """Whether a kept result is measured again by itself once: it came from single takes in order
    of width, or a part of it couldn't tell for sure."""
    measurement = kept.measurement
    if measurement is None:
        return False
    if measurement.measured_the_earlier_way:
        return True
    if now() - kept.measured_at < AGAIN_AFTER_SECONDS:
        return False
    return bool(not_sure(measurement, kept.card))


def not_sure(measurement: Measurement, card: CardCurve | None) -> frozenset[str]:
    """The settings whose figures Sift couldn't tell for sure: suggested, never set by itself."""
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


def _kind(first_part: bool) -> str:
    """A run's kind as its stage lengths are kept under: the benchmark job's own names for them."""
    return "first_part" if first_part else "whole"


def _discard(workspace: Path) -> None:
    """Remove the directory this run made under the system temp directory, and only that."""
    import shutil

    shutil.rmtree(  # nosemgrep: sift-no-file-removal-outside-delete-trash
        workspace, ignore_errors=True
    )


#: The runner, on the application: the screen's routes and the Build both reach it here.
SELF_TEST_RUNNER: Part[SelfTestRunner] = Part("self_test_runner")
