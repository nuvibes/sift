# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import dataclass

from sift.kernel.log import get_logger

log = get_logger(__name__)

MAX_FRAMES = 30

LADDER: tuple[tuple[float, float], ...] = (
    (20.0, 1.0),
    (60.0, 1.0 / 3.0),
    (300.0, 1.0 / 10.0),
)


def picture_span(duration_ms: int | None, video_duration_ms: int | None) -> int:
    whole = max(duration_ms or 0, 0)
    picture = video_duration_ms or 0
    if picture <= 0:
        return whole
    if whole <= 0:
        return picture
    return min(whole, picture)


def frame_rate(duration_ms: int) -> float:
    if duration_ms <= 0:
        return LADDER[0][1]

    seconds = duration_ms / 1000
    for limit, rate in LADDER:
        if seconds <= limit:
            return rate
    return MAX_FRAMES / seconds


def sample_frames(duration_ms: int) -> tuple[int, ...]:
    if duration_ms <= 0:
        return (0,)

    step_ms = 1000 / frame_rate(duration_ms)
    timestamps: list[int] = []
    index = 0
    while True:
        timestamp = round(index * step_ms)
        if timestamp >= duration_ms:
            break
        timestamps.append(timestamp)
        index += 1
    return tuple(timestamps)


@dataclass(frozen=True, slots=True)
class Piece:
    start_ms: int
    length_ms: int


@dataclass(frozen=True, slots=True)
class PreviewShape:
    key: str
    label: str
    total_seconds: float
    segment_seconds: float

    def __post_init__(self) -> None:
        total_ms = round(self.total_seconds * 1000)
        piece_ms = round(self.segment_seconds * 1000)
        if total_ms <= 0 or piece_ms <= 0 or total_ms % piece_ms:
            raise ValueError(
                f"a preview of {self.total_seconds}s cannot be cut evenly every "
                f"{self.segment_seconds}s"
            )


PREVIEW_SHAPES: tuple[PreviewShape, ...] = (
    PreviewShape("brief", "6 seconds", 6.0, 1.5),
    PreviewShape("full", "12 seconds", 12.0, 1.5),
)

DEFAULT_PREVIEW_SHAPE = "full"

PREVIEW_SHAPE_SETTING = "performance.preview_shape"


def preview_shape(key: str) -> PreviewShape:
    for shape in PREVIEW_SHAPES:
        if shape.key == key:
            return shape
    return next(shape for shape in PREVIEW_SHAPES if shape.key == DEFAULT_PREVIEW_SHAPE)


def preview_segments(duration_ms: int, shape: PreviewShape) -> tuple[Piece, ...]:
    total_ms = max(0, round(shape.total_seconds * 1000))
    piece_ms = max(1, round(shape.segment_seconds * 1000))

    if duration_ms <= 0:
        return (Piece(0, total_ms),)

    count = round(total_ms / piece_ms)
    if duration_ms < 2 * total_ms or count <= 1:
        return (Piece(0, min(total_ms, duration_ms)),)

    step = duration_ms / count
    return tuple(Piece(round(index * step), piece_ms) for index in range(count))


# quirk: Browsers refuse to decode a JPEG past a few thousand pixels a side
MAX_SPRITE_FRAMES = 400

SPRITE_LADDER: tuple[tuple[float, float], ...] = (
    (20.0, 2.0),
    (120.0, 1.0),
    (600.0, 1.0 / 3.0),
)

SPRITE_LONG_RATE = 1.0 / 10.0


def sprite_frames(duration_ms: int) -> tuple[int, ...]:
    if duration_ms <= 0:
        return (0,)

    seconds = duration_ms / 1000
    rate = SPRITE_LONG_RATE
    for limit, candidate in SPRITE_LADDER:
        if seconds <= limit:
            rate = candidate
            break

    wanted = min(MAX_SPRITE_FRAMES, max(1, int(seconds * rate)))
    step_ms = duration_ms / wanted

    return tuple(round(index * step_ms) for index in range(wanted))


def hash_frames(duration_ms: int) -> tuple[int, ...]:
    if duration_ms <= 0:
        return (0,)

    step_ms = duration_ms / MAX_FRAMES
    return tuple(round(index * step_ms) for index in range(MAX_FRAMES))


MAX_FACE_FRAMES = 60

FACE_DENSE_SECONDS = 20.0

FACE_SPREAD_SECONDS = 300.0

FACE_DENSE_MOMENTS = 20

FACE_SAMPLING_VERSION = 3


def face_moments(duration_ms: int) -> int:
    if duration_ms <= 0:
        return 1

    seconds = duration_ms / 1000
    if seconds <= FACE_DENSE_SECONDS:
        count = round(seconds)
    elif seconds <= FACE_SPREAD_SECONDS:
        through = (seconds - FACE_DENSE_SECONDS) / (FACE_SPREAD_SECONDS - FACE_DENSE_SECONDS)
        count = round(FACE_DENSE_MOMENTS + through * (MAX_FRAMES - FACE_DENSE_MOMENTS))
    else:
        count = MAX_FRAMES
    return max(1, min(MAX_FRAMES, count))


def face_frames(duration_ms: int, *, density: float = 1.0) -> tuple[int, ...]:
    if duration_ms <= 0:
        return (0,)
    if density <= 0:
        raise ValueError("a density of zero would look at no frames at all")

    wanted = max(1, min(MAX_FACE_FRAMES, round(face_moments(duration_ms) * density)))
    step = duration_ms / wanted
    return tuple(round(index * step) for index in range(wanted))
