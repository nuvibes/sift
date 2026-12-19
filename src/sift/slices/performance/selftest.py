# SPDX-License-Identifier: AGPL-3.0-or-later
"""Working out what this device can do: encodes, the decoder and each storage's readers, every
curve judged by `near_best`. Nothing here writes a setting: an admin applies the advice."""

from __future__ import annotations

import asyncio
import math
import time
import zlib
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path

from sift.kernel import media
from sift.kernel.archives import is_archive
from sift.kernel.config import Settings
from sift.kernel.lanes import MAX_READS_AT_ONCE
from sift.kernel.log import get_logger
from sift.kernel.subprocess import Priority
from sift.kernel.wiring import Part
from sift.slices.performance import choosing, uncached
from sift.slices.performance.budget import (
    DECODER,
    ENCODING,
    GRACE_SECONDS,
    STORAGE,
    Budget,
    Deadline,
    seconds_for,
)

# Re-exported: the ladders below and their callers read these here.
from sift.slices.performance.clip import (
    CLIP_HEIGHT as CLIP_HEIGHT,
)
from sift.slices.performance.clip import (
    CLIP_RATE as CLIP_RATE,
)
from sift.slices.performance.clip import (
    CLIP_SECONDS as CLIP_SECONDS,
)
from sift.slices.performance.clip import (
    CLIP_WIDTH as CLIP_WIDTH,
)
from sift.slices.performance.clip import (
    REPEATS as REPEATS,
)
from sift.slices.performance.clip import (
    SEEK_MOMENTS as SEEK_MOMENTS,
)
from sift.slices.performance.clip import (
    Decode as Decode,
)
from sift.slices.performance.clip import (
    measure_decode as measure_decode,
)
from sift.slices.performance.clip import (
    middle as middle,
)
from sift.slices.performance.clip import (
    others_busy as others_busy,
)
from sift.slices.performance.selftest_figures import BUSY as BUSY
from sift.slices.performance.selftest_figures import CANT_TELL
from sift.slices.performance.selftest_figures import NEAR_BEST as NEAR_BEST
from sift.slices.performance.selftest_figures import TOO_BUSY_SECONDS as TOO_BUSY_SECONDS
from sift.slices.performance.selftest_figures import Level as Level
from sift.slices.performance.selftest_figures import Measurement as Measurement
from sift.slices.performance.selftest_figures import StorageCurve as StorageCurve
from sift.slices.performance.selftest_figures import StorageLevel as StorageLevel
from sift.slices.performance.selftest_figures import how_sure as how_sure
from sift.slices.performance.selftest_figures import middle_by as middle_by
from sift.slices.performance.selftest_figures import midpoint as midpoint
from sift.slices.performance.selftest_figures import near_best as near_best
from sift.slices.performance.selftest_figures import steady as steady
from sift.slices.performance.selftest_figures import storage_name as storage_name
from sift.slices.performance.selftest_figures import sureness as sureness
from sift.slices.performance.selftest_photos import photos_measured, small_read
from sift.slices.performance.selftest_reads import _SALTS as _SALTS
from sift.slices.performance.selftest_reads import BYTES_PER_SEEK as BYTES_PER_SEEK
from sift.slices.performance.selftest_reads import GIVE_UP_SECONDS as GIVE_UP_SECONDS
from sift.slices.performance.selftest_reads import NO_UNCACHED as NO_UNCACHED
from sift.slices.performance.selftest_reads import PHOTO_SUFFIXES as PHOTO_SUFFIXES
from sift.slices.performance.selftest_reads import SAMPLE_FLOOR_BYTES as SAMPLE_FLOOR_BYTES
from sift.slices.performance.selftest_reads import SEEKS_PER_FILE as SEEKS_PER_FILE
from sift.slices.performance.selftest_reads import SMALL_FLOOR_BYTES as SMALL_FLOOR_BYTES
from sift.slices.performance.selftest_reads import STORAGE_LEVELS as STORAGE_LEVELS
from sift.slices.performance.selftest_reads import UNCACHED_ON_SHARES as UNCACHED_ON_SHARES
from sift.slices.performance.selftest_reads import InArchive as InArchive
from sift.slices.performance.selftest_reads import ReadByOthers as ReadByOthers
from sift.slices.performance.selftest_reads import StorageQuiet as StorageQuiet
from sift.slices.performance.selftest_reads import StorageToMeasure as StorageToMeasure
from sift.slices.performance.selftest_reads import Walked as Walked
from sift.slices.performance.selftest_reads import _places as _places
from sift.slices.performance.selftest_reads import _read_uncached as _read_uncached
from sift.slices.performance.selftest_reads import _read_whole as _read_whole
from sift.slices.performance.selftest_reads import _seek_and_read as _seek_and_read
from sift.slices.performance.selftest_reads import _whole_uncached as _whole_uncached
from sift.slices.performance.selftest_reads import mirrored as mirrored
from sift.slices.performance.selftest_reads import photo_sample as photo_sample
from sift.slices.performance.selftest_reads import read_photo as read_photo
from sift.slices.performance.selftest_reads import walk_folders as walk_folders

log = get_logger(__name__)

#: The encodes-at-once candidates, in order: the doublings and a step between the wide ones. A
#: small machine leaves out the ones it cannot reach.
LEVELS = (1, 2, 4, 6, 8, 12, 16)

#: Where a run can't tell, it starts from this many encodes: careful on any device.
CAREFUL_ENCODES = 2

#: The least one reading of an encode width lasts: long enough that a batch's start and end are a
#: small part of it. On 24 threads a reading this long spreads about 2%.
ENCODE_READING_SECONDS = 8.0
#: With more widths than this, the first round climbs and stops where a width gains under
#: `ENCODE_CLIMB`; the rounds after it compare only the best of it and its neighbours.
ENCODE_NEAR = 3
ENCODE_CLIMB = 0.05

#: A batch of encodes lasts about this long on any device: each encode takes as many of the clip's
#: frames as this device encodes in it, between `ENCODE_FEWEST_FRAMES` and the whole clip, so a
#: slow device reads in as few seconds as a fast one. The first batch takes `ENCODE_FIRST_FRAMES`.
ENCODE_UNIT_SECONDS = 2.0
ENCODE_FEWEST_FRAMES = 15
ENCODE_FIRST_FRAMES = 60
CLIP_FRAMES = CLIP_SECONDS * CLIP_RATE


#: Why a stage measured less than it would have: its part of the run's time was used.
OUT_OF_TIME = "its time ran out"
OUT_OF_TIME_UNTRIED = f"nothing wider was tried: {OUT_OF_TIME}."


@dataclass(frozen=True)
class Recommendation:
    """One setting, what it is now, and what the measurement says it should be."""

    key: str
    label: str
    current: int
    suggested: int
    reason: str

    @property
    def changes_anything(self) -> bool:
        return self.current != self.suggested


#: What the recommendations may touch, one list to check against the screen.
WORKER_COUNT_KEY = "performance.worker_count"
GENERATION_LIMIT_KEY = "performance.generation_limit"
SHARE_READS_KEY = "performance.share_reads_at_once"

#: The share setting's "as measured for each storage".
AS_MEASURED = 0


def recommend(measurement: Measurement, *, current: dict[str, int]) -> list[Recommendation]:
    """What to change: tasks a margin above the measured level, previews at it, or nothing."""
    best = measurement.best
    if measurement.failed is not None or best is None:
        return []

    measured = best.at_once
    threads = measurement.cores

    # A margin rather than a multiple, so nothing is recommended that the test never ran.
    jobs = min(max(1, threads - 1), measured + max(2, measured // 2))

    # A cap above the task count could never take effect while still reading as a measurement.
    generation = min(measured, jobs)

    if measurement.why is not None:
        found = _found_said(measurement, best)
    elif measurement.at_ceiling:
        found = (
            f"Measured: the computer running Sift was still finishing more work at {measured} encodes at the same time, "
            f"the widest the test goes. Nothing wider was tried, so {measured} is the most this "
            f"run can show, not the point where more stopped helping."
        )
    else:
        found = (
            f"Measured: the computer running Sift encoded {measured} clips at the same time without falling "
            f"behind{_why_not_wider(measurement.levels, best)}."
        )
    found += sureness(best.low, best.high, best.throughput, "encodes a second")
    found += how_sure(
        measurement.why,
        sure=measurement.sure,
        rounds=measurement.rounds,
        low=best.low,
        high=best.high,
        unit="encodes a second",
    )

    margin = _tasks_said(jobs, measured, threads)

    if generation < measured:
        preview_reason = (
            f"{found} The cap is the task count above rather than {measured}, because building a "
            f"preview is one of those tasks. A cap above the task count would never take effect."
        )
    else:
        preview_reason = (
            f"{found} Building a preview is the encoding that was measured, so this is that number "
            f"with nothing derived in between."
        )

    recommendations = [
        Recommendation(
            key=WORKER_COUNT_KEY,
            label="How many tasks run at the same time",
            current=current.get(WORKER_COUNT_KEY, 0),
            suggested=jobs,
            reason=f"{found} {margin}",
        ),
        Recommendation(
            key=GENERATION_LIMIT_KEY,
            label="How many previews are built at the same time",
            current=current.get(GENERATION_LIMIT_KEY, 0),
            suggested=generation,
            reason=preview_reason,
        ),
    ]
    share = recommend_share_reads(measurement.storages, current=current)
    if share is not None:
        recommendations.append(share)
    return recommendations


def _found_said(measurement: Measurement, best: Level) -> str:
    """What the encodes measured in turns found: each width's middle, and what stopped wider."""
    readings = ", ".join(
        f"{one.at_once} at {one.throughput:.3g} a second"
        for one in measurement.levels
        if one.responsive and one.finished
    )
    stalled = next((one for one in measurement.levels if not one.responsive), None)
    behind = f" At {stalled.at_once} Sift fell behind." if stalled is not None else ""
    return (
        f"Measured: the computer running Sift encoded {best.at_once} clips at the same time without falling "
        f"behind ({readings}).{behind}"
    )


def _why_not_wider(levels: Sequence[Level], best: Level) -> str:
    """What stopped the ladder past the answer, said of clips: the task count is another number."""
    margin = round((1 - NEAR_BEST) * 100)
    wider = [one for one in levels if one.at_once > best.at_once]
    said = ""
    if any(one.responsive and one.finished for one in wider):
        said = f", and running more than that finished no more work, within {margin}%"
    stalled = next((one for one in wider if not one.responsive), None)
    if stalled is not None:
        more = round((stalled.throughput / best.throughput - 1) * 100) if best.throughput else 0
        did = f" it finished {more}% more work, but" if more > margin else ""
        said += f". At {stalled.at_once} clips at the same time{did} Sift fell behind"
    return said


def _tasks_said(jobs: int, measured: int, threads: int) -> str:
    """Why the task count is what it is, beside the clips measured."""
    kept = (
        f"one of the {threads} threads this device reports is kept for everything that isn't a task"
    )
    if jobs < measured:
        return f"{jobs} is lower than that on purpose: {kept}."
    if jobs == measured:
        return f"{jobs} adds nothing for the tasks that aren't encoding, because {kept}."
    said = (
        f"Tasks aren't all encoding, so {jobs} is the {measured} clips measured plus "
        f"{jobs - measured} for the tasks that aren't \u2014 a judgment rather than something the "
        f"test measured"
    )
    if jobs == threads - 1:
        return f"{said}, and no more, because {kept}."
    return f"{said}."


def _share_said(curve: StorageCurve, best: StorageLevel) -> str:
    """One share's number, the readings it came from, and why wider was not chosen."""
    readings = ", ".join(
        f"{level.at_once} at the same time {level.megabytes_per_second:.0f} MB/s"
        for level in curve.levels
    )
    slow = curve.too_slow
    if slow is not None:
        why = (
            f"at {slow.at_once} one reader waited {slow.seconds_per_seek:.2f} s for each seek, "
            f"past the quarter second a person notices"
        )
    elif best.at_once == curve.levels[-1].at_once:
        why = "nothing wider was tried"
    elif curve.collapsed:
        why = "reading more at the same time delivered less, not more"
    else:
        why = f"reading more at the same time delivered under {round((1 - NEAR_BEST) * 100)}% more"
    files = "file" if best.at_once == 1 else "files"
    sure = sureness(best.low, best.high, best.megabytes_per_second, "MB/s")
    if curve.why is not None:
        why = "nothing wider read more by past the spread of the readings"
        if slow is not None:
            why = (
                f"at {slow.at_once} one reader waited {slow.seconds_per_seek:.2f} s for each seek, "
                f"past the quarter second a person notices"
            )
        sure = how_sure(
            curve.why,
            sure=curve.sure,
            rounds=curve.rounds,
            low=best.low,
            high=best.high,
            unit="MB/s",
        )
    return f"Measured on {curve.name}: {best.at_once} {files} at the same time ({readings}); {why}.{sure}"


def recommend_share_reads(
    storages: Sequence[StorageCurve], *, current: dict[str, int]
) -> Recommendation | None:
    """Automatic, or the number set where every share measured it; None where none was measured."""
    measured = [(one, one.best) for one in storages if one.remote and one.best is not None]
    if not measured:
        return None
    found = " ".join(_share_said(curve, best) for curve, best in measured if best is not None)
    now = current.get(SHARE_READS_KEY, AS_MEASURED)
    same = all(best is not None and best.at_once == now for _curve, best in measured)
    return Recommendation(
        key=SHARE_READS_KEY,
        label="How many files are read at the same time from a network share",
        current=now,
        suggested=now if same else AS_MEASURED,
        reason=f"{found} {SAME_AS_MEASURED if same else ONE_FOR_EVERY_SHARE}",
    )


ONE_FOR_EVERY_SHARE = (
    "Automatic reads each share at its own measured number; a number here is used for every share "
    "instead."
)
SAME_AS_MEASURED = (
    "That's the number set here, so nothing changes. Automatic would follow each share's own "
    "measured number."
)


# --- taking the measurement ---------------------------------------------------------------------


@dataclass
class _Readings:
    """The two live readings, as deltas around a level, so each level is judged on what it did."""

    worst_lag: Callable[[], float]
    worst_wait: Callable[[], float]
    fell_behind: Callable[[], int]
    lag_before: float = 0.0
    wait_before: float = 0.0
    behind_before: int = 0

    def start(self) -> None:
        self.lag_before = self.worst_lag()
        self.wait_before = self.worst_wait()
        self.behind_before = self.fell_behind()

    def since(self) -> tuple[float, float, int]:
        return (
            max(0.0, self.worst_lag() - self.lag_before),
            max(0.0, self.worst_wait() - self.wait_before),
            self.fell_behind() - self.behind_before,
        )


CLIP_NAME = "self-test-source.mp4"


async def build_clip(into: Path, settings: Settings) -> Path:
    """Write the one clip every level encodes, and hand back where it is."""
    target = into / CLIP_NAME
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
            f"testsrc2=size={CLIP_WIDTH}x{CLIP_HEIGHT}:rate={CLIP_RATE}:duration={CLIP_SECONDS}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            str(target),
        ],
        time_limit=120.0,
    )
    return target


#: Threads one encode is allowed, fixed so the encodes run together are the only thing that varies:
#: uncapped, one encode fills a large machine and the curve is flat from the start.
THREADS_PER_ENCODE = 2


def cores_in_use(at_once: int) -> int:
    """Roughly how much of the machine a level occupies."""
    return at_once * THREADS_PER_ENCODE


def planned_levels(cores: int, levels: Sequence[int] = LEVELS) -> tuple[int, ...]:
    """The doubling rungs this machine can reach, an upper bound for the screen; never none."""
    reachable = tuple(one for one in levels if cores_in_use(one) <= cores * 2)
    return reachable or (levels[0],)


async def _encode_once(
    source: Path, into: Path, index: int, settings: Settings, threads: int = 0, frames: int = 0
) -> bool:
    """Re-encode the clip once, or its first `frames`; True when it finished. `threads` caps the
    decoder and encoder."""
    cap = [] if threads <= 0 else ["-threads", str(threads), "-filter_threads", str(threads)]
    output_cap = [] if threads <= 0 else ["-threads", str(threads)]
    if frames > 0:
        output_cap += ["-frames:v", str(frames)]
    try:
        await media.run(
            [
                settings.ffmpeg_path,
                "-nostdin",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                *cap,
                "-i",
                str(source),
                "-c:v",
                "libx264",
                # Slower than a preview's preset, so the encodes of a level overlap.
                "-preset",
                "medium",
                "-pix_fmt",
                "yuv420p",
                *output_cap,
                str(into / f"encoded-{index}.mp4"),
            ],
            time_limit=300.0,
            priority=Priority.NORMAL,
        )
    except media.FFmpegError:
        return False
    return True


# --- measuring the storage: read as a probe reads, the readers it serves read off the curve ------

#: How many entries a walk of a library folder looks at, and how many files it keeps: two for each
#: reader of the widest level, so no two readers of one run share a file.
SAMPLE_WALK_LIMIT = 4000
SAMPLE_FILES = 2 * MAX_READS_AT_ONCE
SMALL_FILES = MAX_READS_AT_ONCE


def sample_files(roots: Sequence[Path], *, wanted: int = SAMPLE_FILES) -> list[Path]:
    """The largest files under these folders, within a walk bounded on entries. Blocking."""
    return walk_sample(roots, wanted=wanted).large


def walk_sample(
    roots: Sequence[Path], *, wanted: int = SAMPLE_FILES, small_wanted: int = SMALL_FILES
) -> Walked:
    """Files to seek into and photos to open, each in the folders' own mix of formats and sizes
    and spread across the folders (`selftest_reads.mirrored`), from a bounded walk, timed. The
    files on disk, so a library with nothing imported yet is sampled the same. Blocking."""
    started = time.monotonic()
    seen, looked = walk_folders(roots, entries=SAMPLE_WALK_LIMIT)
    seconds = time.monotonic() - started
    large = [one for one in seen if one.size >= SAMPLE_FLOOR_BYTES]
    photos = [one for one in seen if one.suffix in PHOTO_SUFFIXES and one.size >= SMALL_FLOOR_BYTES]
    zipped = [one for one in seen if is_archive(one.path)]
    small, share = photo_sample(photos, zipped, small_wanted)
    return Walked(mirrored(large, wanted), small, looked, seconds, share)


async def _read_level(
    files: Sequence[Path | InArchive],
    *,
    at_once: int,
    salt: int,
    uncached: bool = False,
    whole: bool = False,
) -> StorageLevel:
    """Read `files` with `at_once` readers going at the same time, the way a probe does, or each
    `whole`, the way a scan's copy does (a file then counts as one seek)."""
    pending = list(files)
    total = 0
    seeks = 0
    read_one: Callable[..., int] = read_photo if whole else _seek_and_read

    async def reader() -> None:
        nonlocal total, seeks
        while pending:
            path = pending.pop()
            try:
                # Into a local first: `total += await ...` would lose a reader finishing alongside.
                came_back = await asyncio.to_thread(read_one, path, salt=salt, uncached=uncached)
                total += came_back
                seeks += 1 if whole else SEEKS_PER_FILE
            except OSError as error:
                log.info("performance.selftest.storage_read_failed", detail=str(error))

    started = time.monotonic()
    await asyncio.gather(*(reader() for _ in range(at_once)))
    return StorageLevel(
        at_once=at_once, seconds=time.monotonic() - started, bytes_read=total, seeks=seeks
    )


#: The least one reading of a storage lasts.
STORAGE_READING_SECONDS = 4.0

#: Readers measured in turns first; where the widest of them wins, the wider ones are measured next.
STORAGE_FIRST_WIDTHS = 5

#: Where a storage can't tell, it is read with this many until measured again: careful anywhere.
CAREFUL_READS = 2

SEEKS_TOO_SLOW = "one reader waited past the quarter second a person notices for each seek"


def _mixed(files: Sequence[Path]) -> list[Path]:
    """The sample in a fixed mixed order, so each width reads large and smaller files alike."""
    return sorted(files, key=lambda path: zlib.crc32(path.name.encode()))


async def _walked(one: StorageToMeasure, files: Sequence[Path] | None) -> Walked:
    """The files given, or a bounded walk of the storage's folders."""
    if files is not None:
        return Walked(list(files), [], 0, 0.0)
    return await asyncio.to_thread(walk_sample, list(one.roots))


async def measure_storage(
    one: StorageToMeasure,
    *,
    levels: Sequence[int] = STORAGE_LEVELS,
    read_level: Callable[..., Awaitable[StorageLevel]] | None = None,
    files: Sequence[Path] | None = None,
    repeats: int = REPEATS,
    busy: Callable[[], bool] | None = None,
    quiet: StorageQuiet | None = None,
    deadline: Deadline | None = None,
    kept: int | None = None,
    least_seconds: float = STORAGE_READING_SECONDS,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> StorageCurve:
    """How many files this storage serves at once: widths read in turns (`choosing`), none past
    `SEEK_BOUND_SECONDS`; a reading while anything else read it (`quiet`) is taken again."""
    quiet = quiet or StorageQuiet(one.storage)
    deadline = deadline or Deadline(STORAGE, clock=clock)
    curve = StorageCurve(storage=one.storage, label=one.label, remote=one.remote)
    if not one.remote and not uncached.AVAILABLE:
        return replace(curve, failed=NO_UNCACHED)
    walked = await _walked(one, files)
    sample = _mixed(walked.large)
    # Past the system's cache on a share too where the system can, so no width reads another's.
    run_level = read_level or partial(_read_level, uncached=not one.remote or UNCACHED_ON_SHARES)
    curve = replace(curve, listed_per_second=walked.listed_per_second)
    if len(sample) < 2:
        small = await small_read(walked.small, 1, run_level, one, deadline)
        return replace(
            curve,
            failed="too few large files to seek into",
            small=small,
            archived_share=walked.archived_share,
        )
    widths = [width for width in levels if width <= len(sample)]
    turn = {"offset": 0, "salt": 0}
    totals: dict[int, list[float]] = {}
    slow: dict[int, StorageLevel] = {}

    async def work(at_once: int) -> tuple[float, float]:
        chosen = [sample[(turn["offset"] + i) % len(sample)] for i in range(at_once)]
        turn["offset"] += at_once
        turn["salt"] += 1
        level = await run_level(chosen, at_once=at_once, salt=turn["salt"])
        quiet.took(level.bytes_read)
        if at_once > 1 and level.seeks and not level.quick_enough:
            slow[at_once] = level
            raise choosing.Unfit(SEEKS_TOO_SLOW)
        kept_totals = totals.setdefault(at_once, [0.0, 0.0, 0.0])
        kept_totals[0] += level.seconds
        kept_totals[1] += level.bytes_read
        kept_totals[2] += level.seeks
        return level.bytes_read / 1_000_000, level.seconds

    async def chosen_of(candidates: Sequence[int], held: int | None) -> choosing.Choice:
        left = seconds_for(deadline, clock)
        found = await deadline.within(
            choosing.choose(
                candidates,
                work,
                least_seconds=least_seconds,
                seconds=left,
                kept=held,
                min_rounds=repeats,
                busy=busy or quiet,
                poll=None,
                clock=clock,
                sleep=sleep,
            ),
            grace=GRACE_SECONDS,
        )
        return found or choosing.Choice(None, choosing.OUT_OF_TIME)

    choice, figures, rounds = await _first_then_wider(chosen_of, widths, kept)
    curve, chosen = _settled_curve(curve, choice, figures, rounds, kept, totals, slow)
    log.info("performance.selftest.storage_choice", storage=one.storage, **choice.as_dict())
    width = chosen if any(level.at_once == chosen for level in curve.levels) else 1
    return await photos_measured(curve, walked, width, run_level, one, deadline)


async def _first_then_wider(
    chosen_of: Callable[[Sequence[int], int | None], Awaitable[choosing.Choice]],
    widths: Sequence[int],
    kept: int | None,
) -> tuple[choosing.Choice, dict[int, choosing.Figure], int]:
    """The narrow widths read in turns, and the wider ones next where the widest of them won: the
    choice that stands, every width's figure, and the most rounds either read."""
    first = widths[:STORAGE_FIRST_WIDTHS]
    choice = await chosen_of(first, kept if kept in first else None)
    figures = {fig.candidate: fig for fig in choice.figures}
    rounds = choice.rounds
    wider = widths[STORAGE_FIRST_WIDTHS - 1 :]
    if choice.chosen == first[-1] and len(wider) > 1:
        more = await chosen_of(wider, first[-1])
        figures.update({fig.candidate: fig for fig in more.figures if fig.candidate != first[-1]})
        if more.chosen is not None or more.standing:
            choice = more
        rounds = max(rounds, more.rounds)
    return choice, figures, rounds


def _settled_curve(
    curve: StorageCurve,
    choice: choosing.Choice,
    figures: Mapping[int, choosing.Figure],
    rounds: int,
    kept: int | None,
    totals: Mapping[int, list[float]],
    slow: Mapping[int, StorageLevel],
) -> tuple[StorageCurve, int]:
    """The curve with its measured levels and the number chosen, or kept where it couldn't tell;
    that number beside it."""
    held = kept if kept is not None else CAREFUL_READS
    chosen, sure = choice.settled(held, kept=kept is not None)
    measured = tuple(
        _storage_level(fig, totals.get(fig.candidate), slow.get(fig.candidate))
        for _, fig in sorted(figures.items())
        if fig.readings or fig.candidate in slow
    )
    untried = None
    if choice.chosen is None:
        untried = f"Sift couldn't tell for sure: {CANT_TELL.get(choice.why, choice.why)}."
    settled = replace(
        curve,
        levels=measured,
        chosen=chosen,
        why=choice.why,
        sure=sure,
        rounds=rounds,
        unmeasured=untried,
    )
    return settled, chosen


def _storage_level(
    figure: choosing.Figure, totals: list[float] | None, slow: StorageLevel | None
) -> StorageLevel:
    """A width read in turns as one level: its middle and spread, and its seconds, bytes and seeks
    added up, from which a seek's cost is read."""
    if slow is not None and not figure.readings:
        return replace(slow, rate=slow.megabytes_per_second)
    seconds, nbytes, seeks = totals or [0.0, 0.0, 0.0]
    finite = math.isfinite(figure.half)
    return StorageLevel(
        at_once=figure.candidate,
        seconds=seconds,
        bytes_read=int(nbytes),
        seeks=int(seeks),
        low=figure.low if finite else None,
        high=figure.high if finite else None,
        busy=figure.discarded > 0,
        rate=figure.middle,
    )


def _unheard(_measurement: Measurement) -> None:
    return None


async def _read_storages(
    storages: Sequence[StorageToMeasure],
    measure_one: Callable[..., Awaitable[StorageCurve]],
    repeats: int,
    budget: Budget,
    say: Callable[[tuple[StorageCurve, ...]], None],
    kept: Mapping[str, int] | None = None,
) -> tuple[StorageCurve, ...]:
    """Each storage in an equal part of the stage's time left; one it had no time for says so."""
    curves: list[StorageCurve] = []
    reading = budget.stage(STORAGE)
    for index, one in enumerate(storages):
        part = reading.part(len(storages) - index)
        held = (kept or {}).get(one.storage)
        curve = await part.within(
            measure_one(one, repeats=repeats, deadline=part, kept=held), grace=GRACE_SECONDS
        )
        reading.cut = reading.cut or part.cut
        curves.append(curve or StorageCurve(one.storage, one.label, one.remote, failed=OUT_OF_TIME))
        say(tuple(curves))
    return tuple(curves)


def _encode_level(figure: choosing.Figure, totals: list[float] | None) -> Level:
    """An encode width read in turns as one level: its middle and spread, and what it ran."""
    seconds, finished, lag, wait, behind = totals or [0.0, 0.0, 0.0, 0.0, 0.0]
    finite = math.isfinite(figure.half)
    return Level(
        at_once=figure.candidate,
        seconds=seconds,
        finished=int(finished),
        worst_lag_seconds=lag,
        worst_wait_seconds=wait,
        low=figure.low if finite else None,
        high=figure.high if finite else None,
        busy=figure.discarded > 0,
        fell_behind=int(behind) + (1 if figure.unfit == FELL_BEHIND else 0),
        per_second=figure.middle if figure.readings else None,
    )


FELL_BEHIND = "Sift fell behind"
ENCODES_FAILED = "an encode failed"


async def measure(
    *,
    workspace: Path,
    settings: Settings,
    cores: int,
    worst_lag: Callable[[], float],
    worst_wait: Callable[[], float],
    levels: Sequence[int] = LEVELS,
    encode: Callable[..., Awaitable[bool]] | None = None,
    report: Callable[[Measurement], None] | None = None,
    storages: Sequence[StorageToMeasure] = (),
    measure_one_storage: Callable[..., Awaitable[StorageCurve]] | None = None,
    repeats: int = REPEATS,
    measure_decoder: Callable[..., Awaitable[Decode | None]] | None = None,
    busy: Callable[[], bool] = others_busy,
    fell_behind: Callable[[], int] = lambda: 0,
    budget: Budget | None = None,
    kept: Measurement | None = None,
    done: Measurement | None = None,
    least_seconds: float = ENCODE_READING_SECONDS,
    careful: int = CAREFUL_ENCODES,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> Measurement:
    """Run the test and hand back what happened; never raises. The encode widths read in turns
    (`choosing`), the decoder, each storage: each stage within `budget`. A kept measurement's
    sure choices change only on the same proof; where Sift can't tell, the kept or `careful`
    number stays, not sure. `report` is handed what is known as each reading lands. `done` is
    what a stopped run finished, carried on rather than measured again."""
    budget = budget or Budget(clock=clock)
    say = report or _unheard
    encoding = budget.stage(ENCODING)
    try:
        source = await encoding.within(build_clip(workspace, settings))
    except (media.FFmpegError, OSError) as error:
        # No working encoder is not a slow machine: the difference between leaving and lowering.
        log.warning("performance.selftest.no_encoder", error=str(error))
        return Measurement(cores=cores, failed="the video encoder couldn't be run")
    if source is None:
        return Measurement(cores=cores, failed=OUT_OF_TIME)

    run = _EncodeRun(
        encode or _encode_once,
        source,
        workspace,
        settings,
        _Readings(worst_lag, worst_wait, fell_behind),
        clock,
        cores,
        say,
    )

    if done is not None and done.why is not None and done.failed is None:
        found = replace(done, storages=())
        log.info("performance.selftest.carried_on", encodes=done.chosen)
    else:
        found = await _encodes(
            run, levels, kept, careful, least_seconds, repeats, busy, sleep, encoding
        )
        if found.failed is not None:
            return found
    decode = found.decode
    if decode is None:
        decode = await budget.stage(DECODER).within(
            (measure_decoder or measure_decode)(source, settings, repeats=repeats)
        )
    found = replace(found, decode=decode)
    say(found)
    return await _storage_stage(
        found, storages, measure_one_storage, repeats, budget, say, kept, done
    )


async def _storage_stage(
    found: Measurement,
    storages: Sequence[StorageToMeasure],
    measure_one_storage: Callable[..., Awaitable[StorageCurve]] | None,
    repeats: int,
    budget: Budget,
    say: Callable[[Measurement], None],
    kept: Measurement | None,
    done: Measurement | None,
) -> Measurement:
    """The measurement with each storage read: a stopped run's finished curves carried on, a kept
    one's chosen readers held."""
    kept_reads = {
        curve.storage: curve.chosen
        for curve in (kept.storages if kept is not None else ())
        if curve.why is not None and curve.chosen is not None
    }
    finished = {
        curve.storage: curve
        for curve in (done.storages if done is not None else ())
        if curve.why is not None
    }
    curves = await _read_storages(
        [one for one in storages if one.storage not in finished],
        measure_one_storage or measure_storage,
        repeats,
        budget,
        lambda read: say(replace(found, storages=(*finished.values(), *read))),
        kept_reads,
    )
    return replace(found, storages=(*finished.values(), *curves))


@dataclass
class _EncodeRun:
    """One encode width run as `choosing` asks for it, its totals kept and each reading said."""

    run_one: Callable[..., Awaitable[bool]]
    source: Path
    workspace: Path
    settings: Settings
    readings: _Readings
    clock: Callable[[], float]
    cores: int
    say: Callable[[Measurement], None]
    totals: dict[int, list[float]] = field(default_factory=dict)
    heard: dict[int, list[float]] = field(default_factory=dict)
    frame_seconds: dict[int, float] = field(default_factory=dict)
    """Seconds one encode took for a frame at each width: what sizes the next batch."""

    def frames_for(self, at_once: int) -> int:
        """How many frames each encode of a batch at `at_once` takes, so the batch lasts about
        `ENCODE_UNIT_SECONDS` on this device: from that width's last batch, else the nearest
        narrower one's with the extra encodes sharing the threads."""
        known = self.frame_seconds.get(at_once)
        if known is None:
            narrower = [width for width in self.frame_seconds if width < at_once]
            if not narrower:
                return ENCODE_FIRST_FRAMES
            width = max(narrower)
            known = self.frame_seconds[width] * max(1.0, at_once * THREADS_PER_ENCODE / self.cores)
        wanted = round(ENCODE_UNIT_SECONDS / known) if known > 0 else CLIP_FRAMES
        return max(ENCODE_FEWEST_FRAMES, min(CLIP_FRAMES, wanted))

    async def work(self, at_once: int) -> tuple[float, float]:
        self.readings.start()
        frames = self.frames_for(at_once)
        started = self.clock()
        finished = await asyncio.gather(
            *(
                self.run_one(
                    self.source, self.workspace, index, self.settings, THREADS_PER_ENCODE, frames
                )
                for index in range(at_once)
            )
        )
        lag, wait, behind = self.readings.since()
        took = self.clock() - started
        self.frame_seconds[at_once] = took / frames
        kept_totals = self.totals.setdefault(at_once, [0.0, 0.0, 0.0, 0.0, 0.0])
        kept_totals[0] += took
        kept_totals[1] += sum(1 for ok in finished if ok)
        kept_totals[2] = max(kept_totals[2], lag)
        kept_totals[3] = max(kept_totals[3], wait)
        kept_totals[4] += behind
        if not all(finished):
            raise choosing.Unfit(ENCODES_FAILED)
        if max(lag, wait) >= TOO_BUSY_SECONDS or behind:
            raise choosing.Unfit(FELL_BEHIND)
        # Counted in clips' worth of frames, so a reading reads the same on any batch size.
        return at_once * frames / CLIP_FRAMES, took

    def landed(self, at_once: int, value: float) -> None:
        self.heard.setdefault(at_once, []).append(value)
        self.say(
            Measurement(
                cores=self.cores,
                levels=tuple(
                    _encode_level(choosing.Figure(width, tuple(values)), self.totals.get(width))
                    for width, values in sorted(self.heard.items())
                ),
            )
        )


async def _encodes(
    run: _EncodeRun,
    levels: Sequence[int],
    kept: Measurement | None,
    careful: int,
    least_seconds: float,
    repeats: int,
    busy: Callable[[], bool],
    sleep: Callable[[float], Awaitable[None]],
    encoding: Deadline,
) -> Measurement:
    """The encode widths read in turns, and the number chosen or kept."""
    cores, clock, totals = run.cores, run.clock, run.totals
    candidates = planned_levels(cores, levels)
    held = kept.chosen if kept is not None and kept.why is not None else None
    left = seconds_for(encoding, clock)
    choice = await encoding.within(
        choosing.choose(
            candidates,
            run.work,
            least_seconds=least_seconds,
            seconds=max(0.0, left),
            kept=held,
            min_rounds=repeats,
            busy=busy,
            clock=clock,
            sleep=sleep,
            heard=run.landed,
            climb=ENCODE_CLIMB if len(candidates) > ENCODE_NEAR else None,
            near=ENCODE_NEAR,
        ),
        grace=GRACE_SECONDS,
    ) or choosing.Choice(None, choosing.OUT_OF_TIME)
    log.info("performance.selftest.encode_choice", **choice.as_dict())
    done = tuple(
        _encode_level(fig, totals.get(fig.candidate))
        for fig in choice.figures
        if fig.readings or fig.unfit
    )
    if choice.why == choosing.NONE_FIT and not any(one.finished for one in done):
        return Measurement(cores=cores, levels=done, failed="the video encoder couldn't be run")
    chosen, sure = choice.settled(held if held is not None else careful, kept=held is not None)
    return Measurement(
        cores=cores, levels=done, chosen=chosen, why=choice.why, sure=sure, rounds=choice.rounds
    )


@dataclass
class SelfTest:
    """This process's run in flight, or its last one; `SelfTestRunner.recall` puts a kept one back."""

    running: bool = False
    measurement: Measurement | None = None
    recommendations: list[Recommendation] = field(default_factory=list)
    finished_at: float | None = None


#: The one self-test run there may be at a time, on the application so it goes with it.
SELF_TEST: Part[SelfTest] = Part("self_test")
