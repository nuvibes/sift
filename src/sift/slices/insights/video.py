# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import shutil
import struct
import tempfile
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

from sift.kernel.media import BASE_FLAGS, Accelerator, Encoder, run
from sift.kernel.refused import Answered
from sift.kernel.subprocess import Priority

FPS = 30

MOST_FRAMES = 30 * 60 * FPS // 10

MOST_BYTES = 400 * 1024 * 1024

MOST_PICTURE_BYTES = 8 * 1024 * 1024
MOST_PIXELS = 24_000_000

TIME_LIMIT = 900.0

_HEAD = struct.Struct(">IH")

_QUALITY = 20


class NotMade(Answered):
    status = 500
    says = "Sift couldn't create the video."


class NotAFilm(Answered, ValueError):
    status = 400


@dataclass(frozen=True, slots=True)
class Frame:
    picture: bytes
    held: int


async def frames_of(chunks: AsyncIterator[bytes]) -> list[Frame]:
    buffer = bytearray()
    frames: list[Frame] = []
    count = taken = 0
    async for chunk in chunks:
        buffer.extend(chunk)
        taken += len(chunk)
        if taken > MOST_BYTES:
            raise NotAFilm("The recap's video is too large to create.")
        while len(buffer) >= _HEAD.size:
            size, held = _HEAD.unpack_from(buffer)
            if size > MOST_PICTURE_BYTES:
                raise NotAFilm("The recap's video is too large to create.")
            if len(buffer) < _HEAD.size + size:
                break
            picture = bytes(buffer[_HEAD.size : _HEAD.size + size])
            del buffer[: _HEAD.size + size]
            if not picture.startswith(b"\xff\xd8") or held < 1:
                raise NotAFilm("Those aren't frames Sift can encode.")
            count += held
            if count > MOST_FRAMES:
                raise NotAFilm("The recap's video is too long to create.")
            frames.append(Frame(picture, held))
    if buffer or not frames:
        raise NotAFilm("Those aren't frames Sift can encode.")
    return frames


def piped(frames: list[Frame]) -> list[bytes]:
    return [one.picture for one in frames for _ in range(one.held)]


def encode_args(
    ffmpeg: str, destination: Path, encoder: Encoder, device: str | None = None
) -> list[str]:
    hardware: list[str] = []
    shaped = ["-pix_fmt", "yuv420p"]
    video = ["-c:v", encoder.value]
    if encoder is Encoder.CPU:
        video += ["-preset", "veryfast", "-crf", str(_QUALITY), "-tune", "stillimage"]
    elif encoder is Encoder.NVENC:
        video += ["-preset", "p4", "-rc", "vbr", "-cq", str(_QUALITY)]
    elif encoder is Encoder.QSV:
        shaped = ["-vf", "format=nv12"]
        video += ["-global_quality", str(_QUALITY)]
    else:
        if not device:
            raise ValueError("VAAPI needs a render node, and none was given")
        hardware = ["-vaapi_device", device]
        shaped = ["-vf", "format=nv12,hwupload"]
        video += ["-qp", str(_QUALITY)]
    return [
        ffmpeg,
        *BASE_FLAGS,
        *hardware,
        "-f",
        "image2pipe",
        "-framerate",
        str(FPS),
        "-c:v",
        "mjpeg",
        "-max_pixels",
        str(MOST_PIXELS),
        "-i",
        "pipe:0",
        *shaped,
        *video,
        "-r",
        str(FPS),
        "-movflags",
        "+faststart",
        "-an",
        str(destination),
    ]


async def encode(
    frames: list[Frame], *, ffmpeg: str, accelerator: Accelerator | None, device: str | None
) -> bytes:
    pictures = piped(frames)
    workspace = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="sift-recap-video-"))
    try:
        destination = workspace / "recap.mp4"

        async def attempt(encoder: Encoder, _decode: tuple[str, ...]) -> bytes:
            argv = encode_args(
                ffmpeg, destination, encoder, device if encoder is Encoder.VAAPI else None
            )
            await run(argv, time_limit=TIME_LIMIT, stdin=pictures, priority=Priority.BACKGROUND)
            return await asyncio.to_thread(destination.read_bytes)

        if accelerator is None:
            return await attempt(Encoder.CPU, ())
        return await accelerator.run(attempt)
    finally:
        await asyncio.to_thread(shutil.rmtree, workspace, True)
