# SPDX-License-Identifier: AGPL-3.0-or-later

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

CLIP_SECONDS = 10

CLIP_WIDTH = 1280
CLIP_HEIGHT = 720
CLIP_RATE = 30

REPEATS = 3


def others_busy() -> bool:
    latest = device_load.READER.latest
    return device_load.READER.busy or (latest is not None and bool(latest.busy()))


def middle(values: Sequence[float]) -> float:
    ordered = sorted(values)
    return ordered[(len(ordered) - 1) // 2]


@dataclass(frozen=True)
class Decode:
    frames_per_second: float
    seek_seconds: float

    def as_dict(self) -> dict[str, object]:
        return {
            "frames_per_second": round(self.frames_per_second, 1),
            "seek_seconds": round(self.seek_seconds, 4),
        }


SEEK_MOMENTS = tuple((index + 0.5) / 10 for index in range(10))


async def _decode_once(source: Path, settings: Settings) -> float:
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
    argv = [settings.ffmpeg_path, *media.background_flags(settings)]
    for at in ats:
        argv += ["-ss", f"{at:.3f}", "-i", tool_path(source)]
    for index in range(len(ats)):
        argv += ["-map", f"{index}:v", "-frames:v", "1", "-f", "null", "-"]
    started = time.monotonic()
    await media.run(argv, time_limit=120.0, priority=Priority.NORMAL)
    return time.monotonic() - started


DECODE_READING_SECONDS = 2.0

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
