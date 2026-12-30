# SPDX-License-Identifier: AGPL-3.0-or-later
"""The clip every encoding level works on, and the decoder's two rates taken from it."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from sift.kernel import device_load, media
from sift.kernel.config import Settings
from sift.kernel.log import get_logger
from sift.kernel.long_paths import tool_path
from sift.kernel.subprocess import Priority
from sift.slices.performance import choosing

log = get_logger(__name__)

#: How long each clip is, in seconds: long enough that an encode is work rather than start-up, short
#: enough that a reading of a few seconds holds whole encodes.
CLIP_SECONDS = 10

#: 720p, the commonest size in a library, and quick enough to build on a slow machine.
CLIP_WIDTH = 1280
CLIP_HEIGHT = 720
CLIP_RATE = 30

#: Runs of each level: the middle one is kept, and the lowest and highest say how sure it is.
REPEATS = 3


def others_busy() -> bool:
    """Whether the device reading finds other programs busy: the standing verdict, or the latest
    reading over a line. Sift's own work and its tools are not counted."""
    latest = device_load.READER.latest
    return device_load.READER.busy or (latest is not None and bool(latest.busy()))


def middle(values: Sequence[float]) -> float:
    """The median of a few readings: sorted, the one in the middle, the lower of two when even."""
    ordered = sorted(values)
    return ordered[(len(ordered) - 1) // 2]


@dataclass(frozen=True)
class Decode:
    """How fast this machine decodes and seeks the clip at 720p, which a Build reads by."""

    frames_per_second: float
    """Frames of 720p decoded per second by one task with a background job's thread share."""
    seek_seconds: float
    """What one more moment costs when taken by seeking on the local disk; a share adds its own."""

    def as_dict(self) -> dict[str, object]:
        return {
            "frames_per_second": round(self.frames_per_second, 1),
            "seek_seconds": round(self.seek_seconds, 4),
        }


# --- measuring the decoder ------------------------------------------------------------------------

#: Where the seek half takes its moments, as fractions of the clip: spread, as a strip's are.
SEEK_MOMENTS = tuple((index + 0.5) / 10 for index in range(10))


async def _decode_once(source: Path, settings: Settings) -> float:
    """Decode the whole clip with one background task's thread share. Seconds it took."""
    started = time.monotonic()
    await media.run(
        [
            settings.ffmpeg_path,
            *media.background_flags(settings),
            "-i",
            tool_path(source),
            "-f",
            "null",
            "-",
        ],
        time_limit=300.0,
        priority=Priority.NORMAL,
    )
    return time.monotonic() - started


async def _seek_run(source: Path, ats: Sequence[float], settings: Settings) -> float:
    """Seconds to take a frame at each of `ats` by seeking, as `media.moments_to_files` does."""
    argv = [settings.ffmpeg_path, *media.background_flags(settings)]
    for at in ats:
        argv += ["-ss", f"{at:.3f}", "-i", tool_path(source)]
    for index in range(len(ats)):
        argv += ["-map", f"{index}:v", "-frames:v", "1", "-f", "null", "-"]
    started = time.monotonic()
    await media.run(argv, time_limit=120.0, priority=Priority.NORMAL)
    return time.monotonic() - started


#: The least one reading of the decoder lasts: a whole clip or more.
DECODE_READING_SECONDS = 2.0

#: The longest the decoder's two figures may take between them, past the stage's own deadline.
DECODE_SECONDS = 120.0


async def measure_decode(
    source: Path,
    settings: Settings,
    *,
    repeats: int = REPEATS,
    decode: Callable[[Path, Settings], Awaitable[float]] | None = None,
    seek: Callable[[Path, Sequence[float], Settings], Awaitable[float]] | None = None,
    busy: Callable[[], bool] = others_busy,
    clock: Callable[[], float] = time.monotonic,
    least_seconds: float = DECODE_READING_SECONDS,
) -> Decode | None:
    """The Build's two rates, each the middle of at least `repeats` readings taken as
    `choosing` takes them: warmed up, a reading while other programs were busy taken again.
    None if the decoder can't run or no reading could be kept."""
    run_decode = decode or _decode_once
    run_seek = seek or _seek_run
    ats = [CLIP_SECONDS * at for at in SEEK_MOMENTS]

    async def frames(_one: int) -> tuple[float, float]:
        return float(CLIP_SECONDS * CLIP_RATE), await run_decode(source, settings)

    async def moments(_one: int) -> tuple[float, float]:
        return float(len(ats)), await run_seek(source, ats, settings)

    figures = []
    try:
        for work in (frames, moments):
            taken = await choosing.choose(
                (1,),
                work,
                least_seconds=least_seconds,
                seconds=DECODE_SECONDS / 2,
                min_rounds=repeats,
                max_rounds=repeats + 2,
                busy=busy,
                clock=clock,
                max_warmups=2,
            )
            figures.append(taken.figure(1))
    except (media.FFmpegError, OSError) as error:
        log.warning("performance.selftest.no_decoder", error=str(error))
        return None
    decoded, sought = figures
    if decoded is None or sought is None or not decoded.readings or not sought.readings:
        return None
    found = Decode(
        frames_per_second=decoded.middle,
        seek_seconds=1 / sought.middle if sought.middle > 0 else 0.0,
    )
    log.info(
        "performance.selftest.decode",
        **found.as_dict(),
        decode_spread=round(decoded.spread, 3),
        seek_spread=round(sought.spread, 3),
    )
    return found
