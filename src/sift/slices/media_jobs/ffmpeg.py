# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sift.kernel import media
from sift.kernel.config import Settings
from sift.kernel.log import get_logger
from sift.kernel.long_paths import real_path, tool_path
from sift.kernel.media import (
    Encoder,
    FFmpegError,
    background_flags,
    background_threads,
    choose_encoder,
    render_node,
    seconds,
)
from sift.kernel.media import (
    run as _run,
)
from sift.kernel.media import (
    run_json as _run_json,
)
from sift.kernel.media_shape import shape_of
from sift.kernel.numbers import as_int
from sift.kernel.places import strip_places
from sift.kernel.sampling import Piece
from sift.kernel.subprocess import Priority
from sift.slices.media_jobs import tuning

log = get_logger(__name__)

__all__ = [
    "Encoder",
    "FFmpegError",
    "Probed",
    "all_frames_args",
    "all_tiles_args",
    "choose_encoder",
    "frame_args",
    "parse_probe",
    "preview_args",
    "probe_args",
    "probe_body",
    "probe_tool",
    "read_kept_probe",
    "render_node",
    "run",
    "run_json",
    "sprite_grid",
    "still_and_frame_args",
    "still_args",
    "strip_places",
    "thumbnail_args",
    "tile_args",
]


@dataclass(frozen=True, slots=True)
class Probed:
    width: int | None
    height: int | None
    duration_ms: int | None
    fps: float | None
    vcodec: str | None
    acodec: str | None

    color_transfer: str | None = None

    bit_depth: int | None = None

    audio_channels: int | None = None

    audio_sample_rate: int | None = None

    video_duration_ms: int | None = None

    duration_seconds: float | None = None

    picture_stream: int = 0


def probe_args(path: Path, *, settings: Settings, still: bool = False) -> list[str]:
    # quirk: ffprobe gives a still's Exif turn on its first frame only
    return [
        settings.ffprobe_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-print_format",
        "json",
        "-show_streams",
        "-show_format",
        *(("-show_frames", "-read_intervals", "%+#1") if still else ()),
        tool_path(real_path(path)),
    ]


def parse_probe(payload: dict[str, Any]) -> Probed:
    streams = payload.get("streams")
    streams = [s for s in streams if isinstance(s, dict)] if isinstance(streams, list) else []
    video = media.the_moving_picture(streams)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = payload.get("format")
    container = fmt if isinstance(fmt, dict) else {}

    shape = shape_of(video, container, _first_frame_of(payload, video)) if video else None
    width = _int(video.get("width")) if video else None
    height = _int(video.get("height")) if video else None
    if shape is not None:
        width, height = shape.shown

    picture = _duration_seconds(video.get("duration")) if video else None
    seconds = _duration_seconds(container.get("duration"))
    if seconds is None:
        seconds = picture

    return Probed(
        width=width,
        height=height,
        duration_ms=None if seconds is None else round(seconds * 1000),
        fps=_frame_rate(video) if video else None,
        vcodec=video.get("codec_name") if video else None,
        acodec=audio.get("codec_name") if audio else None,
        bit_depth=_bit_depth(video) if video else None,
        color_transfer=_transfer(video) if video else None,
        audio_channels=_int(audio.get("channels")) if audio else None,
        audio_sample_rate=_int(audio.get("sample_rate")) if audio else None,
        video_duration_ms=None if picture is None else round(picture * 1000),
        duration_seconds=seconds,
        picture_stream=media.position_among_pictures(streams, video),
    )


def probe_body(payload: dict[str, Any]) -> bytes:
    text = json.dumps(strip_places(payload), sort_keys=True, separators=(",", ":"))
    return zlib.compress(text.encode("utf-8"))


def read_kept_probe(body: bytes) -> dict[str, Any]:
    try:
        text = zlib.decompress(body)
    except zlib.error as exc:
        raise ValueError(f"a kept reading that does not decompress: {exc}") from exc
    loaded = json.loads(text.decode("utf-8"))
    return loaded if isinstance(loaded, dict) else {}


_TOOL_VERSIONS: dict[str, str] = {}


async def probe_tool(*, settings: Settings) -> str:
    cached = _TOOL_VERSIONS.get(settings.ffprobe_path)
    if cached is not None:
        return cached
    try:
        said = await run([settings.ffprobe_path, "-version"], capture=True)
    except (FFmpegError, OSError) as error:
        log.info("probe.tool_unknown", reason=str(error))
        said = b""
    line = said.decode("utf-8", "replace").strip().splitlines()
    version = line[0].strip() if line else ""
    _TOOL_VERSIONS[settings.ffprobe_path] = version
    return version


def _first_frame_of(payload: dict[str, Any], video: dict[str, Any]) -> dict[str, Any] | None:
    frames = payload.get("frames")
    if not isinstance(frames, list):
        return None
    for frame in frames:
        if isinstance(frame, dict) and frame.get("stream_index") == video.get("index"):
            return frame
    return None


def _transfer(video: dict[str, Any]) -> str | None:
    value = video.get("color_transfer")
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip().lower()


def _bit_depth(video: dict[str, Any]) -> int | None:
    stated = _int(video.get("bits_per_raw_sample"))
    if stated and 1 <= stated <= 64:
        return stated

    pixels = video.get("pix_fmt")
    if not isinstance(pixels, str) or not pixels:
        return None
    digits = "".join(ch for ch in pixels if ch.isdecimal())
    for known in ("400", "410", "411", "420", "422", "440", "444"):
        if digits.startswith(known):
            rest = digits[len(known) :]
            if not rest:
                return 8
            depth = as_int(rest)
            return depth if depth is not None and 1 <= depth <= 64 else None
    return 8 if digits == "" else None


def _frame_rate(video: dict[str, Any]) -> float | None:
    for key in ("avg_frame_rate", "r_frame_rate"):
        raw = video.get(key)
        if not isinstance(raw, str) or "/" not in raw:
            continue
        numerator, _, denominator = raw.partition("/")
        try:
            top, bottom = float(numerator), float(denominator)
        except (TypeError, ValueError):
            continue
        if top > 0 and bottom > 0:
            return top / bottom
    return None


def _duration_seconds(raw: object) -> float | None:
    if not isinstance(raw, str | int | float):
        return None
    try:
        seconds = float(raw)
    except (TypeError, ValueError):
        return None
    return seconds if seconds > 0 else None


def _int(raw: object) -> int | None:
    if not isinstance(raw, str | int | float):
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _seek(timestamp_ms: int) -> list[str]:
    # quirk: ffmpeg given -ss 0 before a still throws away its only frame
    return [] if timestamp_ms <= 0 else ["-ss", seconds(timestamp_ms)]


def frame_args(
    path: Path,
    timestamp_ms: int,
    *,
    size: int,
    settings: Settings,
) -> list[str]:
    return media.raw_frame_args(
        path,
        hash_frame_moment(timestamp_ms),
        filters=hash_frame_filter(size),
        pixel_format=HASH_PIXEL_FORMAT,
        settings=settings,
    )


HASH_PIXEL_FORMAT = "gray"


def hash_frame_moment(timestamp_ms: int) -> media.Moment:
    return media.Moment(seek=tuple(_seek(timestamp_ms)))


def hash_frame_filter(size: int) -> str:
    return f"scale={size}:{size}:flags=bilinear"


def stash_box_still_args(
    path: Path,
    at_seconds: float,
    *,
    width: int,
    settings: Settings,
) -> list[str]:
    return [
        settings.ffmpeg_path,
        *background_flags(settings),
        *stash_box_moment(at_seconds).seek,
        "-i",
        tool_path(path),
        "-frames:v",
        "1",
        "-vf",
        stash_box_filter(width),
        *STASH_BOX_OUTPUT,
        "-f",
        "rawvideo",
        "pipe:1",
    ]


STASH_BOX_OUTPUT: tuple[str, ...] = ("-c:v", "bmp")


def stash_box_moment(at_seconds: float) -> media.Moment:
    return media.Moment(seek=("-ss", stash_box_seconds(at_seconds)))


def stash_box_filter(width: int) -> str:
    return f"scale={width}:-2"


def stash_box_seconds(value: float) -> str:
    if value == int(value):
        return str(int(value))
    return repr(value)


def all_frames_args(path: Path, *, size: int, settings: Settings, stream: int = 0) -> list[str]:
    return [
        settings.ffmpeg_path,
        *background_flags(settings),
        "-i",
        tool_path(path),
        *(("-map", f"0:v:{stream}") if stream else ()),
        "-vf",
        f"scale={size}:{size}:flags=bilinear",
        "-pix_fmt",
        "gray",
        "-f",
        "rawvideo",
        "pipe:1",
    ]


def still_args(
    source: Path,
    destination: Path,
    *,
    timestamp_ms: int,
    height: int | None = None,
    width: int | None = None,
    quality: int,
    square: str = "",
    settings: Settings,
) -> list[str]:
    return [
        settings.ffmpeg_path,
        *background_flags(settings),
        *_seek(timestamp_ms),
        "-i",
        tool_path(source),
        "-frames:v",
        "1",
        "-vf",
        square + still_filter(height=height, width=width),
        *still_output(quality),
        tool_path(destination),
    ]


def still_filter(*, height: int | None = None, width: int | None = None) -> str:
    if (height is None) == (width is None):
        raise ValueError("a still is sized by height or by width, not both and not neither")
    return f"scale=-2:min({height}\\,ih)" if height else f"scale=min({width}\\,iw):-2"


def still_output(quality: int) -> tuple[str, ...]:
    return ("-q:v", str(quality))


def all_tiles_args(
    source: Path,
    pattern: Path,
    *,
    width: int,
    quality: int,
    settings: Settings,
) -> list[str]:
    return [
        settings.ffmpeg_path,
        *background_flags(settings),
        "-i",
        tool_path(source),
        "-vf",
        f"scale=min({width}\\,iw):-2",
        "-q:v",
        str(quality),
        tool_path(pattern),
    ]


def thumbnail_args(
    source: Path,
    destination: Path,
    *,
    timestamp_ms: int,
    square: str = "",
    settings: Settings,
) -> list[str]:
    return still_args(
        source,
        destination,
        timestamp_ms=timestamp_ms,
        height=tuning.THUMBNAIL_HEIGHT,
        quality=tuning.THUMBNAIL_QUALITY,
        square=square,
        settings=settings,
    )


def still_and_frame_args(
    source: Path,
    destination: Path,
    *,
    frame: Path,
    frame_filters: str,
    pixel_format: str,
    settings: Settings,
) -> list[str]:
    tile = thumbnail_args(source, destination, timestamp_ms=0, settings=settings)
    at = tile.index("-frames:v")
    raw = ["-frames:v", "1", "-vf", frame_filters, "-pix_fmt", pixel_format, "-f", "rawvideo"]
    return [*tile[:at], *raw, str(frame), *tile[at:]]


def preview_args(
    source: Path,
    destination: Path,
    *,
    pieces: Sequence[Piece],
    encoder: Encoder,
    device: str | None = None,
    decode: Sequence[str] = (),
    stream: int = 0,
    square: str = "",
    settings: Settings,
) -> list[str]:
    # quirk: An animated AVIF's first video stream is its cover picture, not the moving one
    if not pieces:
        raise ValueError("a preview needs at least one moment to be cut from")
    if stream < 0:
        raise ValueError("a video stream is counted from zero")
    picked = f"v:{stream}" if stream else "v"
    hardware, video = _preview_encoder(encoder, device)
    graph, last = _preview_graph(pieces, picked, _preview_shape(encoder, square), encoder)

    return [
        settings.ffmpeg_path,
        *background_flags(settings),
        *hardware,
        *_preview_inputs(source, pieces, decode),
        "-filter_complex",
        graph,
        "-map",
        last,
        "-an",
        *video,
        "-threads",
        str(background_threads(settings)),
        "-movflags",
        "+faststart",
        tool_path(destination),
    ]


def _preview_shape(encoder: Encoder, square: str = "") -> str:
    height = f"trunc(min({tuning.PREVIEW_HEIGHT}\\,ih)/2)*2"

    pixels_stage = "" if encoder is Encoder.VAAPI else ",format=yuv420p"
    # quirk: ffmpeg's concat filter refuses inputs whose pixel aspects differ
    return f"fps={tuning.PREVIEW_FPS},{square}scale=-2:{height},setsar=1{pixels_stage}"


def _preview_encoder(encoder: Encoder, device: str | None) -> tuple[list[str], list[str]]:
    hardware: list[str] = []
    video: list[str] = ["-c:v", encoder.value]

    if encoder is Encoder.CPU:
        video += ["-preset", "veryfast", "-crf", str(tuning.PREVIEW_CRF)]
    elif encoder is Encoder.NVENC:
        video += ["-preset", "p4", "-rc", "vbr", "-cq", str(tuning.PREVIEW_CRF)]
    elif encoder is Encoder.QSV:
        video += ["-global_quality", str(tuning.PREVIEW_CRF)]
    else:
        if not device:
            raise ValueError("VAAPI needs a render node, and none was given")
        hardware = ["-vaapi_device", device]
        video += ["-qp", str(tuning.PREVIEW_CRF)]
    return hardware, video


def _preview_inputs(source: Path, pieces: Sequence[Piece], decode: Sequence[str]) -> list[str]:
    inputs: list[str] = []
    for piece in pieces:
        inputs += [
            *decode,
            *_seek(piece.start_ms),
            "-t",
            seconds(piece.length_ms),
            "-i",
            tool_path(source),
        ]
    return inputs


def _preview_graph(
    pieces: Sequence[Piece], picked: str, shaped: str, encoder: Encoder
) -> tuple[str, str]:
    graph = ";".join(f"[{n}:{picked}]{shaped}[p{n}]" for n in range(len(pieces)))
    joined = "".join(f"[p{n}]" for n in range(len(pieces)))
    if len(pieces) > 1:
        graph += f";{joined}concat=n={len(pieces)}:v=1:a=0[cut]"
        last = "[cut]"
    else:
        last = joined

    if encoder is Encoder.VAAPI:
        graph += f";{last}format=nv12,hwupload[out]"
        last = "[out]"
    return graph, last


def tile_args(
    pattern: str,
    destination: Path,
    *,
    columns: int,
    rows: int,
    settings: Settings,
) -> list[str]:
    return [
        settings.ffmpeg_path,
        *background_flags(settings),
        "-start_number",
        "0",
        "-i",
        pattern,
        "-vf",
        f"tile={columns}x{rows}",
        "-frames:v",
        "1",
        "-q:v",
        str(tuning.SPRITE_QUALITY),
        tool_path(destination),
    ]


def sprite_grid(frame_count: int) -> tuple[int, int]:
    columns = min(frame_count, tuning.SPRITE_COLUMNS)
    rows = -(-frame_count // columns) if columns else 0
    return columns, rows


async def run(argv: list[str], *, capture: bool = False, reads: Path | None = None) -> bytes:
    return await _run(
        argv,
        time_limit=tuning.SUBPROCESS_TIMEOUT_SECONDS,
        capture=capture,
        priority=Priority.BACKGROUND,
        reads=reads,
    )


async def run_json(argv: list[str], *, reads: Path | None = None) -> dict[str, Any]:
    return await _run_json(
        argv,
        time_limit=tuning.SUBPROCESS_TIMEOUT_SECONDS,
        priority=Priority.BACKGROUND,
        reads=reads,
    )


def remux_args(source: Path, destination: Path, *, settings: Settings) -> list[str]:
    return [
        settings.ffmpeg_path,
        *background_flags(settings),
        "-i",
        tool_path(source),
        "-map",
        "0",
        "-c",
        "copy",
        "-movflags",
        "+faststart",
        tool_path(destination),
    ]
