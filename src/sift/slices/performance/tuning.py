# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
import math
import time
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np

from sift.kernel.db import Database
from sift.kernel.hardware import HardwareReport
from sift.kernel.log import get_logger
from sift.kernel.ml import tuned
from sift.kernel.ml.runtime import AUTO, DeviceUnavailable, Loaded, OutOfMemory
from sift.kernel.ml.weights import Weight, WeightError
from sift.kernel.threads import in_turn, waits_on_storage
from sift.slices.performance.choosing import (
    BUSY,
    DISTURBED,
    NONE_FIT,
    OUT_OF_TIME,
    Choice,
    Figure,
    Unfit,
    choose,
)
from sift.slices.performance.measure_models import GROUPED, Ask, ModelPass, stepped
from sift.slices.performance.selftest import others_busy
from sift.slices.performance.tuning_answers import (
    _DISTINCT,
    AGREE,
    AGREE_ELSE,
    Runs,
    _row_shape,
    agreement,
    answers_agree,
    as_frames,
    expected_answers,
    picture_like,
)

log = get_logger(__name__)

GROUP_SIZES = (1, 2, 4, 8, 16, 32)
READING_SECONDS = 0.3
SIZE_SECONDS = 600.0
DEVICE_SECONDS = 600.0
QUIET_WAIT_SECONDS = 600.0

LEAD_IN = 0.25
LEAD_IN_SECONDS = 0.5
LEAD_IN_MOST = 20
CPU_SHARE = 0.25

_CARD, _CPU = 0, 1


@dataclass(frozen=True)
class Tuning:
    name: str
    card: str
    sizes: dict[str, tuple[int, bool]] = field(default_factory=dict)
    pad_from: dict[str, int] = field(default_factory=dict)
    device: str | None = None
    wrong: tuple[str, ...] = ()
    seconds: float = 0.0
    said: tuple[str, ...] = ()


def _grouped(one: ModelPass) -> list[Ask]:
    seen: dict[str, Ask] = {}
    for ask in one.asks:
        if ask.weight.role in GROUPED and ask.weight.id not in seen:
            seen[ask.weight.id] = ask
    return list(seen.values())


def pictures_a_file(ask: Ask) -> int:
    return max(1, ask.shape[0]) * max(1, ask.times)


def pictures_waiting(ask: Ask, side_by_side: int | None) -> int | None:
    return None if side_by_side is None else max(1, side_by_side) * pictures_a_file(ask)


def _held_rows(weight: Weight, card: str, hardware: HardwareReport) -> int:
    return tuned.chosen(weight, card, hardware).rows


def pad_from(choice: Choice, rows: int) -> int:
    one, group = choice.figure(1), choice.figure(rows)
    if rows < 2 or one is None or group is None or not one.readings or not group.readings:
        return 0
    each = 1.0 / one.middle
    together = rows / group.middle
    return min(rows, max(2, math.floor(together / each) + 1))


CLIMB_GAIN = 0.10
NEAR = 3
PAUSE = 5.0


async def tune_size(
    runner: Runs,
    weight: Weight,
    shape: tuple[int, ...],
    expected: np.ndarray,
    *,
    card: str,
    held: int,
    busy: Callable[[], bool] = others_busy,
    seconds: float = SIZE_SECONDS,
    sizes: Sequence[int] = GROUP_SIZES,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    poll: float | None = 1.0,
    outputs: Sequence[str] | None = None,
    waiting: int | None = None,
    stepped_by: Ask | None = None,
) -> tuple[Choice, bool]:
    if waiting is not None:
        sizes = [rows for rows in sizes if rows <= max(1, waiting)] or [1]
    inputs = picture_like(shape, _DISTINCT)
    sized = _Sizing(
        runner,
        weight,
        card,
        inputs,
        as_frames(inputs) if by_step(stepped_by, card) else None,
        expected,
        AGREE.get(weight.role, AGREE_ELSE),
        outputs,
        stepped_by,
        clock,
    )
    end = clock() + seconds

    climbed, unfit = await _climb(sized, sizes, busy, end, sleep)
    sized.close()
    if not climbed:
        why = BUSY if busy() else NONE_FIT if unfit else OUT_OF_TIME
        return Choice(None, why, _climb_figures(climbed, unfit)), sized.wrong_alone

    order = sorted(climbed)
    best = order.index(max(order, key=lambda rows: climbed[rows]))
    near = order[max(0, best - 1) : best + 2][:NEAR]
    sized.alone = len(near) == 1 or card != "amd"
    choice = await choose(
        near,
        sized.in_turn,
        least_seconds=READING_SECONDS,
        seconds=max(0.0, end - clock()),
        kept=held if held in near else None,
        busy=busy,
        clock=clock,
        sleep=sleep,
        poll=poll,
    )
    sized.close()
    return _with_climb(choice, climbed, unfit, near, held, card, waiting), sized.wrong_alone


def _with_climb(
    choice: Choice,
    climbed: Mapping[int, float],
    unfit: Mapping[int, str],
    near: Sequence[int],
    held: int,
    card: str,
    waiting: int | None,
) -> Choice:
    others = _climb_figures(
        {rows: rate for rows, rate in climbed.items() if rows not in near}, unfit
    )
    choice = replace(choice, figures=(*choice.figures, *others))
    if card == "amd" and waiting is not None and waiting > 1:
        choice = _as_groups_come(choice, waiting)
    standing = choice.standing
    if held not in near and not _beaten(held, climbed, unfit):
        standing = tuple(sorted({*standing, held}))
    return replace(choice, standing=standing)


@dataclass
class _Sizing:
    runner: Runs
    weight: Weight
    card: str
    inputs: np.ndarray
    frames: np.ndarray | None
    expected: np.ndarray
    tolerance: float
    outputs: Sequence[str] | None
    stepped_by: Ask | None
    clock: Callable[[], float]
    loaded: dict[int, Loaded] = field(default_factory=dict)
    checked: set[int] = field(default_factory=set)
    wrong_alone: bool = False
    alone: bool = True
    last: int = 0

    def load(self, rows: int) -> Loaded:
        if rows not in self.loaded:
            weight = self.weight
            as_rows = (
                replace(
                    weight,
                    id=f"{weight.id}~{rows}",
                    file_of=weight.id,
                    group_rows=rows,
                    pad_from=rows,
                )
                if self.card == "amd"
                else weight
            )
            self.loaded[rows] = self.runner.load(as_rows)
        return self.loaded[rows]

    def close(self) -> None:
        if self.card == "amd" and self.loaded:
            self.runner.unload()
            self.loaded.clear()

    @waits_on_storage
    def run(self, rows: int) -> float:
        picked = [index % _DISTINCT for index in range(rows)]
        try:
            if self.frames is not None and self.stepped_by is not None:
                self.load(rows)
                answer = stepped(self.runner, self.stepped_by, self.frames[picked])
            else:
                answer = self.runner.run(
                    self.load(rows), self.inputs[picked], outputs=self.outputs
                )[0]
        except OutOfMemory as error:
            if self.alone:
                raise Unfit(f"the GPU had no memory for {rows} together") from error
            raise Unfit(f"{rows} together didn't fit beside the other sizes held") from error
        except (DeviceUnavailable, WeightError, RuntimeError) as error:
            raise Unfit(str(error)) from error
        if rows not in self.checked:
            agreed = agreement(np.asarray(answer), self.expected[picked])
            if agreed < self.tolerance:
                self.wrong_alone = self.wrong_alone or rows == 1
                raise Unfit(f"answers at {rows} together differ from the CPU's ({agreed:.4f})")
            self.checked.add(rows)
        return float(rows)

    async def work(self, rows: int) -> float:
        return await asyncio.to_thread(self.run, rows)

    async def in_turn(self, rows: int) -> tuple[float, float]:
        if self.last != rows:
            await self.work(rows)
            self.last = rows
        began = self.clock()
        done = await self.work(rows)
        return done, self.clock() - began


async def _climb(
    sized: _Sizing,
    sizes: Sequence[int],
    busy: Callable[[], bool],
    end: float,
    sleep: Callable[[float], Awaitable[None]],
) -> tuple[dict[int, float], dict[int, str]]:
    clock = sized.clock
    climbed: dict[int, float] = {}
    unfit: dict[int, str] = {}
    for rows in sorted(sizes):
        while busy() and clock() < end:
            await sleep(min(PAUSE, max(0.01, end - clock())))
        if clock() >= end:
            break
        sized.close()
        try:
            await sized.work(rows)
            began, done = clock(), 0.0
            while True:
                done += await sized.work(rows)
                if clock() - began >= READING_SECONDS:
                    break
        except Unfit as error:
            unfit[rows] = str(error)
            log.info(
                "performance.tuned.unfit", model=sized.weight.id, card=sized.card, why=str(error)
            )
            break
        rate = done / max(clock() - began, 1e-9)
        before = climbed[max(climbed)] if climbed else None
        climbed[rows] = rate
        if before is not None and rate < before * (1 + CLIMB_GAIN):
            break
    return climbed, unfit


FAR_BEHIND = 0.2


def _beaten(rows: int, climbed: Mapping[int, float], unfit: Mapping[int, str]) -> bool:
    if any(rows >= one for one in unfit):
        return True
    if rows not in climbed:
        return False
    return climbed[rows] < (1 - FAR_BEHIND) * max(climbed.values())


def group_cost(rows: int, cost: Mapping[int, float], waiting: int) -> float:
    each = cost[1] if 1 in cost else cost[rows] / rows
    padded_from = min(rows, max(2, math.floor(cost[rows] / each) + 1)) if rows > 1 else 1
    total = 0.0
    for count in range(1, waiting + 1):
        full, rest = divmod(count, rows)
        seconds = full * cost[rows]
        if rest:
            seconds += cost[rows] if rest >= padded_from else rest * each
        total += seconds / count
    return total / waiting


def _as_groups_come(choice: Choice, waiting: int) -> Choice:
    cost = {
        one.candidate: one.candidate / one.middle
        for one in choice.figures
        if one.unfit is None and one.readings and one.middle > 0
    }
    if len(cost) < 2:
        return choice
    best = min(cost, key=lambda rows: group_cost(rows, cost, waiting))
    if best == choice.chosen:
        return choice
    log.info("performance.tuned.as_groups_come", rows=best, measured_full=choice.chosen)
    if choice.chosen is None:
        return replace(choice, standing=(best,))
    return replace(choice, chosen=best, standing=(best,))


def _climb_figures(climbed: Mapping[int, float], unfit: Mapping[int, str]) -> tuple[Figure, ...]:
    return (
        *(Figure(rows, (rate,)) for rows, rate in sorted(climbed.items())),
        *(Figure(rows, (), unfit=why) for rows, why in sorted(unfit.items())),
    )


def by_step(ask: Ask | None, card: str) -> bool:
    return ask is not None and ask.by_step and card != "amd"


def _single(one: ModelPass) -> list[Ask]:
    seen: dict[str, Ask] = {}
    for ask in one.asks:
        if ask.weight.role not in GROUPED and ask.weight.id not in seen:
            seen[ask.weight.id] = ask
    return list(seen.values())


@waits_on_storage
def one_file(
    runner: Runs,
    one: ModelPass,
    rows: dict[str, int],
    share: float = 1.0,
    clock: Callable[[], float] = time.monotonic,
) -> float:
    seconds = 0.0
    for ask in one.asks:
        loaded = runner.load(ask.weight)
        shape = _row_shape(ask)
        whole = ask.shape[0] * ask.times
        total = max(1, min(whole, math.ceil(whole * share)))
        group = max(1, rows.get(ask.weight.id, 1))
        if ask.shape[0] > 1 and ask.weight.role not in GROUPED:
            group = ask.shape[0]
        inputs = picture_like(shape, min(total, max(group, 1)))
        frames = as_frames(inputs) if ask.by_step else None
        done = 0
        began = clock()
        while done < total:
            some = min(group, total - done)
            if frames is not None:
                stepped(runner, ask, frames[:some])
            else:
                runner.run(loaded, inputs[:some], outputs=ask.outputs)
            done += some
        seconds += (clock() - began) * whole / done
    return seconds


async def tune_pass(
    one: ModelPass,
    database: Database,
    hardware: HardwareReport,
    *,
    card: str,
    runner_on: Callable[[str], Runs],
    words: Sequence[Ask] = (),
    busy: Callable[[], bool] = others_busy,
    side_by_side: int | None = None,
    sizes_of: Collection[str] | None = None,
    device_step: bool = True,
    size_seconds: float = SIZE_SECONDS,
    device_seconds: float = DEVICE_SECONDS,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    poll: float | None = 1.0,
) -> Tuning:
    started = clock()
    found = Tuning(name=one.name, card=card)
    on_card = runner_on(card)
    on_cpu = runner_on("cpu")
    tuning = _PassTuning(one, database, hardware, card, on_card, on_cpu, busy, clock, sleep, poll)
    try:
        sizes, pads = await tuning.sizes(sizes_of, side_by_side, device_step, size_seconds)
        if device_step:
            await tuning.answers_checked(words)
        found = replace(found, sizes=sizes, pad_from=pads, wrong=tuple(tuning.wrong))
        if one.device == AUTO and device_step:
            found = replace(found, device=await tuning.device(sizes, device_seconds))
    except (
        DeviceUnavailable,
        WeightError,
        OutOfMemory,
        RuntimeError,
        OSError,
        ValueError,
    ) as error:
        log.warning("performance.tuned.failed", feature=one.name, card=card, error=str(error))
        tuning.said.append(f"{one.name} couldn't be measured: {str(error).rstrip('.')}.")
    finally:
        for runner in (on_card, on_cpu):
            with contextlib.suppress(Exception):
                await asyncio.to_thread(runner.unload)
    return replace(found, seconds=clock() - started, said=tuple(tuning.said))


@dataclass
class _PassTuning:
    one: ModelPass
    database: Database
    hardware: HardwareReport
    card: str
    on_card: Runs
    on_cpu: Runs
    busy: Callable[[], bool]
    clock: Callable[[], float]
    sleep: Callable[[float], Awaitable[None]]
    poll: float | None
    said: list[str] = field(default_factory=list)
    wrong: list[str] = field(default_factory=list)

    async def sizes(
        self,
        sizes_of: Collection[str] | None,
        side_by_side: int | None,
        device_step: bool,
        size_seconds: float,
    ) -> tuple[dict[str, tuple[int, bool]], dict[str, int]]:
        one, card, hardware = self.one, self.card, self.hardware
        sizes: dict[str, tuple[int, bool]] = {}
        pads: dict[str, int] = {}
        for ask in _grouped(one):
            if sizes_of is not None and ask.weight.id not in sizes_of:
                continue
            shape = _row_shape(ask)
            expected = await asyncio.to_thread(
                expected_answers, self.on_cpu, ask.weight, shape, ask.outputs, by_step(ask, card)
            )
            held = _held_rows(ask.weight, card, hardware)
            choice, wrong_alone = await tune_size(
                self.on_card,
                ask.weight,
                shape,
                expected,
                card=card,
                held=held,
                busy=self.busy,
                seconds=size_seconds,
                clock=self.clock,
                sleep=self.sleep,
                poll=self.poll,
                outputs=ask.outputs,
                waiting=pictures_waiting(ask, side_by_side),
                stepped_by=ask,
            )
            if wrong_alone:
                await self._wrong_alone(ask, device_step)
                continue
            rows, sure = choice.settled(held, kept=tuned.measured(ask.weight, card, hardware))
            sizes[ask.weight.id] = (rows, sure)
            pads[ask.weight.id] = await self._kept_size(ask, choice, rows, sure, held)
        return sizes, pads

    async def _wrong_alone(self, ask: Ask, device_step: bool) -> None:
        one = self.one
        self.wrong.append(ask.weight.id)
        self.said.append(f"{one.name}: the GPU's answers differ from the CPU's.")
        if one.device == AUTO and not device_step:
            weights = tuple(dict.fromkeys(each.weight for each in one.asks))
            await tuned.keep_automatic(self.database, weights, self.card, self.hardware, "cpu")

    async def _kept_size(self, ask: Ask, choice: Choice, rows: int, sure: bool, held: int) -> int:
        card = self.card
        padded = pad_from(choice, rows) if card == "amd" else 0
        log.info(
            "performance.tuned.size",
            model=ask.weight.id,
            card=card,
            rows=rows,
            sure=sure,
            why=choice.why,
            pad_from=padded,
            seconds=round(choice.seconds, 1),
        )
        if sure or rows != held:
            await tuned.keep(
                self.database,
                ask.weight,
                card,
                self.hardware,
                tuned.Tuned(rows=rows, pad_from=padded),
            )
        else:
            self.said.append(
                f"{self.one.name} keeps its size, which Sift couldn't confirm ({choice.why})."
            )
        return padded

    async def answers_checked(self, words: Sequence[Ask]) -> None:
        one, on_card, on_cpu = self.one, self.on_card, self.on_cpu
        for ask in words:
            shape = _row_shape(ask)
            expected = await asyncio.to_thread(
                expected_answers, on_cpu, ask.weight, shape, ask.outputs
            )
            answered = await asyncio.to_thread(
                expected_answers, on_card, ask.weight, shape, ask.outputs
            )
            if agreement(answered, expected) < AGREE.get(ask.weight.role, AGREE_ELSE):
                self.wrong.append(ask.weight.id)
                self.said.append(f"{one.name}: the GPU's answers for words differ from the CPU's.")
        for ask in _single(one):
            if not await in_turn(answers_agree, on_card, on_cpu, ask):
                self.wrong.append(ask.weight.id)
                self.said.append(
                    f"{one.name}: the GPU's answers ({ask.weight.role}) differ from the CPU's."
                )

    async def device(
        self, sizes: Mapping[str, tuple[int, bool]], device_seconds: float
    ) -> str | None:
        one, card, hardware = self.one, self.card, self.hardware
        as_kept = {ask.weight.id: _held_rows(ask.weight, card, hardware) for ask in _grouped(one)}
        return await _device(
            one,
            self.database,
            hardware,
            card=card,
            on_card=self.on_card,
            on_cpu=self.on_cpu,
            rows=as_kept | {key: rows for key, (rows, _) in sizes.items()},
            wrong=bool(self.wrong),
            busy=self.busy,
            seconds=device_seconds,
            clock=self.clock,
            sleep=self.sleep,
            poll=self.poll,
        )


@dataclass(frozen=True)
class Step:
    one: ModelPass
    card: str
    model: str | None = None

    @property
    def said(self) -> str:
        return f"{self.one.name}: {self.model or 'device'}"


def steps(
    passes: Sequence[ModelPass],
    hardware: HardwareReport,
    available: Sequence[str],
    *,
    skip_measured: bool = False,
) -> list[Step]:
    from sift.kernel.ml.runtime import settle

    ready = [
        (one, settle(one.device, hardware, available))
        for one in passes
        if one.runner_on is not None and all(one.installed(ask.weight) for ask in one.asks)
    ]
    on_card = [(one, card) for one, card in ready if card != "cpu"]
    first: list[Step] = []
    for one, card in on_card:
        weights = tuple(dict.fromkeys(ask.weight for ask in one.asks))
        kept = one.device == AUTO and tuned.automatic(weights, card, hardware) is not None
        if not (skip_measured and (kept or one.device != AUTO)):
            first.append(Step(one, card))
    grouped = [
        (Step(one, card, ask.weight.id), pictures_a_file(ask))
        for one, card in on_card
        for ask in _grouped(one)
        if not (skip_measured and tuned.measured(ask.weight, card, hardware))
    ]
    grouped.sort(key=lambda pair: -pair[1])
    sizes = [step for step, _ in grouped]
    sizes.sort(key=lambda step: _measured_before(step, hardware))
    return first + sizes


def _measured_before(step: Step, hardware: HardwareReport) -> bool:
    return any(
        ask.weight.id == step.model and tuned.measured(ask.weight, step.card, hardware)
        for ask in step.one.asks
    )


async def until_quiet(
    busy: Callable[[], bool],
    *,
    most: float = QUIET_WAIT_SECONDS,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> bool:
    began = clock()
    while busy():
        if clock() - began >= most:
            return False
        await sleep(PAUSE)
    return True


async def tune_all(
    passes: Sequence[ModelPass],
    database: Database,
    hardware: HardwareReport,
    available: Sequence[str],
    *,
    busy: Callable[[], bool] = others_busy,
    skip_measured: bool = False,
    side_by_side: int | None = None,
    until: float | None = None,
    **measuring: Any,
) -> list[Tuning]:
    clock = measuring.get("clock", time.monotonic)
    sleep = measuring.get("sleep", asyncio.sleep)
    found: dict[str, Tuning] = {}
    planned = steps(passes, hardware, available, skip_measured=skip_measured)
    for at, step in enumerate(planned):
        one, card, runner_on = step.one, step.card, step.one.runner_on
        assert runner_on is not None  # noqa: S101
        room = QUIET_WAIT_SECONDS if until is None else (until - clock()) / (len(planned) - at)
        if until is not None:
            measuring = {**measuring, "size_seconds": room, "device_seconds": room}
        if room <= 0 or not await until_quiet(busy, most=room, clock=clock, sleep=sleep):
            left = ", ".join(dict.fromkeys(rest.one.name for rest in planned[at:]))
            log.info("performance.tuned.waits", steps=len(planned) - at)
            if until is None:
                said = (
                    f"{left}: not measured yet, because the computer was busy. Sift measures again "
                    "when the computer is quiet."
                )
            else:
                why = DISTURBED if room > 0 else "it ran out of time"
                said = f"{left}: not measured, {why}."
            found.setdefault(one.name, Tuning(name=one.name, card=card))
            found[one.name] = replace(found[one.name], said=(*found[one.name].said, said))
            break
        try:
            done = await tune_pass(
                one,
                database,
                hardware,
                card=card,
                runner_on=runner_on,
                words=one.words,
                busy=busy,
                side_by_side=side_by_side,
                sizes_of=() if step.model is None else (step.model,),
                device_step=step.model is None,
                **measuring,
            )
        except Exception as error:
            log.exception("performance.tuned.pass_failed", feature=one.name)
            said = f"{one.name} couldn't be measured: {str(error).rstrip('.') or 'it failed'}."
            done = Tuning(name=one.name, card=card, said=(said,))
        log.info("performance.tuned.step", step=step.said, seconds=round(done.seconds, 1))
        found[one.name] = _merged(found.get(one.name), done)
    return list(found.values())


def _merged(before: Tuning | None, step: Tuning) -> Tuning:
    if before is None:
        return step
    return replace(
        before,
        sizes=before.sizes | step.sizes,
        pad_from=before.pad_from | step.pad_from,
        device=step.device or before.device,
        wrong=tuple(dict.fromkeys((*before.wrong, *step.wrong))),
        seconds=before.seconds + step.seconds,
        said=tuple(dict.fromkeys((*before.said, *step.said))),
    )


async def _device(
    one: ModelPass,
    database: Database,
    hardware: HardwareReport,
    *,
    card: str,
    on_card: Runs,
    on_cpu: Runs,
    rows: dict[str, int],
    wrong: bool,
    busy: Callable[[], bool],
    seconds: float,
    clock: Callable[[], float],
    sleep: Callable[[float], Awaitable[None]],
    poll: float | None,
) -> str | None:
    weights = tuple(dict.fromkeys(ask.weight for ask in one.asks))
    if wrong:
        await tuned.keep_automatic(database, weights, card, hardware, "cpu")
        return "cpu"
    kept = tuned.automatic(weights, card, hardware)
    held = _CPU if kept == "cpu" else _CARD

    last = [-1]
    opened: set[int] = set()

    async def work(which: int) -> tuple[float, float]:
        runner, sizes = (on_cpu, {}) if which == _CPU else (on_card, rows)
        share = CPU_SHARE if which == _CPU else 1.0
        try:
            if last[0] != which:
                lead = LEAD_IN if which in opened else 1.0
                began = clock()
                for _ in range(LEAD_IN_MOST):
                    await asyncio.to_thread(one_file, runner, one, sizes, lead, clock)
                    if clock() - began >= LEAD_IN_SECONDS:
                        break
                opened.add(which)
                last[0] = which
            seconds = await asyncio.to_thread(one_file, runner, one, sizes, share, clock)
        except (OutOfMemory, DeviceUnavailable, WeightError, RuntimeError) as error:
            raise Unfit(str(error)) from error
        return 1.0, seconds

    choice = await choose(
        (_CARD, _CPU),
        work,
        least_seconds=READING_SECONDS,
        seconds=seconds,
        kept=held,
        busy=busy,
        clock=clock,
        sleep=sleep,
        poll=poll,
    )
    which, sure = choice.settled(held, kept=kept is not None)
    device = "cpu" if which == _CPU else card
    log.info(
        "performance.tuned.device",
        feature=one.name,
        device=device,
        sure=sure,
        why=choice.why,
        figures=[figure.as_dict() for figure in choice.figures],
    )
    if sure or which != held:
        await tuned.keep_automatic(database, weights, card, hardware, device)
        return device
    return kept


def tuner(
    database: Database, hardware: HardwareReport, settings: Any
) -> Callable[..., Awaitable[list[Tuning]]]:

    async def tune(passes: Sequence[ModelPass], **given: Any) -> list[Tuning]:
        from sift.slices.performance.models_offer import available_now

        available = await asyncio.to_thread(available_now, settings)
        return await tune_all(passes, database, hardware, available, **given)

    return tune
