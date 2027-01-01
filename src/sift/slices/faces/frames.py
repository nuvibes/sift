# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from collections.abc import AsyncGenerator, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from sift.kernel import lanes, media, sampling
from sift.kernel.config import Settings
from sift.kernel.log import get_logger
from sift.kernel.long_paths import tool_path
from sift.kernel.ml import pictures
from sift.kernel.subprocess import Priority, SubprocessError
from sift.kernel.subprocess import capture as subprocess_capture
from sift.kernel.threads import in_turn
from sift.slices.faces import tuning
from sift.slices.faces.models import Box

log = get_logger(__name__)

_FRAME_TIMEOUT = 120.0

_WHOLE_FILE_TIMEOUT = 300.0


@dataclass(frozen=True, slots=True)
class Frame:
    pixels: np.ndarray
    timestamp_ms: int


def output_size(
    width: int, height: int, long_side: int = tuning.FRAME_LONG_SIDE
) -> tuple[int, int]:
    longest = max(width, height)
    if longest <= long_side:
        return max(2, width - width % 2), max(2, height - height % 2)
    ratio = long_side / longest
    return max(2, int(width * ratio) // 2 * 2), max(2, int(height * ratio) // 2 * 2)


def source_size(width: int, height: int) -> tuple[int, int]:
    return output_size(width, height, max(2, width, height))


def enlargement(width: int, height: int) -> tuple[float, float]:
    working = output_size(width, height)
    own = source_size(width, height)
    return own[0] / working[0], own[1] / working[1]


def reach(box: Box, width: int, height: int) -> tuple[int, int, int, int]:
    centre_x, centre_y = box.centre()
    half = box.long_side * tuning.SOURCE_REACH
    left = max(0, int(centre_x - half))
    top = max(0, int(centre_y - half))
    right = min(width, int(np.ceil(centre_x + half)))
    bottom = min(height, int(np.ceil(centre_y + half)))
    return left, top, max(left + 1, right), max(top + 1, bottom)


@dataclass(frozen=True, slots=True)
class Window:
    pixels: np.ndarray
    left: int
    top: int


def cut(picture: np.ndarray, box: Box) -> Window:
    height, width = picture.shape[:2]
    left, top, right, bottom = reach(box, width, height)
    return Window(pixels=picture[top:bottom, left:right].copy(), left=left, top=top)


def pieces_of(picture: np.ndarray | None, boxes: Sequence[Box]) -> list[Window | None]:
    return [None if picture is None else cut(picture, box) for box in boxes]


def frame_args(
    path: Path,
    timestamp_ms: int,
    *,
    width: int,
    height: int,
    settings: Settings,
) -> list[str]:
    return media.raw_frame_args(
        path,
        moment_at(timestamp_ms),
        filters=frame_filter(width, height),
        pixel_format=FRAME_PIXELS,
        settings=settings,
    )


MOMENTS_PER_READ = 8

FRAME_PIXELS = "rgb24"


def moment_at(timestamp_ms: int) -> media.Moment:
    return media.Moment(seek=() if timestamp_ms <= 0 else ("-ss", media.seconds(timestamp_ms)))


def frame_filter(width: int, height: int) -> str:
    return f"scale={width}:{height}"


def frame_requests(facts: media.FileFacts, *, density: float) -> list[media.FrameRequest]:
    out_width, out_height = output_size(facts.width, facts.height)
    if facts.media_type == "image":
        own_width, own_height = source_size(facts.width, facts.height)
        sizes = dict.fromkeys(((out_width, out_height), (own_width, own_height)))
        return [
            media.RawFrames(
                moments=(pictures.STILL,),
                filters=frame_filter(width, height),
                pixel_format=FRAME_PIXELS,
                frame_bytes=width * height * 3,
                size=(width, height),
            )
            for width, height in sizes
        ]
    if facts.media_type != "video":
        return []
    return [
        media.RawFrames(
            moments=tuple(
                moment_at(at) for at in sampling.face_frames(facts.duration_ms, density=density)
            ),
            filters=frame_filter(out_width, out_height),
            pixel_format=FRAME_PIXELS,
            frame_bytes=out_width * out_height * 3,
        )
    ]


def all_frames_args(
    path: Path, *, width: int, height: int, settings: Settings, stream: int = 0
) -> list[str]:
    return [
        settings.ffmpeg_path,
        *media.background_flags(settings),
        "-i",
        tool_path(path),
        *(("-map", f"0:v:{stream}") if stream else ()),
        "-vf",
        f"scale={width}:{height}",
        "-pix_fmt",
        "rgb24",
        "-f",
        "rawvideo",
        "pipe:1",
    ]


def split(raw: media.Pixels, width: int, height: int) -> list[np.ndarray]:
    stride = width * height * 3
    if stride <= 0:
        return []
    count = len(raw) // stride
    return [
        np.frombuffer(raw, dtype=np.uint8, count=stride, offset=index * stride).reshape(
            height, width, 3
        )
        for index in range(count)
    ]


def thin(frames: Sequence[np.ndarray], wanted: int) -> list[int]:
    if len(frames) <= wanted:
        return list(range(len(frames)))
    step = (len(frames) - 1) / (wanted - 1) if wanted > 1 else 0
    return sorted({round(index * step) for index in range(wanted)})


class Reader:
    def __init__(self, settings: Settings, *, priority: Priority = Priority.BACKGROUND) -> None:
        self._settings = settings
        self._priority = priority

    async def stream(
        self,
        path: Path,
        *,
        media_type: str,
        width: int,
        height: int,
        timestamps: Sequence[int],
        long_side: int = tuning.FRAME_LONG_SIDE,
    ) -> AsyncGenerator[Frame]:
        out_width, out_height = output_size(width, height, long_side)
        if media_type == "gif":
            for frame in await self._gif(path, out_width, out_height, len(timestamps)):
                yield frame
            return
        if media_type == "image":
            for frame in await self._single(path, 0, out_width, out_height):
                yield frame
            return

        previous: np.ndarray | None = None
        for start in range(0, len(timestamps), MOMENTS_PER_READ):
            run = timestamps[start : start + MOMENTS_PER_READ]
            raws = await media.raw_moments(
                path,
                [moment_at(timestamp_ms) for timestamp_ms in run],
                filters=frame_filter(out_width, out_height),
                pixel_format=FRAME_PIXELS,
                frame_bytes=out_width * out_height * 3,
                settings=self._settings,
                time_limit=_FRAME_TIMEOUT * len(run),
                priority=self._priority,
            )
            for timestamp_ms, raw in zip(run, raws, strict=True):
                if raw is None:
                    log.warning("faces.frame.unreadable", timestamp_ms=timestamp_ms)
                    continue
                for picture in split(raw, out_width, out_height):
                    if previous is not None and np.array_equal(previous, picture):
                        continue
                    previous = picture
                    yield Frame(pixels=picture, timestamp_ms=timestamp_ms)

    async def windows(
        self,
        path: Path,
        *,
        media_type: str,
        width: int,
        height: int,
        wanted: Sequence[tuple[int, Box]],
    ) -> list[Window | None]:
        if not wanted or media_type == "gif":
            return [None] * len(wanted)
        own_width, own_height = source_size(width, height)
        own_bytes = own_width * own_height * 3
        if media_type == "image":
            whole = await self._single(path, 0, own_width, own_height)
            picture = whole[0].pixels if whole else None
            return await in_turn(pieces_of, picture, [box for _, box in wanted])

        work_width, work_height = output_size(width, height)
        per_read = max(1, MOMENTS_PER_READ * work_width * work_height * 3 // own_bytes)
        moments = sorted({timestamp_ms for timestamp_ms, _ in wanted})
        answer: dict[int, list[Window | None]] = {}
        for start in range(0, len(moments), per_read):
            run = moments[start : start + per_read]
            raws = await media.raw_moments(
                path,
                [moment_at(timestamp_ms) for timestamp_ms in run],
                filters=frame_filter(own_width, own_height),
                pixel_format=FRAME_PIXELS,
                frame_bytes=own_bytes,
                settings=self._settings,
                time_limit=_FRAME_TIMEOUT * len(run),
                priority=self._priority,
            )
            for timestamp_ms, raw in zip(run, raws, strict=True):
                split_up = [] if raw is None else split(raw, own_width, own_height)
                picture = split_up[0] if split_up else None
                if picture is None:
                    log.warning("faces.frame.unreadable_at_size", timestamp_ms=timestamp_ms)
                answer[timestamp_ms] = await in_turn(
                    pieces_of, picture, [box for at, box in wanted if at == timestamp_ms]
                )
        position = {timestamp_ms: 0 for timestamp_ms in answer}
        ordered: list[Window | None] = []
        for timestamp_ms, _ in wanted:
            ordered.append(answer[timestamp_ms][position[timestamp_ms]])
            position[timestamp_ms] += 1
        return ordered

    async def _single(self, path: Path, timestamp_ms: int, width: int, height: int) -> list[Frame]:
        held = (
            pictures.held(path, filters=frame_filter(width, height), pixel_format=FRAME_PIXELS)
            if timestamp_ms <= 0
            else None
        )
        if held is not None:
            return [
                Frame(pixels=picture, timestamp_ms=timestamp_ms)
                for picture in split(held, width, height)
            ]
        argv = frame_args(
            path,
            timestamp_ms,
            width=width,
            height=height,
            settings=self._settings,
        )
        decoded = await self._pictures(argv, width, height, _FRAME_TIMEOUT, path=path)
        return [Frame(pixels=picture, timestamp_ms=timestamp_ms) for picture in decoded]

    async def _pictures(
        self, argv: list[str], width: int, height: int, time_limit: float, *, path: Path
    ) -> list[np.ndarray]:
        try:
            async with lanes.reading(path):
                raw = await subprocess_capture(argv, time_limit=time_limit, priority=self._priority)
        except SubprocessError as error:
            raise media.FFmpegError(str(error)) from error
        return split(raw, width, height)

    async def _gif(self, path: Path, width: int, height: int, wanted: int) -> list[Frame]:
        stream = await media.moving_stream_of(
            path, settings=self._settings, priority=self._priority
        )
        argv = all_frames_args(
            path, width=width, height=height, settings=self._settings, stream=stream
        )
        every = await self._pictures(argv, width, height, _WHOLE_FILE_TIMEOUT, path=path)
        if not every:
            return []
        keep = thin(every, max(1, wanted))
        return [Frame(pixels=every[index], timestamp_ms=index) for index in keep]


def long_side_scale(long_side: int) -> str:
    return f"scale='if(gte(iw,ih),min({long_side},iw),-2)':'if(gte(iw,ih),-2,min({long_side},ih))'"


REFERENCE_LONG_SIDE = 2048


def crop_of(share: tuple[float, float, float, float]) -> str:
    left, top, right, bottom = share
    return f"crop=w=iw*{right - left:.6f}:h=ih*{bottom - top:.6f}:x=iw*{left:.6f}:y=ih*{top:.6f}"


async def decode_image(
    path: Path,
    settings: Settings,
    *,
    long_side: int = REFERENCE_LONG_SIDE,
    piece: tuple[float, float, float, float] | None = None,
) -> np.ndarray | None:
    scale = long_side_scale(long_side)
    argv = [
        settings.ffmpeg_path,
        *media.background_flags(settings),
        "-i",
        tool_path(path),
        "-frames:v",
        "1",
        "-vf",
        scale if piece is None else f"{crop_of(piece)},{scale}",
        "-f",
        "image2pipe",
        "-vcodec",
        "ppm",
        "pipe:1",
    ]
    try:
        raw = await media.run(argv, time_limit=_FRAME_TIMEOUT, capture=True, reads=path)
    except media.FFmpegError as error:
        log.warning("faces.reference.unreadable", path=str(path), detail=str(error))
        return None
    return await in_turn(_ppm_picture, raw)


_PPM_HEADER = re.compile(rb"\AP6\s+(\d+)\s+(\d+)\s+255\s")


async def decode_picture_bytes(
    blob: bytes, settings: Settings, *, long_side: int = REFERENCE_LONG_SIDE
) -> np.ndarray | None:
    argv = [
        settings.ffmpeg_path,
        *media.background_flags(settings),
        "-i",
        "pipe:0",
        "-frames:v",
        "1",
        "-vf",
        long_side_scale(long_side),
        "-f",
        "image2pipe",
        "-vcodec",
        "ppm",
        "pipe:1",
    ]
    try:
        raw = await media.run(argv, time_limit=_FRAME_TIMEOUT, capture=True, stdin=blob)
    except media.FFmpegError as error:
        log.warning("faces.starter.unreadable", detail=str(error))
        return None
    return await in_turn(_ppm_picture, raw)


def _ppm_picture(raw: bytes) -> np.ndarray | None:
    header = _PPM_HEADER.match(raw)
    if header is None:
        return None
    width, height = int(header.group(1)), int(header.group(2))
    body = raw[header.end() : header.end() + width * height * 3]
    if width <= 0 or height <= 0 or len(body) != width * height * 3:
        return None
    return np.frombuffer(body, dtype=np.uint8).reshape(height, width, 3).copy()
