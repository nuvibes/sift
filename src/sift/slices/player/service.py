# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import math
import os
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Mapping
from contextlib import suppress
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import NamedTuple

from fastapi.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from sift.kernel import lanes
from sift.kernel.config import Settings
from sift.kernel.content import Asset
from sift.kernel.content.opened import OpenedFile, open_path
from sift.kernel.jobs import PRESSED_PRIORITY, JobQueue, JobState
from sift.kernel.log import get_logger
from sift.kernel.long_paths import read_bytes, real_path, system_path, write_bytes
from sift.kernel.media import Accelerator, Encoder
from sift.kernel.refused import Answered
from sift.kernel.threads import on_serving_thread
from sift.kernel.wiring import Part
from sift.slices.player import policy, tuning
from sift.slices.player.cache import SegmentCache, size_on_disk
from sift.slices.player.shares import Shares
from sift.slices.player.transcode import (
    SegmentSpec,
    realtime_ratio,
    render,
    segment_args,
    split_fragment,
)

log = get_logger(__name__)

TRANSCODE = "transcode"


def segments_at_once(encoder: Encoder) -> int:
    return 1 if encoder is Encoder.CPU else tuning.HARDWARE_SEGMENT_JOBS


class SegmentUnavailable(Answered):
    status = 503
    says = "Sift couldn't load the next part of the video. Try again."


_RANGE = re.compile(r"^bytes=(\d*)-(\d*)$")


@dataclass(frozen=True, slots=True)
class ByteRange:
    start: int
    end: int
    size: int

    @property
    def length(self) -> int:
        return self.end - self.start + 1

    @property
    def content_range(self) -> str:
        return f"bytes {self.start}-{self.end}/{self.size}"


def byte_range(header: str | None, size: int) -> ByteRange | None:
    if header is None:
        return None

    match = _RANGE.match(header.strip())
    if match is None:
        return None

    raw_start, raw_end = match.group(1), match.group(2)
    if not raw_start and not raw_end:
        return None

    if not raw_start:
        length = int(raw_end)
        if length == 0:
            raise ValueError("an empty range cannot be satisfied")
        start = max(0, size - length)
        end = size - 1
    else:
        start = int(raw_start)
        end = int(raw_end) if raw_end else size - 1
        end = min(end, size - 1)

    if start >= size:
        raise ValueError("that range is outside the file")
    if start > end:
        # quirk: HTTP says to ignore a range that ends before it starts, and keeps 416 for one past the end of the file
        return None

    return ByteRange(start=start, end=end, size=size)


def capped(span: ByteRange, header: str | None, limit: int) -> ByteRange:
    if header is None or not header.strip().endswith("-") or span.length <= limit:
        return span
    return ByteRange(start=span.start, end=span.start + limit - 1, size=span.size)


class Sent(StreamingResponse):
    def __init__(
        self,
        opened: OpenedFile,
        chunks: AsyncIterator[bytes],
        *,
        status_code: int,
        media_type: str,
        headers: Mapping[str, str],
    ) -> None:
        super().__init__(chunks, status_code=status_code, media_type=media_type, headers=headers)
        self._opened = opened

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._opened.let_go()


async def read_opened(
    opened: OpenedFile,
    span: ByteRange,
    *,
    gone: Callable[[], Awaitable[bool]] | None = None,
    played: Callable[[], None] | None = None,
) -> AsyncIterator[bytes]:
    sent = 0
    while sent < span.length:
        if gone is not None and await gone():
            return
        wanted = min(tuning.STREAM_CHUNK_BYTES, span.length - sent)
        reading = partial(on_serving_thread, opened.read, span.start + sent, wanted)
        try:
            chunk = await lanes.answer(opened.path, reading)
        except lanes.StoppedAnswering:
            log.warning("player.stream_stopped_answering", sent=sent)
            return
        if not chunk:
            return
        sent += len(chunk)
        if played is not None:
            played()
        yield chunk


async def read_range(
    path: Path, span: ByteRange, *, played: Callable[[], None] | None = None
) -> AsyncIterator[bytes]:
    try:
        opened = await lanes.answer(path, partial(on_serving_thread, open_path, path))
    except lanes.StoppedAnswering:
        log.warning("player.stream_stopped_answering", sent=0)
        return
    try:
        async for chunk in read_opened(opened, span, played=played):
            yield chunk
    finally:
        closing = opened.let_go()
        if not opened.reading:
            await asyncio.shield(closing)


def plan_query(plan: policy.Plan) -> str:
    parts = [f"route={plan.route.value}"]
    if plan.scale_height is not None:
        parts.append(f"height={plan.scale_height}")
    return "?" + "&".join(parts)


def source_bitrate(asset: Asset) -> int:
    if not asset.size_bytes or not asset.duration_ms or asset.duration_ms <= 0:
        return tuning.FALLBACK_SOURCE_BITRATE
    return max(1, round(asset.size_bytes * 8 * 1000 / asset.duration_ms))


def master_playlist(asset: Asset, *, base_url: str) -> str:
    lines = ["#EXTM3U", "#EXT-X-VERSION:7"]
    floor = 0
    for rung in (*reversed(policy.rungs(asset.width, asset.height)), None):
        height = rung.height if rung else None
        out_height = height or asset.height
        out_width = (
            policy.scaled_width(asset.width, asset.height, height) if height else asset.width
        )
        weight = tuning.LADDER_BITRATES[rung.short] if rung else source_bitrate(asset)
        bandwidth = max(weight, floor + 1)
        floor = bandwidth
        attributes = [
            f"BANDWIDTH={bandwidth}",
            f'CODECS="{policy.codec_string(out_width, out_height, asset.fps)}"',
        ]
        if out_width and out_height:
            attributes.insert(1, f"RESOLUTION={out_width}x{out_height}")
        lines.append(f"#EXT-X-STREAM-INF:{','.join(attributes)}")
        lines.append(f"{base_url}/index.m3u8{rung_query(height)}")
    return "\n".join(lines) + "\n"


def rung_query(height: int | None) -> str:
    if height is None:
        return f"?route={policy.Route.TRANSCODE.value}"
    return f"?route={policy.Route.TRANSCODE.value}&height={height}"


def playlist(asset: Asset, *, base_url: str, query: str = "") -> str:
    timeline = policy.uniform_timeline(asset.duration_ms)
    longest = max(
        (timeline.bounds(index)[1] for index in range(timeline.count)),
        default=tuning.SEGMENT_SECONDS,
    )
    lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:7",
        f"#EXT-X-TARGETDURATION:{math.ceil(longest)}",
        "#EXT-X-MEDIA-SEQUENCE:0",
        "#EXT-X-PLAYLIST-TYPE:VOD",
        f'#EXT-X-MAP:URI="{base_url}/{tuning.INIT_SEGMENT_NAME}{query}"',
    ]
    for index in range(timeline.count):
        _, duration = timeline.bounds(index)
        lines.append(f"#EXTINF:{duration:.3f},")
        lines.append(f"{base_url}/{index}{tuning.SEGMENT_SUFFIX}{query}")
    lines.append("#EXT-X-ENDLIST")
    return "\n".join(lines) + "\n"


def segment_key(asset_id: str, index: int, plan: policy.Plan) -> str:
    shape = f"h{plan.scale_height or 0}"
    return f"{asset_id}-{shape}-{index}{tuning.SEGMENT_SUFFIX}"


def init_key(asset_id: str, plan: policy.Plan) -> str:
    shape = f"h{plan.scale_height or 0}"
    return f"{asset_id}-{shape}-{tuning.INIT_SEGMENT_NAME}"


@dataclass(frozen=True, slots=True)
class Segment:
    path: Path
    cached: bool

    ephemeral: bool


class PlayerService:
    def __init__(
        self,
        cache: SegmentCache,
        queue: JobQueue,
        *,
        settings: Settings,
        accelerator: Accelerator,
        device: str | None = None,
        cpu_count: int = 1,
    ) -> None:
        self._cache = cache
        self._queue = queue
        self._waiting: dict[str, int] = {}
        self._shares = Shares(lambda: segments_at_once(self.encoder))
        self._settings = settings
        self._accelerator = accelerator
        self._device = device
        self._cpu_count = max(1, cpu_count)
        self._encoder_rate = tuning.STARTING_ENCODER_PIXELS_PER_SECOND.get(
            accelerator.encoder.value
        )

    @property
    def encoder(self) -> Encoder:
        return self._accelerator.encoder

    @property
    def decode(self) -> tuple[str, ...]:
        return self._accelerator.decode

    @property
    def encoder_rate(self) -> float | None:
        return None if self.encoder is Encoder.CPU else self._encoder_rate

    def observe(
        self, *, asset: Asset, plan: policy.Plan, elapsed: float, video_seconds: float
    ) -> None:
        if self._encoder_rate is None:
            return
        out_height = plan.scale_height or asset.height
        out_width = (
            policy.scaled_width(asset.width, asset.height, plan.scale_height)
            if plan.scale_height
            else asset.width
        )
        if not out_width or not out_height or video_seconds <= 0:
            return

        decode = policy.decode_seconds(
            width=asset.width,
            height=asset.height,
            fps=asset.fps,
            vcodec=(asset.vcodec or "").lower(),
            cpu_count=self._cpu_count,
            video_seconds=video_seconds,
        )
        encoding = elapsed - (decode or 0.0)
        if encoding < tuning.SHORTEST_USABLE_ENCODE_SECONDS:
            return

        rate = asset.fps or 30.0
        pixels = out_width * out_height * rate * video_seconds
        observed = pixels / encoding
        weight = tuning.OBSERVATION_WEIGHT
        self._encoder_rate = (1 - weight) * self._encoder_rate + weight * observed
        log.info(
            "player.encoder_rate",
            encoder=self.encoder.value,
            observed=round(observed / 1_000_000, 1),
            estimate=round(self._encoder_rate / 1_000_000, 1),
        )

    def spec_for(
        self,
        source: Path,
        destination: Path,
        *,
        index: int,
        asset: Asset,
        plan: policy.Plan,
        encoder: Encoder | None = None,
        decode: tuple[str, ...] | None = None,
    ) -> SegmentSpec:
        start, duration = policy.segment_bounds(index, asset.duration_ms)
        out_height = plan.scale_height or asset.height
        out_width = (
            policy.scaled_width(asset.width, asset.height, plan.scale_height)
            if plan.scale_height
            else asset.width
        )
        level, _ = policy.h264_level(out_width, out_height, asset.fps)
        return SegmentSpec(
            source=source,
            destination=destination,
            start_seconds=start,
            duration_seconds=duration,
            scale_height=plan.scale_height,
            encoder=self.encoder if encoder is None else encoder,
            device=self._device,
            decode=self.decode if decode is None else decode,
            level=level,
            hdr=asset.is_hdr,
        )

    async def segment(self, asset: Asset, *, index: int, plan: policy.Plan, who: str) -> Segment:
        key = segment_key(asset.id, index, plan) if index >= 0 else init_key(asset.id, plan)
        hit = self._cache.touch(key)
        if hit is not None:
            return Segment(path=hit, cached=True, ephemeral=False)

        async with self._shares.turn(who):
            await self._produce(asset, index=index, plan=plan)

        path = self._cache.path_for(key)
        if not await asyncio.to_thread(os.path.exists, system_path(path)):
            raise SegmentUnavailable(f"segment {index} of {asset.id} couldn't be produced")
        return Segment(path=path, cached=False, ephemeral=key not in self._cache)

    async def _produce(self, asset: Asset, *, index: int, plan: policy.Plan) -> None:
        job_id = await self._queue.enqueue(
            TRANSCODE,
            {
                "asset_id": asset.id,
                "index": index,
                "route": plan.route.value,
                "scale_height": plan.scale_height,
            },
            max_attempts=1,
            priority=PRESSED_PRIORITY,
            dedupe=True,
        )
        self._waiting[job_id] = self._waiting.get(job_id, 0) + 1
        try:
            await self._await_job(job_id)
        finally:
            await self._stop_waiting(job_id)

    async def _stop_waiting(self, job_id: str) -> None:
        left = self._waiting.pop(job_id, 1) - 1
        if left:
            self._waiting[job_id] = left
            return
        try:
            job = await self._queue.get(job_id)
            if job is not None and job.state is JobState.QUEUED:
                await self._queue.cancel(job_id, why="nobody is waiting for this segment")
        except Exception as error:
            log.info("player.segment_not_let_go", job_id=job_id, detail=type(error).__name__)

    async def _await_job(self, job_id: str) -> None:
        deadline = asyncio.get_running_loop().time() + tuning.SEGMENT_TIMEOUT_SECONDS
        while True:
            job = await self._queue.get(job_id)
            if job is None:
                raise SegmentUnavailable("the transcode task disappeared")
            if job.state is JobState.DONE:
                return
            if job.state in (JobState.FAILED, JobState.CANCELED):
                raise SegmentUnavailable(job.error or "the transcode failed")
            if asyncio.get_running_loop().time() > deadline:
                raise SegmentUnavailable("the transcode didn't finish in time")
            await asyncio.sleep(tuning.JOB_POLL_SECONDS)

    async def build(self, asset: Asset, source: Path, *, index: int, plan: policy.Plan) -> float:
        wanted = max(index, 0)
        key = segment_key(asset.id, wanted, plan)
        scratch = self._cache.path_for(f".build-{key}")
        resolved = await lanes.ask(source, partial(real_path, source))

        async def render_with(encoder: Encoder, decode: tuple[str, ...]) -> float:
            spec = self.spec_for(
                resolved,
                scratch,
                index=wanted,
                asset=asset,
                plan=plan,
                encoder=encoder,
                decode=decode,
            )
            return await render(
                segment_args(spec, settings=self._settings), scratch, stage="segment"
            )

        elapsed = await self._accelerator.run(render_with, frame=(asset.width, asset.height))

        header = self._cache.path_for(init_key(asset.id, plan))
        destination = self._cache.path_for(key)

        def place() -> tuple[int, int]:
            try:
                init, media = split_fragment(read_bytes(scratch))
            finally:
                with suppress(FileNotFoundError):
                    os.unlink(system_path(scratch))

            kept_header = 0
            if init and not os.path.exists(system_path(header)):
                os.makedirs(system_path(header.parent), exist_ok=True)
                write_bytes(header, init)
                kept_header = len(init)

            os.makedirs(system_path(destination.parent), exist_ok=True)
            write_bytes(destination, media or init)
            return kept_header, size_on_disk(destination)

        kept_header, size = await asyncio.to_thread(place)
        if kept_header:
            self._cache.admit(init_key(asset.id, plan), kept_header)

        if not self._cache.admit(key, size):
            log.info("player.segment_served_without_caching", key=key, size_bytes=size)

        _, video_seconds = policy.segment_bounds(wanted, asset.duration_ms)
        self.observe(asset=asset, plan=plan, elapsed=elapsed, video_seconds=video_seconds)
        log.info(
            "player.segment_timing",
            asset_id=asset.id,
            index=wanted,
            seconds=round(elapsed, 3),
            realtime=realtime_ratio(elapsed_seconds=elapsed, video_seconds=video_seconds),
        )
        return elapsed


SERVICE: Part[PlayerService] = Part("player")


SLOW_FIRST_BYTES_SECONDS = 0.4


DOUBTED_SECONDS = 60.0

_DOUBTED: dict[str, float] = {}


def doubt(folders: Iterable[str]) -> None:
    now = time.monotonic()
    _DOUBTED.update(dict.fromkeys(folders, now))


def doubted(folders: Iterable[str]) -> bool:
    now = time.monotonic()
    return any(now - _DOUBTED.get(one, -math.inf) < DOUBTED_SECONDS for one in folders)


class OpenMarks(NamedTuple):
    asked: float
    opened: float
    derived: float
    listed: float
    held: float


def _ms(seconds: float) -> float:
    return round(seconds * 1000, 1)


async def watched(
    path: Path, chunks: AsyncIterator[bytes], marks: OpenMarks
) -> AsyncIterator[bytes]:
    async with lanes.watching(path):
        first = True
        async for chunk in chunks:
            if first:
                first = False
                said_if_slow(path, marks)
            yield chunk


def said_if_slow(path: Path, marks: OpenMarks) -> None:
    now = time.perf_counter()
    if now - marks.asked < SLOW_FIRST_BYTES_SECONDS:
        return
    log.info(
        "player.stream_slow",
        first_bytes_ms=_ms(now - marks.asked),
        found_ms=_ms(marks.listed - marks.asked),
        access_ms=_ms(marks.opened - marks.asked),
        derivative_ms=_ms(marks.derived - marks.opened),
        locate_ms=_ms(marks.listed - marks.derived),
        open_ms=_ms(marks.held - marks.listed),
        read_ms=_ms(now - marks.held),
        remote=lanes.storage_for(path).remote,
    )


def plan_said_if_slow(asked: float, opened: float, decided: float, looked: float | None) -> None:
    now = time.perf_counter()
    if now - asked < SLOW_FIRST_BYTES_SECONDS:
        return
    log.info(
        "player.plan_slow",
        plan_ms=_ms(now - asked),
        access_ms=_ms(opened - asked),
        decide_ms=_ms(decided - opened),
        lookup_ms=None if looked is None else _ms(looked - decided),
        rest_ms=_ms(now - (decided if looked is None else looked)),
    )
