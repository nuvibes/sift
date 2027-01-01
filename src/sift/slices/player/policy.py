# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import NamedTuple

from sift.kernel.content import Asset
from sift.kernel.content.view_rule import counts_as_a_view as counts_as_a_view
from sift.kernel.content.view_rule import watch_needed as watch_needed
from sift.kernel.ingress import ALLOWED_MEDIA, Kind
from sift.kernel.log import get_logger
from sift.slices.player import tuning

log = get_logger(__name__)

VIDEO_CONTAINERS = frozenset({"mp4", "mov", "mkv", "webm"})

CONTAINER_NAMES: dict[str, str] = {
    "mp4": "MP4",
    "mov": "QuickTime",
    "mkv": "Matroska",
    "webm": "WebM",
}


class Copy(StrEnum):
    REPACKAGED = "repackaged"

    REPAIRED = "repaired"


class Route(StrEnum):
    DIRECT = "direct"

    REMUX = "remux"

    TRANSCODE = "transcode"

    UNREAD = "unread"


@dataclass(frozen=True, slots=True)
class ClientCapabilities:
    video_codecs: frozenset[str]
    audio_codecs: frozenset[str]
    containers: frozenset[str]
    video_codecs_10bit: frozenset[str] = frozenset()

    def plays(self, vcodec: str, bit_depth: int | None) -> bool:
        if not vcodec or vcodec not in self.video_codecs:
            return False
        if bit_depth is not None and bit_depth > 8:
            return vcodec in self.video_codecs_10bit
        return True

    @classmethod
    def nothing(cls) -> ClientCapabilities:
        return cls(
            video_codecs=frozenset(),
            audio_codecs=frozenset(),
            containers=frozenset(),
            video_codecs_10bit=frozenset(),
        )


@dataclass(frozen=True, slots=True)
class Plan:
    route: Route
    reason: str

    scale_height: int | None = None

    projected_realtime: float | None = None

    streamable: bool = True


PIXELS_PER_SECOND_PER_CORE = 110_000_000

_DECODE_COST_RELATIVE_TO_ENCODE = 0.5

_DECODE_COST: dict[str, float] = {
    "av1": 1.6,
    "hevc": 1.2,
}

_ASSUMED_FPS = 30.0


def projected_realtime(
    *,
    width: int | None,
    height: int | None,
    fps: float | None,
    vcodec: str | None,
    cpu_count: int,
    scale_height: int | None = None,
    encoder_rate: float | None = None,
) -> float | None:
    if not width or not height or width <= 0 or height <= 0:
        return None

    rate = fps if fps and fps > 0 else _ASSUMED_FPS

    decoded_pixels = width * height * rate
    encoded_pixels = decoded_pixels
    if scale_height is not None and scale_height < height:
        encoded_pixels = decoded_pixels * (scale_height / height) ** 2

    decode = decoded_pixels * _DECODE_COST_RELATIVE_TO_ENCODE * _decode_multiplier(vcodec)
    processor = PIXELS_PER_SECOND_PER_CORE * max(1, cpu_count)

    if encoder_rate is None or encoder_rate <= 0:
        return processor / (decode + encoded_pixels)

    return min(processor / decode, encoder_rate / encoded_pixels)


def decode_seconds(
    *,
    width: int | None,
    height: int | None,
    fps: float | None,
    vcodec: str | None,
    cpu_count: int,
    video_seconds: float,
) -> float | None:
    if not width or not height or width <= 0 or height <= 0:
        return None
    rate = fps if fps and fps > 0 else _ASSUMED_FPS
    cost = width * height * rate * _DECODE_COST_RELATIVE_TO_ENCODE * _decode_multiplier(vcodec)
    budget = PIXELS_PER_SECOND_PER_CORE * max(1, cpu_count)
    return video_seconds * cost / budget


def _decode_multiplier(vcodec: str | None) -> float:
    return _DECODE_COST.get((vcodec or "").lower(), 1.0)


class Rung(NamedTuple):
    short: int
    height: int


def rungs(source_width: int | None, source_height: int | None) -> tuple[Rung, ...]:
    if not source_height or source_height <= 0:
        return ()
    short = min(source_width, source_height) if source_width and source_width > 0 else source_height
    steps: list[Rung] = []
    for rung in tuning.LADDER_HEIGHTS:
        if rung >= short:
            continue
        height = rung if short == source_height else round(rung * source_height / short)
        # quirk: A video encoder refuses an odd width or height
        height -= height % 2
        if 0 < height < source_height:
            steps.append(Rung(short=rung, height=height))
    return tuple(steps)


_SIZE_NAMES: tuple[tuple[int, str], ...] = (
    (2160, "4K"),
    (1440, "1440p"),
    (1080, "1080p"),
    (720, "720p"),
    (480, "480p"),
    (360, "360p"),
)


def size_name(width: int | None, height: int | None) -> str | None:
    if not width or not height or width <= 0 or height <= 0:
        return None
    short = min(width, height)
    for floor, name in _SIZE_NAMES:
        if short >= floor:
            return name
    return f"{width} x {height}"


def scaled_width(source_width: int | None, source_height: int | None, height: int) -> int | None:
    if not source_width or not source_height or source_height <= 0:
        return None
    width = round(source_width * height / source_height)
    return max(2, width - (width % 2))


_H264_LEVELS: tuple[tuple[str, str, int, int], ...] = (
    ("3.0", "1e", 40_500, 1_620),
    ("3.1", "1f", 108_000, 3_600),
    ("3.2", "20", 216_000, 5_120),
    ("4.1", "29", 245_760, 8_192),
    ("4.2", "2a", 522_240, 8_704),
    ("5.0", "32", 589_824, 22_080),
    ("5.1", "33", 983_040, 36_864),
    ("5.2", "34", 2_073_600, 36_864),
    ("6.0", "3c", 4_177_920, 139_264),
    ("6.1", "3d", 8_355_840, 139_264),
    ("6.2", "3e", 16_711_680, 139_264),
)

_H264_HIGH_PROFILE = "6400"

_AAC_LC = "mp4a.40.2"


def h264_level(width: int | None, height: int | None, fps: float | None) -> tuple[str, str]:
    if not width or not height or width <= 0 or height <= 0:
        return _H264_LEVELS[-1][0], _H264_LEVELS[-1][1]

    blocks = -(-width // 16) * -(-height // 16)
    rate = fps if fps and fps > 0 else _ASSUMED_FPS
    per_second = blocks * rate

    for name, code, max_rate, max_frame in _H264_LEVELS:
        if per_second <= max_rate and blocks <= max_frame:
            return name, code
    return _H264_LEVELS[-1][0], _H264_LEVELS[-1][1]


def codec_string(width: int | None, height: int | None, fps: float | None) -> str:
    _, code = h264_level(width, height, fps)
    return f"avc1.{_H264_HIGH_PROFILE}{code},{_AAC_LC}"


REPAIRED_CONTAINER = "mp4"
REPAIRED_MIME = "video/mp4"


_COPY_REASON: dict[Copy, str] = {
    Copy.REPACKAGED: (
        "Your browser doesn't support this file type, so Sift is playing a transmuxed"
        " copy. The quality is the same as the original."
    ),
    Copy.REPAIRED: (
        "This is an optimized copy that plays smoothly when you skip. The quality is the"
        " same. The original file doesn't change."
    ),
}


def _copy_reason(copy: Copy, stored_container: str | None) -> str:
    if copy is not Copy.REPACKAGED or not stored_container:
        return _COPY_REASON[copy]
    container = stored_container.lower()
    named = CONTAINER_NAMES.get(container, container.upper())
    return (
        f"Your browser doesn't support this file type ({named}), so Sift is playing a"
        " transmuxed copy. The quality is the same as the original."
    )


def as_served(asset: Asset, *, repaired: bool) -> Asset:
    if not repaired:
        return asset
    return replace(asset, container=REPAIRED_CONTAINER, mime=REPAIRED_MIME)


def needs_repackaging(asset: Asset, client: ClientCapabilities) -> bool:
    if asset.media_type != "video":
        return False
    vcodec = (asset.vcodec or "").lower()
    acodec = (asset.acodec or "").lower()
    container = (asset.container or "").lower()
    video_ok = client.plays(vcodec, asset.bit_depth)
    audio_ok = not acodec or acodec in client.audio_codecs
    container_ok = bool(container) and container in client.containers
    return video_ok and audio_ok and not container_ok


def decide(
    asset: Asset,
    client: ClientCapabilities,
    *,
    max_height: int,
    cpu_count: int,
    requested_height: int | None = None,
    encoder_rate: float | None = None,
    copy: Copy | None = None,
    stored_container: str | None = None,
    fallback: bool = False,
) -> Plan:
    if requested_height is not None:
        return _requested_plan(
            asset, requested_height, cpu_count=cpu_count, encoder_rate=encoder_rate
        )

    container = (asset.container or "").lower()
    vcodec = (asset.vcodec or "").lower()
    acodec = (asset.acodec or "").lower()

    if asset.media_type != "video":
        return Plan(route=Route.DIRECT, reason="This isn't a video.")

    if asset.probed_at is None:
        return _unread_plan(asset, client)

    if fallback:
        return _transcode_plan(
            asset,
            vcodec=vcodec,
            max_height=max_height,
            cpu_count=cpu_count,
            encoder_rate=encoder_rate,
            refused=(FALLBACK_REFUSAL, ""),
        )

    video_ok = client.plays(vcodec, asset.bit_depth)
    audio_ok = not acodec or acodec in client.audio_codecs
    container_ok = bool(container) and container in client.containers

    if video_ok and audio_ok and container_ok:
        if copy is not None:
            return Plan(route=Route.REMUX, reason=_copy_reason(copy, stored_container))
        return Plan(route=Route.DIRECT, reason="Your browser can play this file as it is.")

    return _transcode_plan(
        asset,
        vcodec=vcodec,
        max_height=max_height,
        cpu_count=cpu_count,
        encoder_rate=encoder_rate,
        refused=_refusal(
            vcodec=vcodec,
            acodec=acodec,
            container=container,
            video_ok=video_ok,
            audio_ok=audio_ok,
            ten_bit=bool(vcodec) and vcodec in client.video_codecs and not video_ok,
        ),
    )


FALLBACK_REFUSAL = "Your browser tried to play this file and couldn't"


def reason_code(asset: Asset, client: ClientCapabilities, plan: Plan, *, fallback: bool) -> str:
    if asset.media_type != "video":
        return "not_video"
    if asset.probed_at is None:
        return "unread"
    if plan.route is Route.DIRECT:
        return "plays"
    if plan.route is Route.REMUX:
        return "copy"
    if fallback:
        return "fallback"
    vcodec = (asset.vcodec or "").lower()
    acodec = (asset.acodec or "").lower()
    if not client.plays(vcodec, asset.bit_depth):
        return "ten_bit" if vcodec and vcodec in client.video_codecs else "video_codec"
    if acodec and acodec not in client.audio_codecs:
        return "audio_codec"
    return "container"


def _refusal(
    *,
    vcodec: str,
    acodec: str,
    container: str,
    video_ok: bool,
    audio_ok: bool,
    ten_bit: bool,
) -> tuple[str, str]:
    label = vcodec.upper() or "this video"
    if not video_ok:
        if ten_bit:
            return f"Your browser doesn't support this file's 10-bit {label} video", ""
        return f"Your browser doesn't support {label}", ""
    if not audio_ok:
        return f"Your browser doesn't support this file's audio ({acodec.upper()})", ""
    named = CONTAINER_NAMES.get(container, container.upper() or "unknown type")
    return (
        f"Your browser doesn't support this file type ({named})",
        " Sift is creating a transmuxed copy, and plays it when it's ready.",
    )


def _requested_plan(
    asset: Asset, height: int, *, cpu_count: int, encoder_rate: float | None
) -> Plan:
    wanted = min(height, asset.height) if asset.height else height
    scale = wanted if asset.height and wanted < asset.height else None
    ratio = projected_realtime(
        width=asset.width,
        height=asset.height,
        fps=asset.fps,
        vcodec=(asset.vcodec or "").lower(),
        cpu_count=cpu_count,
        scale_height=scale,
        encoder_rate=encoder_rate,
    )
    return Plan(
        route=Route.TRANSCODE,
        reason=f"Playing at {wanted}p because you chose that quality.",
        scale_height=scale,
        projected_realtime=ratio,
        streamable=ratio is None or ratio >= tuning.MIN_REALTIME_RATIO,
    )


_CONTAINER_BY_MIME: dict[str, str] = {
    media.mime: media.name for media in ALLOWED_MEDIA if media.kind is Kind.VIDEO
}


def _unread_plan(asset: Asset, client: ClientCapabilities) -> Plan:
    container = _CONTAINER_BY_MIME.get((asset.mime or "").lower())
    if container and container in client.containers:
        return Plan(
            route=Route.DIRECT,
            reason="Sift hasn't processed this file yet, so it's playing the original.",
        )
    return Plan(
        route=Route.UNREAD,
        reason="Sift hasn't processed this file yet. You can play it when Sift is done.",
        streamable=True,
    )


def _transcode_plan(
    asset: Asset,
    *,
    vcodec: str,
    max_height: int,
    cpu_count: int,
    encoder_rate: float | None = None,
    refused: tuple[str, str] | None = None,
) -> Plan:
    height = asset.height
    native = projected_realtime(
        width=asset.width,
        height=height,
        fps=asset.fps,
        vcodec=vcodec,
        cpu_count=cpu_count,
        encoder_rate=encoder_rate,
    )
    cannot, then = refused or (f"Your browser doesn't support {vcodec.upper() or 'this video'}", "")
    after = then + (
        " Sift is converting its HDR colors for a standard screen." if asset.is_hdr else ""
    )

    if native is None or native >= tuning.MIN_REALTIME_RATIO:
        return Plan(
            route=Route.TRANSCODE,
            reason=f"{cannot}, so Sift is transcoding the file while you watch.{after}",
            projected_realtime=native,
        )

    reduced = _height_for_short(max_height, asset.width, height)
    if reduced is not None:
        scaled = projected_realtime(
            width=asset.width,
            height=height,
            fps=asset.fps,
            vcodec=vcodec,
            cpu_count=cpu_count,
            scale_height=reduced,
            encoder_rate=encoder_rate,
        )
        if scaled is not None and scaled >= tuning.MIN_REALTIME_RATIO:
            return Plan(
                route=Route.TRANSCODE,
                reason=(
                    f"{cannot}. The computer running Sift is too slow to transcode at full "
                    "resolution,"
                    f" so Sift is using {max_height}p. You can change this limit in Settings >"
                    f" Playback.{after}"
                ),
                scale_height=reduced,
                projected_realtime=scaled,
                streamable=True,
            )
        native = scaled if scaled is not None else native

    return Plan(
        route=Route.TRANSCODE,
        reason=(
            f"{cannot}, and the computer running Sift is too slow to transcode the video"
            f" without pauses. You can still play it.{after}"
        ),
        scale_height=reduced,
        projected_realtime=native,
        streamable=False,
    )


def _height_for_short(ceiling: int, width: int | None, height: int | None) -> int | None:
    if not height or height <= 0:
        return None
    short = min(width, height) if width and width > 0 else height
    if short <= ceiling:
        return None
    if short == height:
        return ceiling
    scaled = round(ceiling * height / short)
    return scaled - scaled % 2


@dataclass(frozen=True, slots=True)
class Timeline:
    starts: tuple[float, ...]
    total_seconds: float

    @property
    def count(self) -> int:
        return len(self.starts)

    def bounds(self, index: int) -> tuple[float, float]:
        if index < 0 or index >= len(self.starts):
            return 0.0, 0.0
        start = self.starts[index]
        end = self.starts[index + 1] if index + 1 < len(self.starts) else self.total_seconds
        return start, max(0.0, end - start)


def uniform_timeline(duration_ms: int | None) -> Timeline:
    if not duration_ms or duration_ms <= 0:
        return Timeline(starts=(0.0,), total_seconds=tuning.SEGMENT_SECONDS)
    total = duration_ms / 1000
    count = max(1, math.ceil(total / tuning.SEGMENT_SECONDS))
    return Timeline(
        starts=tuple(index * tuning.SEGMENT_SECONDS for index in range(count)),
        total_seconds=total,
    )


def segment_count(duration_ms: int | None) -> int:
    return uniform_timeline(duration_ms).count


def segment_bounds(index: int, duration_ms: int | None) -> tuple[float, float]:
    return uniform_timeline(duration_ms).bounds(index)


_FINISHED_PERCENT = 95


def watched_to_the_end(duration_ms: int | None, position_ms: int | None) -> bool:
    if not duration_ms or duration_ms <= 0:
        return False
    if position_ms is None or position_ms <= 0:
        return False
    return position_ms * 100 >= duration_ms * _FINISHED_PERCENT
