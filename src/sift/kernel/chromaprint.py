# SPDX-License-Identifier: AGPL-3.0-or-later
# quirk: A Chromaprint of part of a track scores as random against the print of the whole

from __future__ import annotations

import asyncio
import struct
import tempfile
from dataclasses import dataclass
from pathlib import Path

from sift.kernel import media, subprocess
from sift.kernel.config import Settings
from sift.kernel.log import get_logger, timing_hook
from sift.kernel.long_paths import tool_path

log = get_logger(__name__)

ALGORITHM = 1

FP_FORMAT_RAW = "0"

READ_STAGE = "chromaprint.read"

_SAMPLE_RATE = 11_025
_SAMPLES_PER_VALUE = 1_365

TIME_LIMIT_SECONDS = 1800.0

_TOOL: str | None = None


@dataclass(frozen=True, slots=True)
class Fingerprint:
    algorithm: int
    tool: str
    duration_ms: int
    offset_ms: int
    values: tuple[int, ...]

    @property
    def blob(self) -> bytes:
        return struct.pack(f"<{len(self.values)}I", *self.values)

    @property
    def empty(self) -> bool:
        return not self.values


def parse(raw: bytes) -> tuple[int, ...]:
    if len(raw) % 4:
        raise ValueError(f"a raw fingerprint is a whole number of 32-bit values, not {len(raw)}")
    return struct.unpack(f"<{len(raw) // 4}I", raw)


def covers_ms(values: int) -> int:
    return round(values * _SAMPLES_PER_VALUE * 1000 / _SAMPLE_RATE)


async def tool_version(settings: Settings) -> str:
    global _TOOL
    if _TOOL is None:
        try:
            said = await media.run(
                [settings.ffmpeg_path, "-version"], time_limit=30.0, capture=True
            )
        except media.FFmpegError as exc:
            log.warning("chromaprint.no_version", reason=str(exc))
            _TOOL = "ffmpeg"
        else:
            first = said.decode("utf-8", "replace").splitlines()
            _TOOL = first[0].strip() if first else "ffmpeg"
    return _TOOL


def forget_tool_version() -> None:
    global _TOOL
    _TOOL = None


def args(source: Path, into: Path, *, settings: Settings) -> list[str]:
    return [
        settings.ffmpeg_path,
        *media.BASE_FLAGS,
        "-i",
        tool_path(source),
        "-vn",
        "-map",
        "0:a:0",
        "-f",
        "chromaprint",
        "-fp_format",
        FP_FORMAT_RAW,
        "-algorithm",
        str(ALGORITHM),
        tool_path(into),
    ]


async def read_whole_track(source: Path, *, settings: Settings) -> Fingerprint:
    tool = await tool_version(settings)
    with (
        timing_hook(READ_STAGE),
        tempfile.TemporaryDirectory(prefix="sift-chromaprint-") as workspace,
    ):
        raw = Path(workspace) / "fingerprint.raw"
        try:
            await media.run(
                args(source, raw, settings=settings),
                time_limit=TIME_LIMIT_SECONDS,
                priority=subprocess.Priority.BACKGROUND,
                reads=source,
            )
            written = await asyncio.to_thread(raw.read_bytes)
        except (media.FFmpegError, OSError) as exc:
            log.info("chromaprint.no_audio", path=str(source), reason=str(exc))
            return empty(tool)
        try:
            values = parse(written)
        except ValueError as exc:
            log.warning("chromaprint.unreadable", path=str(source), reason=str(exc))
            return empty(tool)
    return Fingerprint(
        algorithm=ALGORITHM,
        tool=tool,
        duration_ms=covers_ms(len(values)),
        offset_ms=0,
        values=values,
    )


def empty(tool: str) -> Fingerprint:
    return Fingerprint(algorithm=ALGORITHM, tool=tool, duration_ms=0, offset_ms=0, values=())
