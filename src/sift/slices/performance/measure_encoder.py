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
from sift.kernel.lanes import storage_for
from sift.kernel.log import get_logger
from sift.kernel.long_paths import tool_path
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
    how_sure,
    middle_by,
    near_best,
    others_busy,
    sureness,
)
from sift.slices.performance.selftest_advice import Recommendation
from sift.slices.performance.selftest_reads import VIDEO_SUFFIXES, Seen, mirrored, walk_folders

log = get_logger(__name__)

#: 1080p, and twice the longest preview, so the clip is cut into a preview's whole montage.
SOURCE_WIDTH = 1920
SOURCE_HEIGHT = 1080
SOURCE_SECONDS = 30
SOURCE_RATE = 30

NO_CARD = "the computer running Sift has no GPU encoder that previews would use"

#: The previews-at-once candidates on the card, read in turns. A card's encoder takes a few
#: sessions; the widths past its limit fail and are not counted.
CARD_LEVELS = (1, 2, 3, 4, 6, 8)

#: The least one reading of a width lasts: a few previews each, so a batch's ends are a small part.
CARD_READING_SECONDS = 6.0

#: A pass of previews lasts about this long on any card: each preview is cut from as many of its
#: pieces (`sampling.preview_segments`) as this card builds in it, between `CARD_FEWEST_PIECES` and
#: the whole preview, so a slow card reads in as few seconds as a fast one. A pass builds every
#: video the same number of times (`_CardRun.work`), so every reading at every width holds the same
#: work and only how many previews run together differs. Whole pieces, each its
#: own seeked input as in a real preview, spread across the clip as a preview's are: a frame count cut
#: at the output would still open every piece's input and decoder, so a short batch would weigh
#: those openings above the frames, unlike a preview. The first batch takes `CARD_FIRST_PIECES`.
CARD_UNIT_SECONDS = 2.0
CARD_FEWEST_PIECES = 2
CARD_FIRST_PIECES = 2

#: With more widths than `CARD_NEAR`, the first round climbs and stops where two widths in a row
#: gain under `CARD_CLIMB`; the rounds after it read only the best and its neighbours.
CARD_NEAR = 3
CARD_CLIMB = 0.05


def planned_previews(cores: int, levels: Sequence[int] = CARD_LEVELS) -> tuple[int, ...]:
    """The widths this device reads: each preview's decode and montage take a thread of their own
    beside the card, so never more previews than threads; never none."""
    return tuple(one for one in levels if one <= max(1, cores)) or (levels[0],)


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
    finished_worth: float | None = None
    """The previews finished in whole previews' worth, each cut from part of its pieces
    (`_CardRun.pieces_for`); None where each was a whole preview."""

    per_second: float | None = None
    """The middle of the width's readings, where it was read in turns; None on an older reading."""

    @property
    def throughput(self) -> float:
        if self.per_second is not None:
            return self.per_second
        worth = self.finished if self.finished_worth is None else self.finished_worth
        return worth / self.seconds if self.seconds > 0 else 0.0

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
    from_library: bool = True
    """Whether the previews were built from the library's own videos; False on the made clip."""

    @property
    def best(self) -> CardLevel | None:
        if self.why is not None:
            return next((one for one in self.levels if one.at_once == self.chosen), None)
        return near_best([one for one in self.levels if one.counted], key=_per_second)

    def said(self) -> list[str]:
        """What the card was not asked, and what it was asked while other programs were busy."""
        if self.failed is not None:
            return [f"Previews on the GPU weren't measured: {self.failed}."]
        said = [] if self.from_library else [f"On the GPU, {NO_LIBRARY_VIDEOS}."]
        said += [
            (
                f"On the GPU, {one.at_once - one.finished} of {one.at_once} previews generated at "
                f"the same time failed, so {one.at_once} wasn't counted and no higher number was "
                "tried."
            )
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
            tool_path(target),
        ],
        time_limit=180.0,
    )
    return target


#: The library's videos the card's previews are built from: in the library's own mix of formats
#: and sizes, spread across its folders (`selftest_reads.mirrored`), from its folders on disk, so
#: the first run, before anything is imported, chooses the same way. On a local drive where the
#: library has videos there, so the card is measured rather than a share; a piece read once is
#: in the system's cache for the rest of the run.
CARD_VIDEOS = 8

#: The longest one video's reading of its length and codec may take before it is passed over.
PROBE_SECONDS = 20.0

NO_LIBRARY_VIDEOS = (
    "no videos were found in the library's folders, so a 1080p clip Sift created was used"
)


@dataclass(frozen=True)
class Video:
    """A library video a preview is built from: where, how long, how large and its codec."""

    path: Path
    duration_ms: int
    size: int = 0
    codec: str | None = None


def _clip_video(source: Path) -> Video:
    return Video(source, SOURCE_SECONDS * 1000)


async def library_videos(
    roots: Sequence[Path],
    settings: Settings,
    *,
    wanted: int = CARD_VIDEOS,
    walk: Callable[[Sequence[Path]], tuple[list[Seen], int]] = walk_folders,
    remote: Callable[[Path], bool] | None = None,
) -> tuple[Video, ...]:
    """Up to `wanted` of the library's videos, read for their length and codec; none where it
    has none, or none that could be read."""
    if not roots:
        return ()
    seen, _ = await asyncio.to_thread(walk, roots)
    videos = [one for one in seen if one.suffix in VIDEO_SUFFIXES and one.size > 0]
    on_remote = remote or (lambda path: storage_for(path).remote)
    local = [one for one in videos if not on_remote(one.path)]
    found: list[Video] = []
    # Twice as many chosen as wanted, in the mix's order, for the ones that cannot be read.
    for path in mirrored(local or videos, 2 * wanted):
        if len(found) >= wanted:
            break
        read = await _read_video(path, settings)
        if read is not None:
            found.append(read)
    return tuple(found)


async def _read_video(path: Path, settings: Settings) -> Video | None:
    """A video's length and codec from its header; None where it could not be read."""
    try:
        said = await media.run_json(
            [
                settings.ffprobe_path,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "format=duration,size:stream=codec_name",
                "-of",
                "json",
                tool_path(path),
            ],
            time_limit=PROBE_SECONDS,
            priority=Priority.BACKGROUND,
        )
        duration_ms = int(float(said["format"]["duration"]) * 1000)
    except (media.FFmpegError, KeyError, TypeError, ValueError, OSError) as error:
        log.info("performance.card.video_unread", error=str(error))
        return None
    if duration_ms <= 0:
        return None
    streams = said.get("streams") or [{}]
    size = int(said["format"].get("size") or 0)
    return Video(path, duration_ms, size, streams[0].get("codec_name"))


async def _encode(
    preview: PreviewCommand,
    source: Path,
    into: Path,
    index: int,
    *,
    encoder: Encoder,
    decode: Sequence[str],
    settings: Settings,
    pieces: int = 0,
    duration_ms: int = SOURCE_SECONDS * 1000,
) -> bool:
    """One preview of `source`, built the way the preview job builds it, or `pieces` of its pieces
    spread across the video (`spread_pieces`). True when it finished."""
    try:
        argv = preview(
            source,
            into / f"card-{index}.mp4",
            pieces=spread_pieces(pieces, duration_ms),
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


def preview_pieces(duration_ms: int = SOURCE_SECONDS * 1000) -> tuple[sampling.Piece, ...]:
    """A whole preview's pieces of a video this long, as the preview job cuts them."""
    shape = sampling.preview_shape(sampling.DEFAULT_PREVIEW_SHAPE)
    return sampling.preview_segments(duration_ms, shape)


def spread_pieces(
    count: int, duration_ms: int = SOURCE_SECONDS * 1000
) -> tuple[sampling.Piece, ...]:
    """`count` of a preview's pieces, evenly across the video; the whole preview for 0 or more."""
    whole = preview_pieces(duration_ms)
    if count <= 0 or count >= len(whole):
        return whole
    return tuple(whole[index * len(whole) // count] for index in range(count))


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
    videos: Sequence[Video] = (),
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
    if source is None and not videos:
        return replace(curve, failed=NO_SOURCE)
    one = partial(
        encode or _encode,
        preview,
        into=workspace,
        encoder=chosen,
        decode=decode,
        settings=settings,
    )
    made = () if videos or source is None else (_clip_video(source),)
    card_run = _CardRun(
        one, worst_lag, worst_wait, fell_behind, watch, clock, videos=tuple(videos) or made
    )
    curve = replace(curve, from_library=bool(videos))
    runs = card_run.runs

    deadline = deadline or Deadline(PREVIEWS, clock=clock)
    left = seconds_for(deadline, clock)
    candidates = planned_previews(hardware.cpu_count, levels)
    choice = await deadline.within(
        choosing.choose(
            candidates,
            card_run.work,
            least_seconds=least_seconds,
            seconds=max(0.0, left),
            kept=kept,
            min_rounds=repeats,
            busy=busy,
            clock=clock,
            sleep=sleep,
            climb=CARD_CLIMB if len(candidates) > CARD_NEAR else None,
            near=CARD_NEAR,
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

    one: Callable[..., Awaitable[bool]]
    worst_lag: Callable[[], float]
    worst_wait: Callable[[], float]
    fell_behind: Callable[[], int]
    watch: Callable[[], Watch]
    clock: Callable[[], float]
    videos: tuple[Video, ...] = ()
    """What the previews are built from, taken in turn across batches."""
    runs: dict[int, list[CardLevel]] = field(default_factory=dict)
    piece_seconds: dict[int, float] = field(default_factory=dict)
    turn: int = 0
    last_videos: list[Video] = field(default_factory=list)
    """Seconds a batch took for each piece of a preview at each width: what sizes the next batch."""

    def pieces_for(self, at_once: int) -> int:
        """How many pieces each preview of a batch at `at_once` is cut from, so the batch lasts
        about `CARD_UNIT_SECONDS`: from that width's last batch, else the nearest narrower one's
        as if the card shared itself evenly among the previews, which only makes the batch
        shorter."""
        whole = len(preview_pieces())
        known = self.piece_seconds.get(at_once)
        if known is None:
            narrower = [width for width in self.piece_seconds if width < at_once]
            if not narrower:
                return min(whole, CARD_FIRST_PIECES)
            width = max(narrower)
            known = self.piece_seconds[width] * at_once / width
        per_pass = known * self.batches_for(at_once)
        wanted = round(CARD_UNIT_SECONDS / per_pass) if per_pass > 0 else whole
        return max(min(whole, CARD_FEWEST_PIECES), min(whole, wanted))

    def batches_for(self, at_once: int) -> int:
        """How many batches of `at_once` build every video the same number of times: the least
        common multiple of the two, in batches."""
        count = max(1, len(self.videos))
        return math.lcm(count, at_once) // at_once

    def _videos_for(self, at_once: int) -> list[Video]:
        """The next `at_once` videos in turn, so every one is built from across a run."""
        taken = [self.videos[(self.turn + at) % len(self.videos)] for at in range(at_once)]
        self.turn += at_once
        return taken

    def worth(self, videos: Sequence[Video], pieces: int, finished: int) -> float:
        """The previews finished, in whole previews' worth: each one's share of its own pieces."""
        shares = [
            (min(pieces, whole) if pieces else whole) / whole
            for whole in (len(preview_pieces(video.duration_ms)) for video in videos)
        ]
        return sum(shares) * finished / len(videos)

    async def run(self, at_once: int, pieces: int = 0) -> CardLevel:
        lag, wait, behind = self.worst_lag(), self.worst_wait(), self.fell_behind()
        memory = self.watch()
        memory.start()
        videos = self._videos_for(at_once)
        self.last_videos = videos
        started = self.clock()
        try:
            done = await asyncio.gather(
                *(
                    self.one(
                        index=index,
                        pieces=pieces,
                        source=videos[index].path if videos else None,
                        duration_ms=videos[index].duration_ms if videos else SOURCE_SECONDS * 1000,
                    )
                    for index in range(at_once)
                )
            )
        finally:
            card = memory.stop()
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
        """One pass at `at_once`: batches of that many previews, from the first video on, until
        every video was built the same number of times. Every pass at every width holds the same
        videos, so a reading differs from another only by how many previews ran together, never by
        which videos it happened to draw."""
        pieces = self.pieces_for(at_once)
        batches = self.batches_for(at_once)
        self.turn = 0
        worth = seconds = 0.0
        for _ in range(batches):
            level = await self.run(at_once, pieces)
            # Counted in whole previews' worth of pieces, so a reading reads the same on any batch.
            share = self.worth(self.last_videos, pieces, level.finished)
            level = replace(level, finished_worth=share)
            self.runs.setdefault(at_once, []).append(level)
            if level.finished < at_once:
                raise choosing.Unfit(PREVIEWS_FAILED)
            if not level.responsive:
                raise choosing.Unfit(FELL_BEHIND)
            worth += share
            seconds += level.seconds
        self.piece_seconds[at_once] = seconds / pieces / batches
        return worth, seconds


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
        why = "no higher number was tried"
    elif any(not one.counted and one.at_once > best.at_once for one in curve.levels):
        why = "higher numbers failed, or Sift stopped keeping up"
    else:
        why = f"generating more at the same time added under {round((1 - NEAR_BEST) * 100)}%"
    capped = (
        f" The number can't be higher than the task count, {tasks}."
        if suggested < best.at_once
        else ""
    )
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
            f"generated {best.throughput:.2g} previews a second, and {why}.{capped}{sure}"
        ),
    )
