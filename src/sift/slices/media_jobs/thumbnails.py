# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import shutil
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from sift.kernel import media
from sift.kernel import sampling as sampler
from sift.kernel.config import Settings
from sift.kernel.content import (
    Asset,
    DerivativeKind,
)
from sift.kernel.hardware import HardwareReport
from sift.kernel.jobs import (
    JobContext,
)
from sift.kernel.log import get_logger, timing_hook
from sift.kernel.media import (
    resolve_decodable,
)
from sift.slices.media_jobs import ffmpeg, fingerprints, tuning
from sift.slices.media_jobs.job_types import (
    _GIF,
    _IMAGE,
    FINGERPRINT_FILE,
    PREVIEW,
    THUMBNAIL,
    SettlingJobs,
    ShouldGenerate,
)
from sift.slices.media_jobs.shared import Unusable, _asset_id, _at_ms, _made_for, _render, _size_of

log = get_logger(__name__)


STILL_LEVEL_SIZE = 16


BLACK_BELOW = 12.0


FLAT_BELOW = 4.0


FADE_DIM_BELOW = 40.0


FADE_FLAT_BELOW = 10.0


STILL_FRACTIONS = (0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.65, 0.8)


@dataclass(frozen=True, slots=True)
class StillLevels:
    mean: float
    spread: float

    @property
    def worth_showing(self) -> bool:
        if self.mean < BLACK_BELOW or self.spread < FLAT_BELOW:
            return False
        return not (self.mean < FADE_DIM_BELOW and self.spread < FADE_FLAT_BELOW)


def still_levels(frame: media.Pixels) -> StillLevels:
    if not frame:
        return StillLevels(mean=0.0, spread=0.0)
    count = len(frame)
    mean = sum(frame) / count
    spread = (sum((one - mean) ** 2 for one in frame) / count) ** 0.5
    return StillLevels(mean=mean, spread=spread)


def still_level_filter() -> str:
    return f"scale={STILL_LEVEL_SIZE}:{STILL_LEVEL_SIZE}:flags=area,format=gray"


def still_requests(span_ms: int) -> list[media.FrameRequest]:
    moments = tuple(ffmpeg.hash_frame_moment(at) for at in (0, *still_candidates(span_ms)))
    return [
        media.FrameFiles(
            moments=moments,
            filters=ffmpeg.still_filter(height=tuning.THUMBNAIL_HEIGHT),
            suffix=media.STILL_SUFFIX,
            output=ffmpeg.still_output(tuning.THUMBNAIL_QUALITY),
            shown=True,
        ),
        media.RawFrames(
            moments=moments,
            filters=still_level_filter(),
            pixel_format=media.STILL_LEVEL_FORMAT,
            frame_bytes=STILL_LEVEL_SIZE * STILL_LEVEL_SIZE,
        ),
    ]


def still_candidates(span_ms: int) -> tuple[int, ...]:
    if span_ms <= 0:
        return ()
    moments: list[int] = []
    for fraction in STILL_FRACTIONS:
        at = round(span_ms * fraction)
        if 0 < at < span_ms and at not in moments:
            moments.append(at)
    return tuple(moments)


def _choose(cut: Sequence[tuple[int, media.CutStill]]) -> tuple[int, media.CutStill] | None:
    if not cut:
        return None
    for at, still in cut:
        if still_levels(still.levels).worth_showing:
            return at, still
    return max(cut, key=lambda one: still_levels(one[1].levels).spread)


async def _cut_stills(
    source: Path, moments: Sequence[int], *, into: Path, settings: Settings
) -> list[tuple[int, media.CutStill]]:
    cut = await media.moments_to_stills(
        source,
        [ffmpeg.hash_frame_moment(at) for at in moments],
        into=into,
        still_filters=ffmpeg.still_filter(height=tuning.THUMBNAIL_HEIGHT),
        still_output=ffmpeg.still_output(tuning.THUMBNAIL_QUALITY),
        level_filters=still_level_filter(),
        level_bytes=STILL_LEVEL_SIZE * STILL_LEVEL_SIZE,
        settings=settings,
        time_limit=tuning.SUBPROCESS_TIMEOUT_SECONDS,
    )
    return [(at, one) for at, one in zip(moments, cut, strict=True) if one is not None]


async def thumbnail(
    context: JobContext,
    *,
    settings: Settings,
    hardware: HardwareReport,
    should_generate: ShouldGenerate | None = None,
    fingerprints_settle_into: SettlingJobs = (),
) -> None:
    asset_id = _asset_id(context)
    store = context.content
    source = await resolve_decodable(store, asset_id, settings=settings)
    asset = source.asset

    destination = store.derivative_path(asset_id, DerivativeKind.THUMB, extension="jpg")
    span = sampler.picture_span(asset.duration_ms, asset.video_duration_ms)
    chosen_at = 0
    frame: bytes | None = None
    fingerprinted = asset.media_type == _IMAGE and await _fingerprint_wanted(
        asset_id, asset, should_generate
    )
    with timing_hook("thumbnail.render", asset_id=asset_id):
        if fingerprinted:
            frame = await _render_with_frame(source.path, destination, settings=settings)
        elif asset.media_type == _IMAGE or span <= 0:
            square = await _square(source, settings=settings)
            args = ffmpeg.thumbnail_args(
                source.path, destination, timestamp_ms=0, square=square, settings=settings
            )
            await _render(args, destination, reads=source.path)
        else:
            chosen_at = await _cut_by_content(source.path, destination, span, settings=settings)

    await store.add_derivative(
        asset_id,
        DerivativeKind.THUMB,
        extension="jpg",
        size_bytes=await _size_of(destination),
    )
    await store.record_still_moment(asset_id, chosen_at)
    if (
        chosen_at != (asset.still_at_ms or 0)
        and _made_for(DerivativeKind.PREVIEW, asset)
        and asset.media_type != _GIF
        and not await store.lacking_derivative(DerivativeKind.PREVIEW, [asset_id])
    ):
        await context.queue.enqueue(PREVIEW, {"asset_id": asset_id}, dedupe=True)
    if frame is not None and await _record_fingerprint(context, source, frame, settings=settings):
        await context.queue.settle_into(fingerprints_settle_into)


async def _square(source: media.Source, *, settings: Settings) -> str:
    if source.asset.media_type == _IMAGE:
        return ""
    return await media.square_pixels(source.path, settings=settings)


async def _fingerprint_wanted(
    asset_id: str, asset: Asset, should_generate: ShouldGenerate | None
) -> bool:
    if fingerprints._has_its_fingerprints(asset):
        return False
    return should_generate is None or await should_generate(FINGERPRINT_FILE, asset_id)


async def _render_with_frame(
    source: Path, destination: Path, *, settings: Settings
) -> bytes | None:
    request = fingerprints.still_request()
    with tempfile.TemporaryDirectory(prefix="sift-still-") as workspace:
        raw = Path(workspace) / "frame.raw"
        args = ffmpeg.still_and_frame_args(
            source,
            destination,
            frame=raw,
            frame_filters=request.filters,
            pixel_format=request.pixel_format,
            settings=settings,
        )
        await _render(args, destination, reads=source)
        frame = await asyncio.to_thread(lambda: raw.read_bytes() if raw.exists() else b"")
    return frame if len(frame) == request.frame_bytes else None


async def _record_fingerprint(
    context: JobContext, source: media.Source, frame: bytes, *, settings: Settings
) -> bool:
    with media.prepared(_prepared_still(source.path, frame)):
        try:
            written = await fingerprints.fingerprint_one(
                context.content, source.asset.id, settings=settings, arriving=True, source=source
            )
        except (ffmpeg.FFmpegError, OSError) as error:
            log.info("thumbnail.fingerprint_left", asset_id=source.asset.id, detail=str(error))
            return False
    return written is not None


def _prepared_still(path: Path, frame: bytes) -> media.PreparedFrames:
    held = media.PreparedFrames()
    held.put_raw(path, fingerprints.still_request(), [frame])
    return held


async def _cut_by_content(source: Path, destination: Path, span: int, *, settings: Settings) -> int:
    with tempfile.TemporaryDirectory(prefix="sift-still-") as workspace:
        first = Path(workspace) / "first"
        rest = Path(workspace) / "rest"
        await asyncio.to_thread(first.mkdir)
        await asyncio.to_thread(rest.mkdir)
        cut = await _cut_stills(source, [0], into=first, settings=settings)
        if not (cut and still_levels(cut[0][1].levels).worth_showing):
            cut += await _cut_stills(source, still_candidates(span), into=rest, settings=settings)
        chosen = _choose(cut)
        if chosen is None:
            raise Unusable(
                "Sift couldn't open the file. It may be incomplete, or its extension may be wrong."
            )
        at, still = chosen
        if at != 0:
            log.info("thumbnail.first_frame_refused", source=str(source), chosen_ms=at)
        await asyncio.to_thread(destination.parent.mkdir, parents=True, exist_ok=True)
        staging = destination.with_name(f".{destination.stem}.partial{destination.suffix}")
        try:
            await asyncio.to_thread(shutil.copyfile, still.still, staging)
            await asyncio.to_thread(shutil.move, staging, destination)
        finally:
            await asyncio.to_thread(staging.unlink, True)
        return at


async def loop_thumbnail(
    context: JobContext, *, settings: Settings, hardware: HardwareReport
) -> None:
    asset_id = _asset_id(context)
    at_ms = _at_ms(context)
    store = context.content
    source = await resolve_decodable(store, asset_id, settings=settings)

    params = {"at_ms": at_ms}
    destination = store.derivative_path(
        asset_id, DerivativeKind.THUMB, extension="jpg", params=params
    )
    with timing_hook("loop_thumbnail.render", asset_id=asset_id):
        square = await _square(source, settings=settings)
        await _render(
            ffmpeg.thumbnail_args(
                source.path, destination, timestamp_ms=at_ms, square=square, settings=settings
            ),
            destination,
            reads=source.path,
        )

    await store.add_derivative(
        asset_id,
        DerivativeKind.THUMB,
        extension="jpg",
        params=params,
        size_bytes=await _size_of(destination),
    )


async def rebuild_thumbnails(
    context: JobContext, *, settings: Settings, hardware: HardwareReport
) -> None:
    del settings, hardware
    assets = await context.content.thumbnailable()
    if not assets:
        return
    log.info("thumbnail.rebuild_start", count=len(assets))
    for index, asset_id in enumerate(assets):
        await context.raise_if_canceled()
        await context.set_progress(index / len(assets))
        await context.queue.enqueue(THUMBNAIL, {"asset_id": asset_id}, dedupe=True)
    await context.set_progress(1.0)
    await context.set_note(f"{len(assets):,} files queued.")
    log.info("thumbnail.rebuild_queued", count=len(assets))
