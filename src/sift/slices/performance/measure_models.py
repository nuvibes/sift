# SPDX-License-Identifier: AGPL-3.0-or-later
"""Each installed model, timed through the feature's own model process on its set device, one file's
runs at a time and then several. Nothing is downloaded."""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import math
import sys
import threading
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from sift.kernel import media, sampling
from sift.kernel.config import Settings
from sift.kernel.log import get_logger
from sift.kernel.ml.runtime import DeviceUnavailable, Loaded
from sift.kernel.ml.steps import Step, picture_frame
from sift.kernel.ml.weights import Weight, WeightError
from sift.kernel.threads import waits_on_storage
from sift.slices.performance import choosing
from sift.slices.performance.budget import GRACE_SECONDS, MODELS, Deadline
from sift.slices.performance.choosing import Unfit
from sift.slices.performance.selftest import (
    BUSY,
    NEAR_BEST,
    REPEATS,
    how_sure,
    near_best,
    others_busy,
    sureness,
)
from sift.slices.performance.selftest_advice import Recommendation

log = get_logger(__name__)

#: How many files at the same time each pass is timed at.
MODEL_LEVELS = (1, 2, 4)
#: The least one reading of a width lasts: a file of a slow model is seconds long already.
MODEL_READING_SECONDS = 4.0

#: Recognition's "Share of this device to use", the one model setting the benchmark advises.
RECOGNITION_SHARE_KEY = "faces.core_share"
SHARE_FLOOR = 10
SHARE_DEFAULT = 50
SHARE_CEILING = 100

_WINDOWS = sys.platform == "win32"

NOT_INSTALLED = "not installed"
NO_SOURCE = "the 1080p test clip couldn't be created"
#: Without `DISTURBED`'s words, which mark a reading that may be off: here there is none.
TOO_BUSY = "the computer running Sift was too busy"


class _Runs(Protocol):
    def load(self, weight: Weight) -> Loaded: ...
    def run(
        self, loaded: Loaded, blob: np.ndarray, *, outputs: Sequence[str] | None = None
    ) -> list[np.ndarray]: ...
    def peak_memory(self) -> int | None: ...
    def unload(self) -> None: ...


#: The models a feature reads several of together (`ml.gather`).
GROUPED = ("picture reader", "recognizer")


@dataclass(frozen=True)
class Ask:
    """One model run a file makes: the model, the shape of what it is handed, and how often."""

    weight: Weight
    shape: tuple[int, ...]
    times: int = 1
    outputs: tuple[str, ...] | None = None
    """The outputs the feature reads, in its order; None where it reads them all. A run that
    fetched the rest would be priced on copying what nobody reads."""
    step: Step | None = None
    """Where the feature hands its decoded pictures to a step beside the model (`ml.steps`)
    rather than running the model itself: the step for several pictures, which is what is timed."""
    single: Step | None = None
    """The step for one picture alone, where it has its own."""
    params: tuple[tuple[str, Any], ...] = ()
    frame: tuple[int, int, int] | None = None
    """The decoded picture the step is handed: height, width and colour bytes."""

    @property
    def by_step(self) -> bool:
        return self.step is not None and self.frame is not None


@dataclass(frozen=True)
class ModelPass:
    """One pass that runs a model, as the composition root describes it."""

    name: str
    family: str
    """The family of jobs whose estimate this prices."""
    device: str
    installed: Callable[[Weight], bool]
    runner: Callable[[], _Runs]
    """The feature's own model process on `device`; ended when the pass is measured."""
    asks: tuple[Ask, ...]
    picture: tuple[int, int]
    """The width and height each frame is decoded at."""
    moments: int = sampling.MAX_FRAMES
    share_key: str | None = None
    runner_on: Callable[[str], _Runs] | None = None
    """The feature's own model process on a device named, for tuning (`tuning`)."""
    words: tuple[Ask, ...] = ()
    """Models a file never asks for but that must answer right on the device chosen."""


@dataclass(frozen=True)
class ModelLevel:
    """One width: how many files at the same time, and what came of them."""

    at_once: int
    seconds: float
    finished: int
    """The files behind the rate: the width's number where a reading counted, else none."""
    failed: int = 0
    """How many of the width's files failed in the run that ruled it out; 0 where none did."""
    low: float | None = None
    high: float | None = None
    busy: bool = False
    """Whether a reading was thrown away because other programs were busy."""
    memory_bytes: int | None = None
    """The most the model process committed, where a run at this width raised it that far; None
    where none did, or it cannot be read."""
    card_memory_bytes: int | None = None
    readings: int | None = None
    """How many readings counted; None on a level kept from before this was."""

    @property
    def files_per_second(self) -> float:
        return self.finished / self.seconds if self.seconds > 0 else 0.0

    def as_kept(self) -> ModelLevel:
        """This level read back: an older one that kept every file as failed did so for a width
        never timed too, so it claims no failure."""
        if self.readings is None and not self.finished and self.failed >= self.at_once:
            return replace(self, failed=0)
        return self


@dataclass(frozen=True)
class ModelCurve:
    """How one pass's models did as more files went through them together."""

    name: str
    family: str
    device: str
    levels: tuple[ModelLevel, ...] = ()
    failed: str | None = None
    share_key: str | None = None
    memory_bytes: int | None = None
    """The most the model process committed by the end of a first file; None where it cannot be
    read. The card's is the rise in its use over the same time."""
    card_memory_bytes: int | None = None
    frames: int = 0
    """The frames one file's runs stand for, each decoded at a seek's price (`prices`)."""
    chosen: int | None = None
    """The width the measuring core settled on (`choosing`); None for a curve from before it."""
    why: str | None = None
    sure: bool = True
    rounds: int = 0

    @property
    def best(self) -> ModelLevel | None:
        whole = [one for one in self.levels if one.finished and not one.failed]
        if self.why is not None:
            return next((one for one in whole if one.at_once == self.chosen), None)
        return near_best(whole, key=_per_second)

    @property
    def still_gaining(self) -> bool:
        """Whether the widest width tried was the answer, so wider might do better still."""
        best = self.best
        return best is not None and len(self.levels) > 1 and best is self.levels[-1]

    @property
    def seconds_per_file(self) -> float | None:
        """Worker seconds one file costs at the chosen width: what an estimate starts from."""
        best = self.best
        return None if best is None else best.seconds * best.at_once / best.finished

    def said(self) -> list[str]:
        """What was not measured here, or measured while other programs were busy."""
        if self.failed is not None:
            return [f"{self.name} wasn't measured: {self.failed}."]
        said = [
            (
                f"{self.name} at {one.at_once} at the same time: {one.failed} of the files failed, "
                "so Sift didn't use this result."
            )
            for one in self.levels
            if one.failed
        ]
        said += [
            f"{self.name} at {one.at_once} at the same time wasn't measured"
            + (f": {TOO_BUSY}." if one.busy else " for long enough to count.")
            for one in self.levels
            if not one.failed and not one.finished
        ]
        busy = [
            str(one.at_once) for one in self.levels if one.busy and one.finished and not one.failed
        ]
        if busy:
            said.append(f"{self.name} at {', '.join(busy)} at the same time was {BUSY}.")
        if self.share_key and self.still_gaining:
            said.append(
                f"{self.name} was still getting faster at {self.levels[-1].at_once} at the "
                "same time, the highest number Sift tests, so Sift doesn't suggest a share."
            )
        return said


def _per_second(level: ModelLevel) -> float:
    return level.files_per_second


# --- memory ---------------------------------------------------------------------------------------


def card_used() -> int | None:
    """The GPU's memory in use, from NVML as the hardware probe loads it; Windows only."""
    if not _WINDOWS:  # pragma: no cover (the other system's branch)
        return None
    try:
        nvml: Any = ctypes.CDLL("nvml.dll")
    except OSError:
        return None
    return _nvml_used(nvml)


def _nvml_used(nvml: Any) -> int | None:
    """The first card's memory in use, through an NVML handle; None on any refusal."""

    class Memory(ctypes.Structure):
        _fields_ = (
            ("total", ctypes.c_ulonglong),
            ("free", ctypes.c_ulonglong),
            ("used", ctypes.c_ulonglong),
        )

    if nvml.nvmlInit_v2() != 0:
        return None
    try:
        handle = ctypes.c_void_p()
        memory = Memory()
        if nvml.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(handle)) != 0:
            return None
        if nvml.nvmlDeviceGetMemoryInfo(handle, ctypes.byref(memory)) != 0:
            return None
        return int(memory.used)
    finally:
        nvml.nvmlShutdown()


class Watch(Protocol):
    def start(self) -> None: ...
    def stop(self) -> int | None: ...


class MemoryWatch:
    """How far the card's memory in use rose between `start` and `stop`."""

    EVERY_SECONDS = 0.1

    def __init__(self, card: Callable[[], int | None] = card_used) -> None:
        self._card = card
        self._done = threading.Event()
        self._thread: threading.Thread | None = None
        self._card_before: int | None = None
        self._highest: int | None = None

    def start(self) -> None:
        self._card_before = self._highest = self._card()
        self._thread = threading.Thread(target=self._sample, name="benchmark-memory", daemon=True)
        self._thread.start()

    def _sample(self) -> None:
        while not self._done.wait(self.EVERY_SECONDS):
            self._read()

    def _read(self) -> None:
        card = self._card()
        if card is not None and self._highest is not None:
            self._highest = max(self._highest, card)

    def stop(self) -> int | None:
        """The rise, None where unread."""
        self._done.set()
        if self._thread is not None:
            self._thread.join()
        self._read()
        if self._card_before is None or self._highest is None:
            return None
        return max(0, self._highest - self._card_before)


# --- one file -------------------------------------------------------------------------------------


def moments_of(seconds: int, count: int) -> list[media.Moment]:
    """`count` moments spread over a clip of `seconds`, the first at its start."""
    every = seconds * 1000 / max(1, count)
    ats = [round(index * every) for index in range(count)]
    return [media.Moment(seek=() if at <= 0 else ("-ss", media.seconds(at))) for at in ats]


@dataclass(frozen=True)
class _Ready:
    """A pass's models loaded and its inputs made, so a level times only the work."""

    runner: _Runs
    loaded: tuple[Loaded, ...]
    blobs: tuple[np.ndarray, ...]
    rows: tuple[int, ...] = ()
    """How many of an ask's runs go in one, as the feature's queue groups them on its device
    (`ml.tuned`, read at the load): a file's price is what its runs cost as they are made."""


def _group_of(runner: _Runs, ask: Ask) -> int:
    """How many of a file's pictures its feature hands the model together. A size is kept for
    every model, but only the `GROUPED` ones take more than one picture: the rest run alone."""
    if ask.weight.role not in GROUPED or ask.times < 2 or ask.shape[0] != 1:
        return 1
    size = getattr(runner, "group_size", None)
    return max(1, min(ask.times, size(ask.weight))) if callable(size) else 1


def _load(one: ModelPass) -> _Ready:
    """Start the feature's model process and load each model in it. Blocking."""
    runner = one.runner()
    loaded = tuple(runner.load(ask.weight) for ask in one.asks)
    numbers = np.random.default_rng(0)
    rows = tuple(_group_of(runner, ask) for ask in one.asks)
    blobs = tuple(
        numbers.integers(0, 256, (group, *ask.frame), dtype=np.uint8)
        if ask.by_step and ask.frame is not None
        else numbers.random((group, *ask.shape[1:]) if group > 1 else ask.shape, dtype=np.float32)
        for ask, group in zip(one.asks, rows, strict=True)
    )
    return _Ready(runner=runner, loaded=loaded, blobs=blobs, rows=rows)


def stepped(runner: Any, ask: Ask, frames: np.ndarray) -> np.ndarray:
    """Decoded `frames` handed to `ask`'s step as the feature hands them, one alone to its own
    step where it has one; the answer's first array, a row a picture. Blocking."""
    if ask.step is None:
        raise ValueError(f"{ask.weight.id} is not run by a step")
    alone = len(frames) == 1 and ask.single is not None
    answer = runner.step(
        ask.single if alone else ask.step,
        picture_frame(frames[0] if alone else frames),
        dict(ask.params),
    )
    return np.asarray(next(iter(answer.values()))).reshape(len(frames), -1)


async def loaded(one: ModelPass, load: Callable[[ModelPass], _Ready] = _load) -> _Ready:
    """`load` on a thread; a cancel ends the model process once it's up."""
    loads = asyncio.ensure_future(asyncio.to_thread(load, one))
    try:
        return await asyncio.shield(loads)
    except asyncio.CancelledError:
        with contextlib.suppress(Exception):
            ready = await loads
            await asyncio.to_thread(ready.runner.unload)
        raise


@waits_on_storage
def _ask(ready: _Ready, one: ModelPass) -> None:
    rows = ready.rows or (1,) * len(one.asks)
    for ask, loaded, blob, group in zip(one.asks, ready.loaded, ready.blobs, rows, strict=True):
        left = ask.times
        while left > 0:
            some = min(group, left)
            if ask.by_step:
                stepped(ready.runner, ask, blob[:some])
            else:
                ready.runner.run(loaded, blob if group == 1 else blob[:some], outputs=ask.outputs)
            left -= some


async def one_file(
    ready: _Ready, one: ModelPass, *, source: Path, seconds: int, settings: Settings
) -> bool:
    """Decode a file's frames and make its model runs. True when both finished."""
    width, height = one.picture
    try:
        frames = await media.raw_moments(
            source,
            moments_of(seconds, one.moments),
            filters=f"scale={width}:{height}",
            pixel_format="rgb24",
            frame_bytes=width * height * 3,
            settings=settings,
            time_limit=120.0,
        )
        if any(frame is None for frame in frames):
            return False
        await asyncio.to_thread(_ask, ready, one)
    except (media.FFmpegError, DeviceUnavailable, WeightError, RuntimeError, OSError) as error:
        log.info("performance.models.file_failed", model=one.name, error=str(error))
        return False
    return True


async def model_file(
    ready: _Ready, one: ModelPass, *, source: Path, seconds: int, settings: Settings
) -> bool:
    """One file's model runs alone. True when they finished. Timed with its decode, the test clip's
    seeks were nine tenths of a file, so the decode is priced from the decoder's seek instead."""
    del source, seconds, settings
    try:
        await asyncio.to_thread(_ask, ready, one)
    except (DeviceUnavailable, WeightError, RuntimeError, OSError) as error:
        log.info("performance.models.file_failed", model=one.name, error=str(error))
        return False
    return True


# --- the ladder -----------------------------------------------------------------------------------


def _from_figure(figure: choosing.Figure, last: ModelLevel) -> ModelLevel:
    """A width's level from its readings: the middle as files a second, and their spread. What
    failed is the last run's, since a run with a failed file is the width's last."""
    count = len(figure.readings)
    busy = figure.discarded > 0
    if not count:
        return replace(last, finished=0, busy=busy, readings=0)
    finite = math.isfinite(figure.half)
    return replace(
        last,
        seconds=last.at_once / figure.middle if figure.middle > 0 else last.seconds,
        finished=last.at_once,
        low=min(figure.readings) if finite else None,
        high=max(figure.readings) if finite else None,
        busy=busy,
        readings=count,
    )


def _level(
    at_once: int, took: float, done: Sequence[bool], held: int | None, card: int | None
) -> ModelLevel:
    finished = sum(1 for ok in done if ok)
    return ModelLevel(
        at_once=at_once,
        seconds=took,
        finished=finished,
        failed=at_once - finished,
        memory_bytes=held,
        card_memory_bytes=card,
    )


async def _committed(ready: _Ready) -> int | None:
    """The most the model process has committed so far. On a thread: it may wait for a run."""
    return await asyncio.to_thread(ready.runner.peak_memory)


@dataclass
class _PassRun:
    """One width's files run on a pass's models together, each width's level kept."""

    file: Callable[..., Awaitable[bool]]
    ready: _Ready
    one: ModelPass
    source: Path
    seconds: int
    settings: Settings
    watch: Callable[[], Watch]
    totals: dict[int, ModelLevel] = field(default_factory=dict)

    async def run(self, at_once: int) -> ModelLevel:
        before = await _committed(self.ready)
        memory = self.watch()
        memory.start()
        started = time.monotonic()
        try:
            done = await asyncio.gather(
                *(
                    self.file(
                        self.ready,
                        self.one,
                        source=self.source,
                        seconds=self.seconds,
                        settings=self.settings,
                    )
                    for _ in range(at_once)
                )
            )
        finally:
            card = memory.stop()
        took = time.monotonic() - started
        peak = await _committed(self.ready)
        rose = before is not None and peak is not None and peak > before
        return _level(at_once, took, done, peak if rose else None, card)

    async def work(self, at_once: int) -> tuple[float, float]:
        level = await self.run(at_once)
        earlier = self.totals.get(at_once)
        if level.memory_bytes is None and earlier is not None:
            level = replace(level, memory_bytes=earlier.memory_bytes)
        self.totals[at_once] = level
        if level.failed:
            raise Unfit(f"{level.failed} of {at_once} files failed")
        return float(level.finished), level.seconds


async def measure_pass(
    one: ModelPass,
    *,
    source: Path | None,
    seconds: int,
    settings: Settings,
    levels: Sequence[int] = MODEL_LEVELS,
    repeats: int = REPEATS,
    busy: Callable[[], bool] = others_busy,
    watch: Callable[[], Watch] = MemoryWatch,
    load: Callable[[ModelPass], _Ready] = _load,
    file: Callable[..., Awaitable[bool]] = model_file,
    deadline: Deadline | None = None,
) -> ModelCurve:
    """Time one pass at each width. Never raises: what could not be measured is the answer."""
    curve = ModelCurve(
        name=one.name,
        family=one.family,
        device=one.device,
        share_key=one.share_key,
        frames=one.moments,
    )
    if not all(one.installed(ask.weight) for ask in one.asks):
        return replace(curve, failed=NOT_INSTALLED)
    if source is None:
        return replace(curve, failed=NO_SOURCE)
    loading = watch()
    loading.start()
    try:
        ready = await loaded(one, load)
    except (DeviceUnavailable, WeightError, RuntimeError, OSError) as error:
        loading.stop()
        return replace(curve, failed=str(error).rstrip("."))
    except BaseException:
        loading.stop()
        raise
    try:
        # Untimed: the first run opens the device.
        await file(ready, one, source=source, seconds=seconds, settings=settings)
        card = loading.stop()
        curve = replace(curve, memory_bytes=await _committed(ready), card_memory_bytes=card)

        pass_run = _PassRun(file, ready, one, source, seconds, settings, watch)
        totals = pass_run.totals

        part = deadline or Deadline(MODELS)
        left = part.at - time.monotonic() if math.isfinite(part.at) else 600.0
        choice = await part.within(
            choosing.choose(
                tuple(levels),
                pass_run.work,
                least_seconds=MODEL_READING_SECONDS,
                seconds=max(0.0, left),
                min_rounds=repeats,
                busy=busy,
            ),
            grace=GRACE_SECONDS,
        ) or choosing.Choice(None, choosing.OUT_OF_TIME)
        log.info("performance.models.choice", model=one.name, **choice.as_dict())
        done = tuple(
            _from_figure(figure, totals[figure.candidate])
            for figure in choice.figures
            if figure.candidate in totals
        )
        chosen, sure = choice.settled(levels[0])
        return replace(
            curve,
            levels=done,
            chosen=chosen if done else None,
            why=choice.why,
            sure=sure,
            rounds=choice.rounds,
        )
    finally:
        await asyncio.to_thread(ready.runner.unload)


# --- what it advises ------------------------------------------------------------------------------


def recommend_share(
    curves: Sequence[ModelCurve], *, tasks: int, current: dict[str, int]
) -> Recommendation | None:
    """The share of `tasks` giving the files at the same time recognition did best at; None where unadvised."""
    found = next(
        (one for one in curves if one.share_key and one.best and not one.still_gaining), None
    )
    if found is None or found.share_key is None or found.best is None or tasks < 1:
        return None
    best = found.best
    share = min(SHARE_CEILING, max(SHARE_FLOOR, math.ceil(best.at_once * 100 / tasks)))
    scans = max(1, tasks * share // 100)
    why = f"checking more was less than {round((1 - NEAR_BEST) * 100)}% faster"
    sure = (
        how_sure(
            found.why,
            sure=found.sure,
            rounds=found.rounds,
            low=best.low,
            high=best.high,
            unit="files a second",
        )
        if found.why is not None
        else sureness(best.low, best.high, best.files_per_second, "files a second")
    )
    return Recommendation(
        key=found.share_key,
        label="Recognition's share of the computer running Sift (%)",
        current=current.get(found.share_key, share),
        suggested=share,
        reason=(
            f"{found.name} checked {best.files_per_second:.2g} files a second with "
            f"{best.at_once} at the same time, and {why}. With {tasks} tasks at the "
            f"same time, {share}% is {scans}.{sure}"
        ),
    )


#: A pass whose readings at its width lie further apart than this is never priced from them.
PRICE_SPREAD = 0.25


def prices(curves: Sequence[ModelCurve], *, seek_seconds: float = 0.0) -> dict[str, float]:
    """Seconds of one worker for one file, summed by family: a pass's price before any history,
    its model's runs and a seek for each of its frames."""
    summed: dict[str, float] = {}
    for one in curves:
        each = one.seconds_per_file
        best = one.best
        if (
            best is not None
            and best.low is not None
            and best.high is not None
            and best.high > (1 + PRICE_SPREAD) * best.low
        ):
            # Readings this scattered price nothing: the history prices it instead.
            continue
        if each is not None:
            summed[one.family] = summed.get(one.family, 0.0) + each + one.frames * seek_seconds
    return summed
