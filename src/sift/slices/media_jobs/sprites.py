# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import shutil
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from pathlib import Path

from sift.kernel import media
from sift.kernel import sampling as sampler
from sift.kernel.config import Settings
from sift.kernel.content import (
    DerivativeKind,
)
from sift.kernel.hardware import HardwareReport
from sift.kernel.jobs import (
    JobContext,
)
from sift.kernel.log import get_logger, timing_hook
from sift.kernel.media import (
    ReadRates,
    ReadShape,
    Source,
    moments_to_files,
    resolve_decodable,
)
from sift.slices.media_jobs import ffmpeg, fingerprints, tuning
from sift.slices.media_jobs.job_types import _GIF, FINGERPRINT_FILE, SettlingJobs, ShouldGenerate
from sift.slices.media_jobs.shared import _asset_id, _made_for, _render, _size_of

ReadRatesFor = Callable[[Path], Awaitable[ReadRates | None]]

log = get_logger(__name__)


def sprite_request(duration_ms: int) -> media.FrameFiles:
    return media.FrameFiles(
        moments=tuple(ffmpeg.hash_frame_moment(at) for at in sampler.sprite_frames(duration_ms)),
        filters=ffmpeg.still_filter(width=tuning.SPRITE_TILE_WIDTH),
        suffix=".jpg",
        output=ffmpeg.still_output(tuning.SPRITE_QUALITY),
        shown=True,
    )


async def sprite(
    context: JobContext,
    *,
    settings: Settings,
    hardware: HardwareReport,
    should_generate: ShouldGenerate | None = None,
    read_rates: ReadRatesFor | None = None,
    fingerprints_settle_into: SettlingJobs = (),
) -> None:
    asset_id = _asset_id(context)
    store = context.content
    source = await resolve_decodable(store, asset_id, settings=settings)
    duration_ms = source.asset.duration_ms or 0
    if not _made_for(DerivativeKind.SPRITE, source.asset):
        return

    timestamps = sampler.sprite_frames(duration_ms)
    columns, rows = ffmpeg.sprite_grid(len(timestamps))
    destination = store.derivative_path(
        asset_id,
        DerivativeKind.SPRITE,
        extension="jpg",
        params={"columns": columns, "rows": rows, "tile_width": tuning.SPRITE_TILE_WIDTH},
    )

    gif = source.asset.media_type == _GIF
    async with _one_read(
        context,
        source,
        settings=settings,
        should_generate=None if gif else should_generate,
        read_rates=None if gif else read_rates,
    ) as fingerprints_too:
        with timing_hook("sprite.render", asset_id=asset_id, frames=len(timestamps)):
            await _render_sprite(
                source.path,
                destination,
                timestamps=timestamps,
                columns=columns,
                rows=rows,
                settings=settings,
                context=context,
                single_decode=gif,
            )

        await store.add_derivative(
            asset_id,
            DerivativeKind.SPRITE,
            extension="jpg",
            params={"columns": columns, "rows": rows, "tile_width": tuning.SPRITE_TILE_WIDTH},
            size_bytes=await _size_of(destination),
        )
        written = None
        if fingerprints_too:
            try:
                written = await fingerprints.fingerprint_one(
                    store, asset_id, settings=settings, arriving=True, source=source
                )
            except (ffmpeg.FFmpegError, OSError) as error:
                log.info("sprite.fingerprint_left", asset_id=asset_id, detail=str(error))
    if written is not None:
        await context.queue.settle_into(fingerprints_settle_into)


@asynccontextmanager
async def _one_read(
    context: JobContext,
    source: Source,
    *,
    settings: Settings,
    should_generate: ShouldGenerate | None,
    read_rates: ReadRatesFor | None,
) -> AsyncIterator[bool]:
    rates = await read_rates(source.path) if read_rates is not None else None
    asset = source.asset
    wanted = (
        rates is not None
        and media.prepared_now() is None
        and not fingerprints._has_its_fingerprints(asset)
        and (should_generate is None or await should_generate(FINGERPRINT_FILE, asset.id))
    )
    if not wanted:
        yield False
        return
    probed = await fingerprints.probed_of(context.content, source, settings=settings)
    try:
        requests: list[media.FrameRequest] = [
            sprite_request(asset.duration_ms or 0),
            *fingerprints.fingerprint_requests(probed),
        ]
    except ValueError as error:
        log.info("sprite.read_unplanned", asset_id=asset.id, detail=str(error))
        yield False
        return
    moments = sum(len(one.moments) for one in requests)
    shape = media.choose_read_shape(
        moments=moments,
        duration_seconds=probed.duration_seconds or 0.0,
        fps=probed.fps or 0.0,
        width=probed.width or 0,
        height=probed.height or 0,
        size_bytes=source.location.size_bytes or asset.size_bytes or 0,
        codec=probed.vcodec,
        rates=rates,
    )
    log.info("sprite.read_shape", asset_id=asset.id, shape=str(shape), moments=moments)
    if shape is not ReadShape.DECODE_ONCE:
        yield False
        return
    with tempfile.TemporaryDirectory(prefix="sift-sprite-read-") as workspace:
        try:
            with timing_hook("sprite.decode_once", asset_id=asset.id, moments=moments):
                frames = await media.decode_once(
                    source.path,
                    requests,
                    workspace=Path(workspace),
                    settings=settings,
                    time_limit=tuning.SUBPROCESS_TIMEOUT_SECONDS,
                )
        except media.FFmpegError as error:
            log.info("sprite.decode_refused", asset_id=asset.id, detail=str(error))
            yield False
            return
        with media.prepared(frames):
            yield True


async def _render_sprite(
    source: Path,
    destination: Path,
    *,
    timestamps: Sequence[int],
    columns: int,
    rows: int,
    settings: Settings,
    context: JobContext,
    single_decode: bool = False,
) -> None:
    with tempfile.TemporaryDirectory(prefix="sift-sprite-") as workspace:
        staging = Path(workspace)
        if single_decode:
            await _decode_sprite_tiles(
                source, staging, count=len(timestamps), settings=settings, context=context
            )
        else:
            await _seek_sprite_tiles(
                source, staging, timestamps=timestamps, settings=settings, context=context
            )

        await asyncio.to_thread(_fill_gaps, staging, len(timestamps))
        produced = await asyncio.to_thread(_renumber, staging)
        if not produced:
            raise ffmpeg.FFmpegError("no frames could be read from this file")

        await _render(
            ffmpeg.tile_args(
                str(staging / "tile-%04d.jpg"),
                destination,
                columns=columns,
                rows=rows,
                settings=settings,
            ),
            destination,
        )


async def _seek_sprite_tiles(
    source: Path,
    staging: Path,
    *,
    timestamps: Sequence[int],
    settings: Settings,
    context: JobContext,
) -> None:
    await context.raise_if_canceled()
    tiles = await moments_to_files(
        source,
        [ffmpeg.hash_frame_moment(timestamp) for timestamp in timestamps],
        into=staging,
        suffix=".jpg",
        filters=ffmpeg.still_filter(width=tuning.SPRITE_TILE_WIDTH),
        output=ffmpeg.still_output(tuning.SPRITE_QUALITY),
        shown=True,
        settings=settings,
        time_limit=tuning.SUBPROCESS_TIMEOUT_SECONDS,
    )
    for timestamp, tile in zip(timestamps, tiles, strict=True):
        if tile is None:
            log.info("sprite.tile_unreadable", asset_id=_asset_id(context), at_ms=timestamp)


async def _decode_sprite_tiles(
    source: Path, staging: Path, *, count: int, settings: Settings, context: JobContext
) -> None:
    scratch = staging / "frames"
    await asyncio.to_thread(scratch.mkdir)
    await context.raise_if_canceled()
    await ffmpeg.run(
        ffmpeg.all_tiles_args(
            source,
            scratch / "frame-%04d.jpg",
            width=tuning.SPRITE_TILE_WIDTH,
            quality=tuning.SPRITE_QUALITY,
            settings=settings,
        ),
        reads=source,
    )

    frames = sorted(await asyncio.to_thread(lambda: list(scratch.glob("*.jpg"))))
    if not frames:
        return
    take = min(count, len(frames))
    for position in range(take):
        frame = frames[position * len(frames) // take]
        await asyncio.to_thread(frame.rename, staging / f"{position:04d}.jpg")


def _fill_gaps(staging: Path, wanted: int) -> None:
    # quirk: ffmpeg's sequence reader stops at the first gap in the numbering
    tiles = {int(one.stem): one for one in staging.glob("*.jpg") if one.stem.isdecimal()}
    if not tiles:
        return
    for position in range(wanted):
        if position in tiles:
            continue
        nearest = min(tiles, key=lambda have: (abs(have - position), have))
        shutil.copyfile(tiles[nearest], staging / f"{position:04d}.jpg")


def _renumber(staging: Path) -> int:
    produced = sorted(staging.glob("*.jpg"))
    for position, frame in enumerate(produced):
        frame.rename(staging / f"tile-{position:04d}.jpg")
    return len(produced)
