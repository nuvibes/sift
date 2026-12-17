# SPDX-License-Identifier: AGPL-3.0-or-later
"""The GPU's previews, timed with the preview's own command on a 1080p clip, one at a time and then
more. A width whose encodes fail isn't counted: that's how a card's limit on sessions shows."""

from __future__ import annotations

import asyncio
import math
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from typing import Protocol

from sift.kernel import media, sampling
from sift.kernel.config import Settings
from sift.kernel.hardware import HardwareReport
from sift.kernel.log import get_logger
from sift.kernel.media import Encoder
from sift.kernel.subprocess import Priority
from sift.slices.performance import choosing
from sift.slices.performance.budget import PREVIEWS, Deadline, seconds_for
from sift.slices.performance.measure_models import NO_SOURCE, MemoryWatch, Watch
from sift.slices.performance.selftest import (
    BUSY,
    FELL_BEHIND,
    NEAR_BEST,
    REPEATS,
    TOO_BUSY_SECONDS,
    Recommendation,
    how_sure,
    middle_by,
    near_best,
    others_busy,
    sureness,
)

log = get_logger(__name__)

#: 1080p, and twice the longest preview, so the clip is cut into a preview's whole montage.
SOURCE_WIDTH = 1920
SOURCE_HEIGHT = 1080
SOURCE_SECONDS = 30
SOURCE_RATE = 30

NO_CARD = "this device has no GPU encoder that previews would use"

#: The previews-at-once candidates on the card, read in turns. A card's encoder takes a few
#: sessions; the widths past its limit fail and are not counted.
CARD_LEVELS = (1, 2, 3, 4, 6, 8)

#: The least one reading of a width lasts: a few previews each, so a batch's ends are a small part.
CARD_READING_SECONDS = 6.0

#: Where the card can't tell, previews start from this many: careful on any card.
CAREFUL_PREVIEWS = 2

PREVIEWS_FAILED = "a preview failed"


class PreviewCommand(Protocol):
    """The preview builder's own command, handed in by the composition root."""

    def __call__(
        self,
        source: Path,
        destination: Path,
        *,
        pieces: Sequence[sampling.Piece],
        encoder: Encoder,
        device: str | None = None,
        decode: Sequence[str] = (),
        settings: Settings,
    ) -> list[str]: ...


@dataclass(frozen=True)
class CardLevel:
    """One width: how many previews were built at the same time on the card, and what came of them."""

    at_once: int
    seconds: float
    finished: int
    worst_lag_seconds: float = 0.0
    worst_wait_seconds: float = 0.0
    low: float | None = None
    high: float | None = None
    busy: bool = False
    card_memory_bytes: int | None = None
    fell_behind: int = 0

    per_second: float | None = None
    """The middle of the width's readings, where it was read in turns; None on an older reading."""

    @property
    def throughput(self) -> float:
        if self.per_second is not None:
            return self.per_second
        return self.finished / self.seconds if self.seconds > 0 else 0.0

    @property
    def responsive(self) -> bool:
        worst = max(self.worst_lag_seconds, self.worst_wait_seconds)
        return worst < TOO_BUSY_SECONDS and not self.fell_behind

    @property
    def counted(self) -> bool:
        """Every encode finished and the server kept up: a width that may be the answer."""
        return self.finished == self.at_once and self.responsive


@dataclass(frozen=True)
class CardCurve:
    """How the card did as more previews were built on it together."""

    encoder: str
    decodes_on_card: bool
    levels: tuple[CardLevel, ...] = ()
    failed: str | None = None
    chosen: int | None = None
    """The previews the measuring chose, or kept where it couldn't tell; None where neither."""
    why: str | None = None
    """The measuring's answer (`choosing`), None on a curve measured the earlier way."""
    sure: bool = True
    rounds: int = 0

    @property
    def best(self) -> CardLevel | None:
        if self.why is not None:
            return next((one for one in self.levels if one.at_once == self.chosen), None)
        return near_best([one for one in self.levels if one.counted], key=_per_second)

    def said(self) -> list[str]:
        """What the card was not asked, and what it was asked while other programs were busy."""
        if self.failed is not None:
            return [f"Previews on the GPU weren't measured: {self.failed}."]
        said = [
            f"On the GPU, {one.at_once - one.finished} of {one.at_once} previews built at the same "
            f"time failed, so {one.at_once} wasn't counted and nothing wider was tried."
            for one in self.levels
            if one.finished < one.at_once
        ]
        busy = [str(one.at_once) for one in self.levels if one.busy]
        if busy:
            said.append(f"The GPU at {', '.join(busy)} at the same time was {BUSY}.")
        return said


def _per_second(level: CardLevel) -> float:
    return level.throughput


async def build_source(into: Path, settings: Settings) -> Path:
    """Write the 1080p clip the card's previews and the models read."""
    target = into / "self-test-1080p.mp4"
    size = f"{SOURCE_WIDTH}x{SOURCE_HEIGHT}"
    await media.run(
        [
            settings.ffmpeg_path,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size={size}:rate={SOURCE_RATE}:duration={SOURCE_SECONDS}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            str(target),
        ],
        time_limit=180.0,
    )
    return target


async def _encode(
    preview: PreviewCommand,
    source: Path,
    into: Path,
    index: int,
    *,
    encoder: Encoder,
    decode: Sequence[str],
    settings: Settings,
) -> bool:
    """One preview, built the way the preview job builds it. True when it finished."""
    shape = sampling.preview_shape(sampling.DEFAULT_PREVIEW_SHAPE)
    try:
        argv = preview(
            source,
            into / f"card-{index}.mp4",
            pieces=sampling.preview_segments(SOURCE_SECONDS * 1000, shape),
            encoder=encoder,
            device=media.render_node() if encoder is Encoder.VAAPI else None,
            decode=decode,
            settings=settings,
        )
        await media.run(argv, time_limit=300.0, priority=Priority.BACKGROUND)
    except (media.FFmpegError, ValueError) as error:
        log.info("performance.card.encode_failed", error=str(error))
        return False
    return True


async def measure_card(
    *,
    source: Path | None,
    workspace: Path,
    settings: Settings,
    hardware: HardwareReport,
    preview: PreviewCommand,
    worst_lag: Callable[[], float],
    worst_wait: Callable[[], float],
    encoder: Encoder | None = None,
    levels: Sequence[int] = CARD_LEVELS,
    repeats: int = REPEATS,
    busy: Callable[[], bool] = others_busy,
    watch: Callable[[], Watch] = MemoryWatch,
    encode: Callable[..., Awaitable[bool]] | None = None,
    clock: Callable[[], float] = time.monotonic,
    fell_behind: Callable[[], int] = lambda: 0,
    deadline: Deadline | None = None,
    kept: int | None = None,
    least_seconds: float = CARD_READING_SECONDS,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> CardCurve:
    """The card's previews at each width read in turns (`choosing`), with `encoder` or what
    previews use. A width with a failed preview, or where Sift fell behind, is not counted, nor
    any wider. Never raises."""
    chosen = encoder or media.choose_encoder(hardware)
    # The processor's fallback drops the card's decoder too, as `Accelerator.run` does.
    decode = () if chosen is Encoder.CPU else media.decode_flags(hardware)
    curve = CardCurve(encoder=chosen.value, decodes_on_card=bool(decode))
    if chosen is Encoder.CPU and encoder is None:
        return replace(curve, failed=NO_CARD)
    if source is None:
        return replace(curve, failed=NO_SOURCE)
    one = partial(
        encode or _encode,
        preview,
        source,
        workspace,
        encoder=chosen,
        decode=decode,
        settings=settings,
    )
    card_run = _CardRun(one, worst_lag, worst_wait, fell_behind, watch, clock)
    runs = card_run.runs

    deadline = deadline or Deadline(PREVIEWS, clock=clock)
    left = seconds_for(deadline, clock)
    choice = await deadline.within(
        choosing.choose(
            levels,
            card_run.work,
            least_seconds=least_seconds,
            seconds=max(0.0, left),
            kept=kept,
            min_rounds=repeats,
            busy=busy,
            clock=clock,
            sleep=sleep,
        ),
        grace=1.0,
    ) or choosing.Choice(None, choosing.OUT_OF_TIME)
    log.info("performance.card.choice", encoder=chosen.value, **choice.as_dict())
    measured = tuple(
        _card_level(fig, runs[fig.candidate])
        for fig in choice.figures
        if fig.candidate in runs and (fig.readings or fig.unfit)
    )
    picked, sure = choice.settled(
        kept if kept is not None else CAREFUL_PREVIEWS, kept=kept is not None
    )
    return replace(
        curve, levels=measured, chosen=picked, why=choice.why, sure=sure, rounds=choice.rounds
    )


@dataclass
class _CardRun:
    """One width's previews built together on the card, each run kept by its width."""

    one: Callable[[int], Awaitable[bool]]
    worst_lag: Callable[[], float]
    worst_wait: Callable[[], float]
    fell_behind: Callable[[], int]
    watch: Callable[[], Watch]
    clock: Callable[[], float]
    runs: dict[int, list[CardLevel]] = field(default_factory=dict)

    async def run(self, at_once: int) -> CardLevel:
        lag, wait, behind = self.worst_lag(), self.worst_wait(), self.fell_behind()
        memory = self.watch()
        memory.start()
        started = self.clock()
        try:
            done = await asyncio.gather(*(self.one(index) for index in range(at_once)))
        finally:
            _, card = memory.stop()
        took = self.clock() - started
        return CardLevel(
            at_once=at_once,
            seconds=took,
            finished=sum(1 for ok in done if ok),
            worst_lag_seconds=max(0.0, self.worst_lag() - lag),
            worst_wait_seconds=max(0.0, self.worst_wait() - wait),
            card_memory_bytes=card,
            fell_behind=self.fell_behind() - behind,
        )

    async def work(self, at_once: int) -> tuple[float, float]:
        level = await self.run(at_once)
        self.runs.setdefault(at_once, []).append(level)
        if level.finished < at_once:
            raise choosing.Unfit(PREVIEWS_FAILED)
        if not level.responsive:
            raise choosing.Unfit(FELL_BEHIND)
        return float(level.finished), level.seconds


def _card_level(figure: choosing.Figure, runs: Sequence[CardLevel]) -> CardLevel:
    """A width read in turns as one level: the middle run's own readings, with the figure's
    middle and spread; a width not counted keeps the run that ruled it out."""
    if figure.unfit is not None or not figure.readings:
        return runs[-1]
    middle = middle_by(runs, key=_per_second)
    finite = math.isfinite(figure.half)
    return replace(
        middle,
        per_second=figure.middle,
        low=figure.low if finite else None,
        high=figure.high if finite else None,
        busy=figure.discarded > 0,
        card_memory_bytes=max((one.card_memory_bytes or 0 for one in runs), default=0) or None,
    )


def recommend_previews(
    curve: CardCurve | None, *, tasks: int, current: dict[str, int], key: str, label: str
) -> Recommendation | None:
    """Previews at the same time from what the card did with the preview's own command; never above the
    tasks, which a preview is one of. None where the card was not measured."""
    best = None if curve is None else curve.best
    if curve is None or best is None:
        return None
    suggested = max(1, min(best.at_once, tasks))
    widest = max(one.at_once for one in curve.levels)
    if best.at_once == widest and all(one.counted for one in curve.levels):
        why = "nothing wider was tried"
    elif any(not one.counted and one.at_once > best.at_once for one in curve.levels):
        why = "wider failed, or Sift stopped keeping up"
    else:
        why = f"building more at the same time added under {round((1 - NEAR_BEST) * 100)}%"
    capped = f" The task count, {tasks}, is the most it can be." if suggested < best.at_once else ""
    sure = sureness(best.low, best.high, best.throughput, "previews a second")
    if curve.why is not None:
        sure = how_sure(
            curve.why,
            sure=curve.sure,
            rounds=curve.rounds,
            low=best.low,
            high=best.high,
            unit="previews a second",
        )
    return Recommendation(
        key=key,
        label=label,
        current=current.get(key, 0),
        suggested=suggested,
        reason=(
            f"Measured on the GPU with the command previews use ({curve.encoder}"
            f"{', decoding on the GPU' if curve.decodes_on_card else ''}): {best.at_once} at the same time "
            f"built {best.throughput:.2g} previews a second, and {why}.{capped}{sure}"
        ),
    )
