# SPDX-License-Identifier: AGPL-3.0-or-later
# quirk: ffmpeg decodes a file from its start when the seek is given after the input

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from pathlib import Path

from sift.kernel.config import Settings
from sift.kernel.log import get_logger, timing_hook
from sift.kernel.long_paths import tool_path
from sift.kernel.media import HDR_TO_SDR, Encoder, FFmpegError
from sift.kernel.media import run as run_tool
from sift.slices.player import tuning

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class SegmentSpec:
    source: Path
    destination: Path
    start_seconds: float
    duration_seconds: float
    scale_height: int | None = None
    encoder: Encoder = Encoder.CPU
    device: str | None = None

    decode: tuple[str, ...] = ()

    hdr: bool = False

    level: str | None = None


def segment_args(spec: SegmentSpec, *, settings: Settings) -> list[str]:
    argv = [settings.ffmpeg_path, *_BASE, *spec.decode]

    if spec.start_seconds > 0:
        argv += ["-ss", f"{spec.start_seconds:.3f}"]

    argv += ["-i", tool_path(spec.source), "-t", f"{spec.duration_seconds:.3f}"]

    argv += _encode_args(spec)

    argv += [
        "-f",
        "mp4",
        "-movflags",
        "empty_moov+default_base_moof+dash",
        "-output_ts_offset",
        f"{spec.start_seconds:.3f}",
        "-muxdelay",
        "0",
        tool_path(spec.destination),
    ]
    return argv


_MEDIA_BOX = b"moof"

_REQUIRED_INIT_BOX = b"moov"


def split_fragment(raw: bytes) -> tuple[bytes, bytes]:
    at = 0
    total = len(raw)
    while at + 8 <= total:
        size = int.from_bytes(raw[at : at + 4], "big")
        name = raw[at + 4 : at + 8]
        if name == _MEDIA_BOX:
            init = raw[:at]
            if _REQUIRED_INIT_BOX not in init:
                raise FFmpegError("the rendered fragment carries no track description")
            return init, raw[at:]
        if size < 8:
            break
        at += size
    return raw, b""


def _encode_args(spec: SegmentSpec) -> list[str]:
    argv: list[str] = []

    filters: list[str] = []
    if spec.hdr:
        filters.append(HDR_TO_SDR)
    if spec.scale_height is not None:
        filters.append(f"scale=-2:min({spec.scale_height}\\,ih)")

    if spec.encoder is Encoder.VAAPI:
        if spec.device is None:
            raise ValueError("VAAPI needs a render node, and none was given")
        argv += ["-vaapi_device", spec.device]
        filters.append("format=nv12")
        filters.append("hwupload")

    if filters:
        argv += ["-vf", ",".join(filters)]

    argv += ["-c:v", spec.encoder.value]

    # quirk: NVENC refuses 4:2:2 and 10-bit frames with an error that does not say so
    if spec.encoder is not Encoder.VAAPI:
        argv += ["-pix_fmt", "yuv420p"]

    argv += ["-profile:v", "high"]
    if spec.level is not None:
        argv += ["-level", spec.level]

    argv += _quality_args(spec)
    frames_per_segment = tuning.SEGMENT_SECONDS
    argv += [
        "-force_key_frames",
        f"expr:gte(t,n_forced*{frames_per_segment:g})",
        "-sc_threshold",
        "0",
    ]

    argv += ["-c:a", "aac", "-b:a", tuning.COMPAT_AUDIO_BITRATE, "-ac", "2"]
    return argv


def _quality_args(spec: SegmentSpec) -> list[str]:
    argv: list[str] = []
    match spec.encoder:
        case Encoder.NVENC:
            argv += ["-preset", "p4", "-rc", "vbr", "-cq", str(tuning.COMPAT_CRF)]
        case Encoder.QSV:
            argv += ["-global_quality", str(tuning.COMPAT_CRF)]
        case Encoder.VAAPI:
            argv += ["-qp", str(tuning.COMPAT_CRF)]
        case _:
            argv += ["-preset", tuning.COMPAT_PRESET, "-crf", str(tuning.COMPAT_CRF)]
    return argv


_BASE = (
    "-hide_banner",
    "-loglevel",
    "error",
    "-nostdin",
    "-y",
    "-max_alloc",
    str(1 << 30),
)


async def render(argv: list[str], destination: Path, *, stage: str) -> float:
    await asyncio.to_thread(destination.parent.mkdir, parents=True, exist_ok=True)
    partial = destination.with_name(f".{destination.name}.partial")
    argv = [*argv[:-1], tool_path(partial)]

    started = time.monotonic()
    try:
        with timing_hook(f"player.render.{stage}"):
            await run_tool(argv, time_limit=tuning.SEGMENT_TIMEOUT_SECONDS)
        elapsed = time.monotonic() - started
        await asyncio.to_thread(partial.replace, destination)
    finally:
        await asyncio.to_thread(partial.unlink, missing_ok=True)

    log.info("player.segment_rendered", stage=stage, seconds=round(elapsed, 3))
    return elapsed


def realtime_ratio(*, elapsed_seconds: float, video_seconds: float) -> float | None:
    if elapsed_seconds <= 0 or video_seconds <= 0:
        return None
    return video_seconds / elapsed_seconds
