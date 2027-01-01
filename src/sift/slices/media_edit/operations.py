# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from sift.kernel.config import Settings
from sift.kernel.ingress import ALLOWED_MEDIA, Kind
from sift.kernel.long_paths import tool_path
from sift.kernel.media import background_flags, background_threads, seconds
from sift.slices.media_edit.tuning import (
    AVIF_CRF,
    AVIF_SPEED_PRESET,
    GIF_FPS,
    GIF_SHORT_EDGE,
    WEBP_QUALITY,
)

__all__ = [
    "GIF_FORMATS",
    "MOVING_FORMATS",
    "QUARTER_TURNS",
    "SEVERAL",
    "STILL_FORMATS",
    "Operation",
    "Turn",
    "crop_filter",
    "cut_args",
    "gif_args",
    "moving_format_for",
    "resize_filter",
    "scale_filter",
    "still_args",
    "still_format_for",
    "turn_filter",
]


class Operation(StrEnum):
    """The verbs the provenance row records. Trim and clip are one cut; gif changes the format."""

    CROP = "crop"
    RESIZE = "resize"
    ROTATE = "rotate"
    TRIM = "trim"
    CLIP = "clip"
    GIF = "gif"


ON_STILLS = frozenset({Operation.CROP, Operation.RESIZE, Operation.ROTATE})
ON_MOVING = frozenset({Operation.TRIM, Operation.CLIP, Operation.GIF})


class Turn(StrEnum):
    """Which way round the picture goes: quarter turns, and the two mirrors."""

    RIGHT = "right"
    LEFT = "left"
    HALF = "half"
    MIRROR = "mirror"
    FLIP = "flip"


_TURN_FILTER = {
    Turn.RIGHT: "transpose=1",
    Turn.LEFT: "transpose=2",
    Turn.HALF: "transpose=2,transpose=2",
    Turn.MIRROR: "hflip",
    Turn.FLIP: "vflip",
}

QUARTER_TURNS = frozenset({Turn.RIGHT, Turn.LEFT})


@dataclass(frozen=True, slots=True)
class StillFormat:
    extension: str
    args: tuple[str, ...]
    lossy: bool


# quirk: ffmpeg's image muxer takes the output name as a numbered pattern unless told -update 1
_IMAGE_FILE = ("-f", "image2", "-update", "1")

_JPEG = StillFormat(extension="jpg", args=("-c:v", "mjpeg", "-q:v", "2", *_IMAGE_FILE), lossy=True)
_PNG = StillFormat(extension="png", args=("-c:v", "png", *_IMAGE_FILE), lossy=False)
_WEBP = StillFormat(
    extension="webp", args=("-c:v", "libwebp", "-quality", "90", "-f", "webp"), lossy=True
)
_AVIF = StillFormat(
    extension="avif",
    args=(
        "-c:v",
        "libaom-av1",
        "-still-picture",
        "1",
        "-cpu-used",
        "6",
        "-crf",
        "30",
        "-f",
        "avif",
    ),
    lossy=True,
)

# quirk: ffmpeg as it ships here cannot write HEIF
STILL_FORMATS: dict[str, StillFormat] = {
    "jpeg": _JPEG,
    "png": _PNG,
    "webp": _WEBP,
    "heic": _JPEG,
    "avif": _AVIF,
}


@dataclass(frozen=True, slots=True)
class MovingFormat:
    extension: str
    muxer: str
    faststart: bool
    exact_video: tuple[str, ...]
    exact_audio: tuple[str, ...]


_EXACT_H264 = ("-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p")

_EXACT_AAC = ("-c:a", "aac", "-b:a", "160k")
_EXACT_OPUS = ("-c:a", "libopus", "-b:a", "160k")

_EXACT_VP9 = (
    "-c:v",
    "libvpx-vp9",
    "-b:v",
    "0",
    "-crf",
    "24",
    "-cpu-used",
    "4",
    "-row-mt",
    "1",
    "-pix_fmt",
    "yuv420p",
)

MOVING_FORMATS: dict[str, MovingFormat] = {
    "mp4": MovingFormat(
        extension="mp4",
        muxer="mp4",
        faststart=True,
        exact_video=_EXACT_H264,
        exact_audio=_EXACT_AAC,
    ),
    "mov": MovingFormat(
        extension="mov",
        muxer="mov",
        faststart=True,
        exact_video=_EXACT_H264,
        exact_audio=_EXACT_AAC,
    ),
    "mkv": MovingFormat(
        extension="mkv",
        muxer="matroska",
        faststart=False,
        exact_video=_EXACT_H264,
        exact_audio=_EXACT_AAC,
    ),
    "webm": MovingFormat(
        extension="webm",
        muxer="webm",
        faststart=False,
        exact_video=_EXACT_VP9,
        exact_audio=_EXACT_OPUS,
    ),
}


def _by_mime(kind: Kind) -> dict[str, str]:
    return {media.mime: media.name for media in ALLOWED_MEDIA if media.kind is kind}


_STILL_NAME_BY_MIME = _by_mime(Kind.IMAGE)
_MOVING_NAME_BY_MIME = _by_mime(Kind.VIDEO)


def _check_every_format_has_somewhere_to_go() -> None:
    missing = (set(_STILL_NAME_BY_MIME.values()) - STILL_FORMATS.keys()) | (
        set(_MOVING_NAME_BY_MIME.values()) - MOVING_FORMATS.keys()
    )
    if missing:
        raise RuntimeError(f"the editor has nowhere to save: {', '.join(sorted(missing))}")


_check_every_format_has_somewhere_to_go()


def still_format_for(mime: str | None) -> StillFormat | None:
    name = _STILL_NAME_BY_MIME.get(mime or "")
    return STILL_FORMATS.get(name) if name else None


def moving_format_for(mime: str | None) -> MovingFormat | None:
    name = _MOVING_NAME_BY_MIME.get(mime or "")
    return MOVING_FORMATS.get(name) if name else None


def stamp(milliseconds: int) -> str:
    total = max(0, milliseconds) // 1000
    hours, rest = divmod(total, 3600)
    minutes, second = divmod(rest, 60)
    parts = [
        f"{value}{unit}" for value, unit in ((hours, "h"), (minutes, "m"), (second, "s")) if value
    ]
    return "".join(parts) or "0s"


def suffix(
    operation: Operation,
    *,
    turn: Turn | None = None,
    width: int | None = None,
    height: int | None = None,
    start_ms: int | None = None,
    gif_format: str | None = None,
) -> str:
    if operation is Operation.CROP:
        return f"-cropped-{width}x{height}"
    if operation is Operation.RESIZE:
        return f"-{width}px"
    if operation is Operation.ROTATE:
        return _TURN_SUFFIX[turn] if turn else "-rotated"
    if operation is Operation.TRIM:
        return "-trimmed"
    if operation is Operation.GIF:
        if gif_format is None:
            raise ValueError("a GIF is named after the format it is written in")
        return f"-{gif_format}-from-{stamp(start_ms or 0)}"
    return f"-from-{stamp(start_ms or 0)}"


_TURN_SUFFIX = {
    Turn.RIGHT: "-rotated-right",
    Turn.LEFT: "-rotated-left",
    Turn.HALF: "-rotated-180",
    Turn.MIRROR: "-mirrored",
    Turn.FLIP: "-flipped",
}

SEVERAL = "-edited"


def output_filename(source_name: str | None, *, suffix_text: str, extension: str) -> str:
    stem = (source_name or "file").rsplit(".", 1)[0] or "file"
    return f"{stem}{suffix_text}.{extension}"


def still_args(
    source: Path,
    destination: Path,
    *,
    filters: Sequence[str],
    fmt: StillFormat,
    settings: Settings,
) -> list[str]:
    return [
        settings.ffmpeg_path,
        *background_flags(settings),
        "-noautorotate",
        "-i",
        tool_path(source),
        "-map",
        "0:v:0",
        "-an",
        "-vf",
        # quirk: ffmpeg refuses an empty -vf as a parse error
        ",".join(filters) or "null",
        "-frames:v",
        "1",
        *fmt.args,
        tool_path(destination),
    ]


def snap_to_even(left: int, top: int, width: int, height: int) -> tuple[int, int, int, int]:
    return left - left % 2, top - top % 2, width - width % 2, height - height % 2


def crop_filter(*, left: int, top: int, width: int, height: int) -> str:
    return f"crop={width}:{height}:{left}:{top}"


def resize_filter(*, width: int) -> str:
    return f"scale={width}:-1"


def turn_filter(turn: Turn) -> str:
    return _TURN_FILTER[turn]


def cut_args(
    source: Path,
    destination: Path,
    *,
    start_ms: int,
    duration_ms: int,
    fmt: MovingFormat,
    settings: Settings,
    exact: bool = False,
) -> list[str]:
    streams: tuple[str, ...] = (
        (*fmt.exact_video, *fmt.exact_audio, "-shortest")
        if exact
        # quirk: ffmpeg with make_zero on a re-encode stretches the result to more than twice its length
        else ("-c:v", "copy", "-c:a", "copy", "-avoid_negative_ts", "make_zero")
    )
    return [
        settings.ffmpeg_path,
        *background_flags(settings),
        *(["-ss", seconds(start_ms)] if start_ms > 0 else []),
        "-i",
        tool_path(source),
        "-t",
        seconds(duration_ms),
        "-map",
        "0:v:0",
        "-map",
        "0:a?",
        *streams,
        *(["-threads", str(background_threads(settings))] if exact else []),
        *(["-movflags", "+faststart"] if fmt.faststart else []),
        "-f",
        fmt.muxer,
        tool_path(destination),
    ]


@dataclass(frozen=True, slots=True)
class GifFormat:
    extension: str
    muxer: str
    codec: tuple[str, ...]


_GIF_GRAPH = (
    "[0:v]fps={fps},{square}{scale}:flags=lanczos,split[a][b];"
    "[a]palettegen=stats_mode=full[p];[b][p]paletteuse=dither=sierra2_4a[out]"
)

GIF_FORMATS: dict[str, GifFormat] = {
    "gif": GifFormat(extension="gif", muxer="gif", codec=()),
    "webp": GifFormat(
        extension="webp",
        muxer="webp",
        codec=(
            "-c:v",
            "libwebp",
            "-lossless",
            "0",
            "-q:v",
            str(WEBP_QUALITY),
            "-preset",
            "picture",
        ),
    ),
    "avif": GifFormat(
        extension="avif",
        muxer="avif",
        codec=(
            "-c:v",
            "libsvtav1",
            "-crf",
            str(AVIF_CRF),
            "-preset",
            str(AVIF_SPEED_PRESET),
            "-pix_fmt",
            "yuv420p",
        ),
    ),
}


def scale_filter(short_edge: int, *, landscape: bool) -> str:
    return f"scale=-2:{short_edge}" if landscape else f"scale={short_edge}:-2"


def gif_args(
    source: Path,
    destination: Path,
    *,
    start_ms: int,
    duration_ms: int,
    fmt: GifFormat,
    landscape: bool,
    square: str = "",
    settings: Settings,
) -> list[str]:
    scale = scale_filter(GIF_SHORT_EDGE, landscape=landscape)
    picture: list[str] = (
        [
            "-filter_complex",
            _GIF_GRAPH.format(fps=GIF_FPS, square=square, scale=scale),
            "-map",
            "[out]",
        ]
        if not fmt.codec
        else ["-vf", f"fps={GIF_FPS},{square}{scale}:flags=lanczos", *fmt.codec]
    )
    return [
        settings.ffmpeg_path,
        *background_flags(settings),
        *(["-ss", seconds(start_ms)] if start_ms > 0 else []),
        "-i",
        tool_path(source),
        "-t",
        seconds(duration_ms),
        "-an",
        *picture,
        "-loop",
        "0",
        "-threads",
        str(background_threads(settings)),
        "-f",
        fmt.muxer,
        tool_path(destination),
    ]
