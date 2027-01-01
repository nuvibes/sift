# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Protocol

from sift.kernel import media
from sift.kernel import sampling as sampler
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, DerivativeKind, perceptual
from sift.kernel.log import get_logger, timing_hook
from sift.kernel.media import (
    FileFacts,
    FrameFiles,
    FrameRequest,
    MissingAsset,
    NoReadableCopy,
    RawFrames,
    ReadRates,
    ReadShape,
    resolve_decodable,
)
from sift.slices.media_jobs import ffmpeg, tuning
from sift.slices.media_jobs.fingerprints import probed_of
from sift.slices.media_jobs.jobs import SPRITE, THUMBNAIL, ShouldGenerate
from sift.slices.media_jobs.sprites import sprite_request
from sift.slices.media_jobs.thumbnails import still_requests

log = get_logger(__name__)

_VIDEO = "video"

DECODE_TIME_FLOOR_SECONDS = tuning.SUBPROCESS_TIMEOUT_SECONDS


class PlansFrames(Protocol):
    @property
    def frames(self) -> Callable[[FileFacts], Awaitable[Sequence[FrameRequest]]] | None: ...


async def fingerprint_frames(facts: FileFacts) -> list[FrameRequest]:
    if facts.media_type != _VIDEO:
        return []
    size = perceptual.HASH_FRAME_SIZE
    span = sampler.picture_span(facts.duration_ms, facts.video_duration_ms)
    requests: list[FrameRequest] = [
        RawFrames(
            moments=tuple(ffmpeg.hash_frame_moment(at) for at in sampler.hash_frames(span)),
            filters=ffmpeg.hash_frame_filter(size),
            pixel_format=ffmpeg.HASH_PIXEL_FORMAT,
            frame_bytes=size * size,
        )
    ]
    seconds = facts.duration_seconds or facts.duration_ms / 1000
    if seconds > 0:
        requests.append(
            FrameFiles(
                moments=tuple(
                    ffmpeg.stash_box_moment(at) for at in perceptual.scene_frame_times(seconds)
                ),
                filters=ffmpeg.stash_box_filter(perceptual.SCENE_SHOT_WIDTH),
                suffix=".bmp",
                output=ffmpeg.STASH_BOX_OUTPUT,
            )
        )
    return requests


def sprite_tile_frames(facts: FileFacts) -> list[FrameRequest]:
    if facts.media_type != _VIDEO or facts.duration_ms <= 0:
        return []
    return [sprite_request(facts.duration_ms)]


def thumbnail_frames(facts: FileFacts) -> list[FrameRequest]:
    span = sampler.picture_span(facts.duration_ms, facts.video_duration_ms)
    if facts.media_type != _VIDEO or span <= 0:
        return []
    return still_requests(span)


_PLANNED = {
    DerivativeKind.SPRITE: (SPRITE, sprite_tile_frames),
    DerivativeKind.THUMB: (THUMBNAIL, thumbnail_frames),
}


async def picture_frames(
    facts: FileFacts, *, kind: DerivativeKind, content: ContentStore, allowed: ShouldGenerate
) -> list[FrameRequest]:
    planned = _PLANNED.get(kind)
    if planned is None:
        return []
    job_type, frames = planned
    if not await allowed(job_type, facts.asset_id):
        return []
    if not facts.again and not await content.lacking_derivative(kind, [facts.asset_id]):
        return []
    return frames(facts)


class OnePassReader:
    def __init__(
        self,
        content: ContentStore,
        *,
        settings: Settings,
        rates: Callable[[Path], Awaitable[ReadRates | None]],
    ) -> None:
        self._content = content
        self._settings = settings
        self._rates = rates

    @asynccontextmanager
    async def prepared(
        self, asset_id: str, products: Sequence[PlansFrames], *, again: bool = False
    ) -> AsyncIterator[None]:
        requests, facts = await self._plan(asset_id, products, again=again)
        if facts is None or not requests:
            yield
            return
        rates = await self._rates(facts.path)
        moments = sum(len(one.moments) for one in requests)
        shape = media.choose_read_shape(
            moments=moments,
            duration_seconds=facts.duration_ms / 1000,
            fps=facts.fps,
            width=facts.width,
            height=facts.height,
            size_bytes=facts.size_bytes,
            codec=facts.vcodec,
            rates=rates,
        )
        log.info(
            "media_jobs.one_pass.shape",
            asset_id=asset_id,
            shape=str(shape),
            moments=moments,
            duration_ms=facts.duration_ms,
            measured=rates is not None,
        )
        if shape is not ReadShape.DECODE_ONCE:
            async with self._seeked(asset_id, facts, requests, rates):
                yield
            return
        with tempfile.TemporaryDirectory(prefix="sift-one-pass-") as workspace:
            try:
                with timing_hook("build.decode_once", asset_id=asset_id, moments=moments):
                    frames = await media.decode_once(
                        facts.path,
                        requests,
                        workspace=Path(workspace),
                        settings=self._settings,
                        time_limit=self._time_limit(facts, rates),
                    )
            except media.FFmpegError as error:
                log.warning(
                    "media_jobs.one_pass.decode_refused", asset_id=asset_id, detail=str(error)
                )
                yield
                return
            with media.prepared(frames):
                yield

    @asynccontextmanager
    async def _seeked(
        self,
        asset_id: str,
        facts: FileFacts,
        requests: Sequence[FrameRequest],
        rates: ReadRates | None,
    ) -> AsyncIterator[None]:
        raw = [one for one in requests if isinstance(one, RawFrames)]
        if len(raw) < 2:
            yield
            return
        from sift.kernel import media_seek

        with tempfile.TemporaryDirectory(prefix="sift-one-seek-") as workspace:
            try:
                with timing_hook("build.seek_once", asset_id=asset_id, asks=len(raw)):
                    frames = await media_seek.seek_once(
                        facts.path,
                        raw,
                        workspace=Path(workspace),
                        settings=self._settings,
                        time_limit=self._time_limit(facts, rates),
                    )
            except media.FFmpegError as error:
                log.warning(
                    "media_jobs.one_pass.seek_refused", asset_id=asset_id, detail=str(error)
                )
                yield
                return
            ready = media.prepared_now()
            with media.prepared(frames if ready is None else ready.merged(frames)):
                yield

    async def _plan(
        self, asset_id: str, products: Sequence[PlansFrames], *, again: bool = False
    ) -> tuple[list[FrameRequest], FileFacts | None]:
        try:
            source = await resolve_decodable(self._content, asset_id, settings=self._settings)
        except (MissingAsset, NoReadableCopy):
            return [], None
        asset = source.asset
        if asset.media_type != _VIDEO:
            return [], None
        probed = await probed_of(self._content, source, settings=self._settings, ask=False)
        facts = FileFacts(
            asset_id=asset_id,
            path=source.path,
            media_type=asset.media_type,
            duration_ms=asset.duration_ms or 0,
            video_duration_ms=asset.video_duration_ms,
            width=asset.width or 0,
            height=asset.height or 0,
            fps=asset.fps or 0.0,
            size_bytes=source.location.size_bytes or asset.size_bytes or 0,
            vcodec=asset.vcodec,
            duration_seconds=probed.duration_seconds,
            again=again,
        )
        requests: list[FrameRequest] = []
        for product in products:
            if product.frames is None:
                continue
            requests.extend(await product.frames(facts))
        return requests, facts

    @staticmethod
    def _time_limit(facts: FileFacts, rates: ReadRates | None) -> float:
        expected = 0.0
        if rates is not None and rates.decode_fps > 0:
            frames = facts.duration_ms / 1000 * (facts.fps or 30.0)
            scale = max(1.0, facts.width * facts.height / media.REFERENCE_PIXELS)
            expected = frames * scale / rates.decode_fps
        return max(DECODE_TIME_FLOOR_SECONDS, expected * 4)
