# SPDX-License-Identifier: AGPL-3.0-or-later
# quirk: ffmpeg can write an animated WebP but not read one

from __future__ import annotations

import asyncio
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from sift.kernel import lanes, media, subprocess
from sift.kernel.config import Settings
from sift.kernel.content import Asset, ContentStore, DerivativeKind
from sift.kernel.log import get_logger
from sift.kernel.long_paths import listed, real_path, system_path, tool_path

log = get_logger(__name__)

PROBE_TIMEOUT_SECONDS = 30

DUMP_TIMEOUT_SECONDS = 120

MAX_DUMPED_PIXELS = 2_000_000_000

ENCODE_TIMEOUT_SECONDS = 300

_FRAME_SUFFIX = ".png"
_FRAME_PREFIX = "frame_"
_FRAME_PATTERN = f"{_FRAME_PREFIX}%04d{_FRAME_SUFFIX}"

# quirk: Browsers show an animation's frame with no useful duration for 100 ms
_DEFAULT_FRAME_MS = 100

_CANVAS = re.compile(r"^[ \t]*Canvas size[ \t]+(\d+)[ \t]+x[ \t]+(\d+)[ \t\r]*$", re.MULTILINE)
_ANIMATION = re.compile(r"^[ \t]*Animation:[ \t]*(\d+)[ \t\r]*$", re.MULTILINE)
_FRAME_DURATION = re.compile(r"^[ \t]*Duration:[ \t]*(\d+)[ \t\r]*$", re.MULTILINE)


class WebpError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Animation:
    width: int
    height: int
    frames: int
    duration_ms: int

    @property
    def fps(self) -> float:
        if self.duration_ms <= 0:
            return 1000 / _DEFAULT_FRAME_MS
        return self.frames * 1000 / self.duration_ms


async def inspect(path: Path, *, settings: Settings) -> Animation:
    argv = await lanes.ask(path, partial(_inspect_args, path, settings))
    try:
        result = await subprocess.run(
            argv,
            time_limit=PROBE_TIMEOUT_SECONDS,
            capture_stdout=True,
            priority=subprocess.Priority.BACKGROUND,
            confined=True,
        )
    except subprocess.SubprocessError as error:
        raise WebpError(str(error)) from error

    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace").strip() or "no detail"
        raise WebpError(f"webpinfo failed: {detail}")

    report = result.stdout.decode("utf-8", "replace")
    if not (canvas := _CANVAS.search(report)):
        raise WebpError("webpinfo reported no canvas size")
    animated = _ANIMATION.search(report)
    if animated is None or animated.group(1) == "0":
        raise WebpError("this WebP is a still picture, not a GIF")

    durations = [
        int(match.group(1)) or _DEFAULT_FRAME_MS for match in _FRAME_DURATION.finditer(report)
    ]
    if not durations:
        raise WebpError("webpinfo found no frames")

    return Animation(
        width=int(canvas.group(1)),
        height=int(canvas.group(2)),
        frames=len(durations),
        duration_ms=sum(durations),
    )


async def dump_frames(
    path: Path, into: Path, *, settings: Settings, animation: Animation
) -> list[Path]:
    if animation.width * animation.height * animation.frames > MAX_DUMPED_PIXELS:
        raise WebpError("this GIF has too many frames at its size to convert")
    argv = await lanes.ask(path, partial(_dump_args, path, into, settings))
    try:
        result = await subprocess.run(
            argv,
            time_limit=DUMP_TIMEOUT_SECONDS,
            capture_stdout=True,
            priority=subprocess.Priority.BACKGROUND,
            confined=True,
            writes=[into / _FRAME_PATTERN],
        )
    except subprocess.SubprocessError as error:
        raise WebpError(str(error)) from error

    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace").strip() or "no detail"
        raise WebpError(f"anim_dump failed: {detail}")

    frames = await asyncio.to_thread(_written_frames, into)
    if not frames:
        raise WebpError("anim_dump wrote no frames")
    return frames


def _inspect_args(path: Path, settings: Settings) -> list[str]:
    return [settings.webpinfo_path, tool_path(real_path(path))]


def _dump_args(path: Path, into: Path, settings: Settings) -> list[str]:
    os.makedirs(system_path(into), exist_ok=True)
    return [
        settings.anim_dump_path,
        "-folder",
        tool_path(real_path(into)),
        "-prefix",
        _FRAME_PREFIX,
        tool_path(real_path(path)),
    ]


def _written_frames(into: Path) -> list[Path]:
    return sorted(
        one
        for one, _entry in listed(into)
        if one.name.startswith(_FRAME_PREFIX) and one.name.endswith(_FRAME_SUFFIX)
    )


def encode_args(frames_in: Path, destination: Path, *, fps: float, settings: Settings) -> list[str]:
    return [
        settings.ffmpeg_path,
        *media.background_flags(settings),
        "-framerate",
        f"{fps:.4f}",
        "-i",
        tool_path(frames_in / _FRAME_PATTERN),
        "-vf",
        "scale=ceil(iw/2)*2:ceil(ih/2)*2",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-an",
        tool_path(destination),
    ]


def needs_a_readable_copy(asset: Asset) -> bool:
    return asset.mime == "image/webp" and asset.media_type != "image"


async def readable_copy(
    store: ContentStore, asset: Asset, original: Path, *, settings: Settings
) -> Path:
    for existing in await store.derivatives(asset.id):
        if existing.kind is DerivativeKind.RENDITION:
            if (on_disk := await store.derivative_at(existing.rel_cache_path)) is not None:
                return on_disk
            break

    async with lanes.reading(original):
        animation = await inspect(original, settings=settings)
    with tempfile.TemporaryDirectory(prefix="sift-webp-") as workspace:
        scratch = Path(workspace)
        async with lanes.reading(original):
            await dump_frames(original, scratch, settings=settings, animation=animation)
        built = scratch / "readable.mp4"
        await media.run(
            encode_args(scratch, built, fps=animation.fps, settings=settings),
            time_limit=ENCODE_TIMEOUT_SECONDS,
            priority=subprocess.Priority.BACKGROUND,
        )
        size = await asyncio.to_thread(lambda: os.stat(system_path(built)).st_size)
        derivative = await store.add_derivative(
            asset.id, DerivativeKind.RENDITION, extension="mp4", size_bytes=size
        )
        destination = settings.cache_dir / derivative.rel_cache_path
        await asyncio.to_thread(_place, built, destination)

    log.info("webp.readable_copy", asset_id=asset.id, frames=animation.frames)
    return destination


def _place(built: Path, destination: Path) -> None:
    os.makedirs(system_path(destination.parent), exist_ok=True)
    shutil.move(system_path(built), system_path(destination))
