# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class Moment:
    seek: tuple[str, ...]


PICTURES_PER_INPUT = 16


PICTURES_PER_THREAD = 3


@dataclass(frozen=True, slots=True)
class Picture:
    width: int
    height: int
    bytes_per_pixel: float


def input_bytes(picture: Picture, *, threads: int) -> int:
    pictures = PICTURES_PER_INPUT + PICTURES_PER_THREAD * max(1, threads)
    return int(picture.width * picture.height * picture.bytes_per_pixel * pictures)


def moments_in_memory(picture: Picture, *, threads: int, budget: int) -> int:
    return max(1, budget // max(1, input_bytes(picture, threads=threads)))


SEEK_THREADS = 1


def picture_from(stream: dict[str, Any]) -> Picture | None:
    width, height = stream.get("width"), stream.get("height")
    if not isinstance(width, int) or not isinstance(height, int) or width <= 0 or height <= 0:
        return None
    layout = str(stream.get("pix_fmt") or "")
    deep = any(mark in layout for mark in ("p9", "p10", "p12", "p14", "p16", "le", "be"))
    if "444" in layout or layout.startswith(("rgb", "bgr", "gbr", "argb", "abgr")):
        samples = 3.0
    elif "422" in layout:
        samples = 2.0
    else:
        samples = 1.5
    return Picture(width=width, height=height, bytes_per_pixel=samples * (2 if deep else 1))


def the_moving_picture(streams: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    pictures = [one for one in streams if one.get("codec_type") == "video"]
    if len(pictures) <= 1:
        return pictures[0] if pictures else None

    # quirk: Cover art inside a video can state a longer duration than the film
    moving = [one for one in pictures if not _is_attached_picture(one)] or pictures
    if len(moving) == 1:
        return moving[0]

    def runs_for(stream: dict[str, Any]) -> tuple[int, float]:
        return (_whole(stream.get("nb_frames")) or 0, _positive(stream.get("duration")) or 0.0)

    return max(moving, key=runs_for)


def position_among_pictures(streams: Sequence[dict[str, Any]], video: dict[str, Any] | None) -> int:
    pictures = [one for one in streams if one.get("codec_type") == "video"]
    for position, one in enumerate(pictures):
        if one is video:
            return position
    return 0


def _is_attached_picture(stream: dict[str, Any]) -> bool:
    disposition = stream.get("disposition")
    return isinstance(disposition, dict) and bool(disposition.get("attached_pic"))


def _whole(raw: object) -> int | None:
    if not isinstance(raw, str | int | float) or isinstance(raw, bool):
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _positive(raw: object) -> float | None:
    if not isinstance(raw, str | int | float) or isinstance(raw, bool):
        return None
    try:
        seconds = float(raw)
    except (TypeError, ValueError):
        return None
    return seconds if seconds > 0 else None


@dataclass(frozen=True, slots=True)
class FrameClock:
    numerator: int
    denominator: int
    start_us: int

    def ticks(self, microseconds: int) -> int:
        unit = self.numerator * 1_000_000
        whole = (abs(microseconds) * self.denominator + unit // 2) // unit
        return -whole if microseconds < 0 else whole

    def at(self, microseconds: int) -> int:
        return self.ticks(microseconds + self.start_us) - self.ticks(self.start_us)


def clock_from(stream: dict[str, Any] | None, start_time: object) -> FrameClock | None:
    if stream is None:
        return None
    numerator, _, denominator = str(stream.get("time_base") or "").partition("/")
    if not numerator.isdecimal() or not denominator.isdecimal():
        return None
    if int(numerator) <= 0 or int(denominator) <= 0:
        return None
    start = microseconds_of(str(start_time)) if start_time is not None else None
    return FrameClock(int(numerator), int(denominator), start or 0)


@dataclass(frozen=True, slots=True)
class RawFrames:
    moments: tuple[Moment, ...]
    filters: str
    pixel_format: str
    frame_bytes: int
    size: tuple[int, int] | None = None
    least_side: int = 0
    cut_in: tuple[int, int] | None = None


@dataclass(frozen=True, slots=True)
class FrameFiles:
    moments: tuple[Moment, ...]
    filters: str
    suffix: str
    output: tuple[str, ...]
    shown: bool = False


FrameRequest = RawFrames | FrameFiles


def microseconds_of(text: str) -> int | None:
    negative = text.startswith("-")
    whole, _, fraction = (text[1:] if negative else text).partition(".")
    if not whole.isdecimal() or (fraction and not fraction.isdecimal()):
        return None
    value = int(whole) * 1_000_000 + int((fraction + "000000")[:6])
    return -value if negative else value


Pixels = bytes | memoryview

_RawKey = tuple[Path, str, str]

STILL_SUFFIX = ".jpg"
STILL_LEVEL_FORMAT = "gray"


_FilesKey = tuple[Path, str, str, tuple[str, ...]]


@dataclass
class PreparedFrames:
    _raw: dict[_RawKey, dict[tuple[str, ...], Pixels | None]] = field(default_factory=dict)
    _files: dict[_FilesKey, dict[tuple[str, ...], Path | None]] = field(default_factory=dict)

    def put_raw(self, source: Path, request: RawFrames, frames: Sequence[Pixels | None]) -> None:
        held = self._raw.setdefault((source, request.filters, request.pixel_format), {})
        for moment, frame in zip(request.moments, frames, strict=True):
            held[moment.seek] = frame

    def put_files(self, source: Path, request: FrameFiles, files: Sequence[Path | None]) -> None:
        held = self._files.setdefault(
            (source, request.filters, request.suffix, tuple(request.output)), {}
        )
        for moment, made in zip(request.moments, files, strict=True):
            held[moment.seek] = made

    def raw(
        self, source: Path, moments: Sequence[Moment], *, filters: str, pixel_format: str
    ) -> list[Pixels | None] | None:
        held = self._raw.get((source, filters, pixel_format))
        if held is None or any(moment.seek not in held for moment in moments):
            return None
        return [held[moment.seek] for moment in moments]

    def files(
        self,
        source: Path,
        moments: Sequence[Moment],
        *,
        filters: str,
        suffix: str,
        output: Sequence[str],
    ) -> list[Path | None] | None:
        held = self._files.get((source, filters, suffix, tuple(output)))
        if held is None or any(moment.seek not in held for moment in moments):
            return None
        return [held.pop(moment.seek) for moment in moments]

    def stills(
        self,
        source: Path,
        moments: Sequence[Moment],
        *,
        still_filters: str,
        still_output: Sequence[str],
        level_filters: str,
    ) -> list[tuple[Path | None, Pixels | None]] | None:
        levels = self.raw(source, moments, filters=level_filters, pixel_format=STILL_LEVEL_FORMAT)
        cut = FrameFiles(
            moments=tuple(moments),
            filters=still_filters,
            suffix=STILL_SUFFIX,
            output=tuple(still_output),
        )
        if levels is None or not self.holds(source, cut):
            return None
        files = self.files(
            source, moments, filters=still_filters, suffix=STILL_SUFFIX, output=still_output
        )
        return None if files is None else list(zip(files, levels, strict=True))

    @property
    def count(self) -> int:
        return sum(len(one) for one in self._raw.values()) + sum(
            len(one) for one in self._files.values()
        )

    def holds(self, source: Path, request: FrameRequest) -> bool:
        if isinstance(request, RawFrames):
            held: dict[tuple[str, ...], Any] | None = self._raw.get(
                (source, request.filters, request.pixel_format)
            )
        else:
            held = self._files.get((source, request.filters, request.suffix, tuple(request.output)))
        return held is not None and all(moment.seek in held for moment in request.moments)

    def merged(self, other: PreparedFrames) -> PreparedFrames:
        both = PreparedFrames()
        for mine in (self, other):
            for raw_key, frames in mine._raw.items():
                both._raw.setdefault(raw_key, {}).update(frames)
            for files_key, files in mine._files.items():
                both._files.setdefault(files_key, {}).update(files)
        return both


class ReadShape(StrEnum):
    SEEK = "seek"
    DECODE_ONCE = "decode_once"


@dataclass(frozen=True, slots=True)
class StorageRead:
    megabytes_per_second: float
    seek_seconds: float


@dataclass(frozen=True, slots=True)
class ReadRates:
    decode_fps: float
    seek_seconds: float
    storage: StorageRead | None = None


REFERENCE_PIXELS = 1280 * 720


FRAMES_PER_SEEK: dict[str, int] = {
    "h264": 50,
    "hevc": 115,
    "vp9": 200,
    "av1": 160,
    "vp8": 35,
    "prores": 27,
}


FRAMES_PER_SEEK_UNKNOWN = FRAMES_PER_SEEK["h264"]


def frames_per_seek(codec: str | None) -> int:
    return FRAMES_PER_SEEK.get(codec or "", FRAMES_PER_SEEK_UNKNOWN)


def choose_read_shape(
    *,
    moments: int,
    duration_seconds: float,
    fps: float,
    width: int,
    height: int,
    size_bytes: int,
    codec: str | None = None,
    rates: ReadRates | None,
) -> ReadShape:
    if moments <= 0 or duration_seconds <= 0:
        return ReadShape.SEEK
    frames = duration_seconds * (fps if fps > 0 else 30.0)
    if rates is None or rates.decode_fps <= 0 or rates.seek_seconds <= 0:
        seeking = float(moments * frames_per_seek(codec))
        return ReadShape.DECODE_ONCE if frames < seeking else ReadShape.SEEK
    scale = max(1.0, (width * height) / REFERENCE_PIXELS) if width and height else 1.0
    decoding = frames * scale / rates.decode_fps
    codec_share = frames_per_seek(codec) / FRAMES_PER_SEEK["h264"]
    seeking = moments * rates.seek_seconds * scale * codec_share
    if rates.storage is not None:
        seeking += moments * rates.storage.seek_seconds
        if rates.storage.megabytes_per_second > 0:
            decoding = max(decoding, size_bytes / 1_000_000 / rates.storage.megabytes_per_second)
    return ReadShape.DECODE_ONCE if decoding < seeking else ReadShape.SEEK


@dataclass(frozen=True, slots=True)
class FileFacts:
    asset_id: str
    path: Path
    media_type: str
    duration_ms: int
    width: int
    height: int
    fps: float
    size_bytes: int
    video_duration_ms: int | None = None
    vcodec: str | None = None
    duration_seconds: float | None = None
    again: bool = False


def seconds(milliseconds: int) -> str:
    return f"{milliseconds / 1000:.3f}"


def select_expression(moment: Moment, clock: FrameClock) -> str | None:
    if moment.seek == ():
        return "eq(n\\,0)"
    if len(moment.seek) != 2 or moment.seek[0] != "-ss":
        return None
    microseconds = microseconds_of(moment.seek[1])
    if microseconds is None:
        return None
    tick = clock.at(microseconds)
    return f"gte(pts\\,{tick})*(isnan(prev_pts)+lt(prev_pts\\,{tick}))"


def _selectable(moment: Moment) -> bool:
    if moment.seek == ():
        return True
    return (
        len(moment.seek) == 2
        and moment.seek[0] == "-ss"
        and microseconds_of(moment.seek[1]) is not None
    )


def _output_of(workspace: Path, r: int, m: int, request: FrameRequest) -> Path:
    suffix = request.suffix if isinstance(request, FrameFiles) else ".raw"
    return workspace / f"{r:02d}-{m:04d}{suffix}"
