# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import os
import tempfile
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np

from sift.kernel import lanes, media
from sift.kernel import sampling as sampler
from sift.kernel.config import Settings
from sift.kernel.content import (
    Asset,
    ContentStore,
    VerdictProduct,
    hashing,
    perceptual,
)
from sift.kernel.hardware import HardwareReport
from sift.kernel.ingress import Reason
from sift.kernel.jobs import (
    JobContext,
)
from sift.kernel.jobs.failure_words import why_left_out
from sift.kernel.jobs.frames_read import frames_read
from sift.kernel.log import get_logger, timing_hook
from sift.kernel.long_paths import system_path
from sift.kernel.media import (
    MissingAsset,
    NoReadableCopy,
    Source,
    moments_to_files,
    raw_moments,
    resolve_decodable,
)
from sift.kernel.ml import steps
from sift.kernel.ml.steps import Step, StepFailed
from sift.kernel.subprocess import Priority, TookTooLong
from sift.slices.media_jobs import ffmpeg, tuning
from sift.slices.media_jobs.job_types import (
    _GIF,
    _IMAGE,
    FINGERPRINT_FILE,
    FINGERPRINT_FOR_STASH_BOXES,
    SettlingJobs,
)
from sift.slices.media_jobs.shared import Unusable, _asset_id, undecodable

log = get_logger(__name__)

FRAME_HASHES = Step("sift.slices.media_jobs.fingerprinting", "frame_hashes")
SCENE_HASH = Step("sift.slices.media_jobs.fingerprinting", "scene_hash")


def fingerprint_requests(probed: ffmpeg.Probed) -> list[media.FrameRequest]:
    size = perceptual.HASH_FRAME_SIZE
    span = sampler.picture_span(probed.duration_ms, probed.video_duration_ms)
    requests: list[media.FrameRequest] = [
        media.RawFrames(
            moments=tuple(ffmpeg.hash_frame_moment(at) for at in sampler.hash_frames(span)),
            filters=ffmpeg.hash_frame_filter(size),
            pixel_format=ffmpeg.HASH_PIXEL_FORMAT,
            frame_bytes=size * size,
        )
    ]
    if probed.duration_seconds:
        requests.append(
            media.FrameFiles(
                moments=tuple(
                    ffmpeg.stash_box_moment(at)
                    for at in perceptual.scene_frame_times(probed.duration_seconds)
                ),
                filters=ffmpeg.stash_box_filter(perceptual.SCENE_SHOT_WIDTH),
                suffix=".bmp",
                output=ffmpeg.STASH_BOX_OUTPUT,
            )
        )
    return requests


def still_request() -> media.RawFrames:
    size = perceptual.HASH_FRAME_SIZE
    return media.RawFrames(
        moments=(ffmpeg.hash_frame_moment(0),),
        filters=ffmpeg.hash_frame_filter(size),
        pixel_format=ffmpeg.HASH_PIXEL_FORMAT,
        frame_bytes=size * size,
    )


async def probed_of(
    store: ContentStore, source: Source, *, settings: Settings, ask: bool = True
) -> ffmpeg.Probed:
    if source.asset.media_type == _IMAGE:
        return ffmpeg.parse_probe({})
    body = await store.kept_probe(source.asset.id)
    payload: dict[str, object] = {}
    if body is not None:
        try:
            payload = ffmpeg.read_kept_probe(body)
        except ValueError as error:
            log.info(
                "fingerprint.kept_probe_unreadable", asset_id=source.asset.id, detail=str(error)
            )
    probed = ffmpeg.parse_probe(payload)
    if probed.vcodec is None:
        if not ask:
            return probed
        payload = await ffmpeg.run_json(
            ffmpeg.probe_args(source.path, settings=settings), reads=source.path
        )
        probed = ffmpeg.parse_probe(payload)
    await media.remember_reading(source.path, payload)
    return probed


@asynccontextmanager
async def _read_once(
    source: Source, probed: ffmpeg.Probed, *, settings: Settings
) -> AsyncIterator[None]:
    if source.asset.media_type in (_IMAGE, _GIF):
        yield
        return
    already = media.prepared_now()
    try:
        planned = fingerprint_requests(probed)
    except ValueError as error:
        log.info("fingerprint.read_unplanned", asset_id=source.asset.id, detail=str(error))
        planned = []
    wanted = [one for one in planned if already is None or not already.holds(source.path, one)]
    shape = media.choose_read_shape(
        moments=sum(len(one.moments) for one in wanted),
        duration_seconds=probed.duration_seconds or 0.0,
        fps=probed.fps or 0.0,
        width=probed.width or 0,
        height=probed.height or 0,
        size_bytes=0,
        codec=probed.vcodec,
        rates=None,
    )
    if shape is not media.ReadShape.DECODE_ONCE:
        yield
        return
    with tempfile.TemporaryDirectory(prefix="sift-fingerprints-") as workspace:
        frames: media.PreparedFrames | None = None
        try:
            with timing_hook("fingerprint.decode_once", asset_id=source.asset.id):
                frames = await media.decode_once(
                    source.path,
                    wanted,
                    workspace=Path(workspace),
                    settings=settings,
                    time_limit=tuning.SUBPROCESS_TIMEOUT_SECONDS,
                )
        except media.FFmpegError as error:
            log.info("fingerprint.decode_refused", asset_id=source.asset.id, detail=str(error))
        if frames is None:
            yield
            return
        with media.prepared(already.merged(frames) if already is not None else frames):
            yield


async def _no_fingerprints(store: ContentStore, asset_id: str, refused: Unusable) -> None:
    await store.record_verdict(
        asset_id,
        VerdictProduct.FINGERPRINTS,
        code=refused.code,
        reason=str(refused),
        transient=refused.transient,
    )


async def _fingerprint(
    source: Source, probed: ffmpeg.Probed, *, settings: Settings
) -> tuple[str | None, str | None]:
    if source.asset.media_type == _IMAGE:
        frame = await _grey_frame(source.path, 0, settings=settings)
        (one,) = await _hashes_of([frame])
        return one, None

    hashes: list[str | None]
    if source.asset.media_type == _GIF:
        hashes = await _gif_frame_hashes(source.path, settings=settings)
    else:
        timestamps = sampler.hash_frames(
            sampler.picture_span(probed.duration_ms, probed.video_duration_ms)
        )
        frames = await _grey_frames(source.path, timestamps, settings=settings)
        hashes = await _hashes_of(frames)

    filled = _hold_the_last_frame(hashes)
    if filled is None:
        return None, None
    return filled[0], perceptual.videohash(filled)


async def _video_phash(source: Source, probed: ffmpeg.Probed, *, settings: Settings) -> str | None:
    if not probed.duration_seconds:
        return None

    try:
        moments = [
            ffmpeg.stash_box_moment(at)
            for at in perceptual.scene_frame_times(probed.duration_seconds)
        ]
        with tempfile.TemporaryDirectory(prefix="sift-stash-box-") as workspace:
            files = await moments_to_files(
                source.path,
                moments,
                into=Path(workspace),
                suffix=".bmp",
                filters=ffmpeg.stash_box_filter(perceptual.SCENE_SHOT_WIDTH),
                output=ffmpeg.STASH_BOX_OUTPUT,
                settings=settings,
                time_limit=tuning.SUBPROCESS_TIMEOUT_SECONDS,
                raise_unread=True,
            )
            if any(one is None for one in files):
                return None
            answer = await _ask(
                SCENE_HASH, None, {"files": [str(one) for one in files if one is not None]}
            )
        if "unread" in answer:
            raise OSError(str(answer["unread"]))
        return None if answer["hash"] is None else str(answer["hash"])
    except ValueError as exc:
        log.warning("probe.no_stash_box_fingerprint", asset_id=source.asset.id, reason=str(exc))
        return None


def _hold_the_last_frame(hashes: list[str | None]) -> list[str] | None:
    if not any(hashes):
        return None

    filled = list(hashes)
    last: str | None = None
    for index, value in enumerate(filled):
        if value is None:
            filled[index] = last
        else:
            last = value

    first = next(value for value in filled if value is not None)
    return [value if value is not None else first for value in filled]


async def _gif_frame_hashes(path: Path, *, settings: Settings) -> list[str | None]:
    size = perceptual.HASH_FRAME_SIZE
    stream = await media.moving_stream_of(path, settings=settings, priority=Priority.BACKGROUND)
    raw = await ffmpeg.run(
        ffmpeg.all_frames_args(path, size=size, settings=settings, stream=stream),
        capture=True,
        reads=path,
    )
    stride = size * size
    count = len(raw) // stride
    if count == 0:
        return [None] * sampler.MAX_FRAMES
    picked = (i * count // sampler.MAX_FRAMES for i in range(sampler.MAX_FRAMES))
    return await _hashes_of([raw[at * stride : (at + 1) * stride] for at in picked])


async def _ask(step: Step, picture: steps.Picture, params: dict[str, Any]) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(steps.POOL.run, step, picture, params)
    except StepFailed as error:
        if error.kind == "ValueError":
            raise ValueError(error.message) from error
        raise


async def _hashes_of(frames: Sequence[media.Pixels | None]) -> list[str | None]:
    present = [frame for frame in frames if frame]
    if not present:
        return [None] * len(frames)
    joined = np.frombuffer(b"".join(present), dtype=np.uint8)
    answer = await _ask(
        FRAME_HASHES, steps.picture_frame(joined), {"lengths": [len(one) for one in present]}
    )
    hashes = iter(str(one) for one in answer["hashes"])
    return [next(hashes) if frame else None for frame in frames]


async def _grey_frames(
    path: Path, timestamps: Sequence[int], *, settings: Settings
) -> list[media.Pixels | None]:
    size = perceptual.HASH_FRAME_SIZE
    return await raw_moments(
        path,
        [ffmpeg.hash_frame_moment(at) for at in timestamps],
        filters=ffmpeg.hash_frame_filter(size),
        pixel_format=ffmpeg.HASH_PIXEL_FORMAT,
        frame_bytes=size * size,
        settings=settings,
        time_limit=tuning.SUBPROCESS_TIMEOUT_SECONDS,
        raise_unread=True,
    )


async def _grey_frame(path: Path, timestamp_ms: int, *, settings: Settings) -> media.Pixels | None:
    (frame,) = await _grey_frames(path, [timestamp_ms], settings=settings)
    return frame


def _has_any_fingerprint(asset: Asset) -> bool:
    return any(one for one in (asset.phash, asset.videohash, asset.oshash, asset.video_phash))


def _has_its_fingerprints(asset: Asset) -> bool:
    version = asset.fingerprint_version
    if version is not None and version < perceptual.FINGERPRINT_VERSION:
        return False
    if asset.media_type == _IMAGE:
        return asset.phash is not None
    if asset.media_type == _GIF:
        return asset.videohash is not None
    return None not in (asset.phash, asset.videohash, asset.oshash, asset.video_phash)


def _from(skip: int, *, wrote: bool) -> dict[str, int | bool]:
    return {**({"skip": skip} if skip else {}), **({WROTE: True} if wrote else {})}


WROTE = "wrote"


def _may_step_over(skipped: int) -> bool:
    return skipped < tuning.FINGERPRINT_SKIP_PAGES * tuning.FINGERPRINT_BATCH


def _frames_of(asset: Asset | None) -> int:
    if asset is None or asset.media_type in (_IMAGE, _GIF):
        return 1
    return frames_read(FINGERPRINT_FILE, None, asset.duration_ms)


async def fingerprint_stash_box(
    context: JobContext,
    *,
    settings: Settings,
    hardware: HardwareReport,
    settles_into: SettlingJobs = (),
) -> None:
    store = context.content
    skipped = int(context.payload.get("skip", 0) or 0)
    wrote = context.payload.get(WROTE) is True
    ids = await store.unfingerprinted(tuning.FINGERPRINT_BATCH, skip=skipped)
    if not ids:
        if wrote:
            await context.queue.settle_into(settles_into)
        return

    log.info("stash_box.backfill_start", count=len(ids), skip=skipped)
    fingerprinted = 0
    recorded = 0
    frames = 0
    for index, asset_id in enumerate(ids):
        await context.raise_if_canceled()
        await context.set_progress(index / len(ids))
        outcome = await fingerprint_one(store, asset_id, settings=settings)
        if outcome is not None:
            recorded += 1
            fingerprinted += outcome
            frames += _frames_of(await store.get(asset_id))

    await context.set_progress(1.0)
    await context.set_units(recorded, frames=frames)
    log.info(
        "stash_box.backfill_done", read=len(ids), recorded=recorded, fingerprinted=fingerprinted
    )
    await _after_the_page(
        context,
        page=len(ids),
        skipped=skipped,
        recorded=recorded,
        wrote=wrote or recorded > 0,
        settles_into=settles_into,
    )


async def _after_the_page(
    context: JobContext,
    *,
    page: int,
    skipped: int,
    recorded: int,
    wrote: bool,
    settles_into: SettlingJobs,
) -> None:
    if page == tuning.FINGERPRINT_BATCH and recorded > 0:
        await context.queue.enqueue_when_settled(
            FINGERPRINT_FOR_STASH_BOXES,
            _from(skipped + page - recorded, wrote=wrote),
            priority=context.hands_out_at,
        )
    elif recorded == 0 and page == tuning.FINGERPRINT_BATCH and _may_step_over(skipped):
        log.info("stash_box.backfill_stepped_over", skipped=skipped, count=page)
        await context.queue.enqueue_when_settled(
            FINGERPRINT_FOR_STASH_BOXES,
            _from(skipped + page, wrote=wrote),
            priority=context.hands_out_at,
        )
    elif wrote:
        await context.queue.settle_into(settles_into)


async def fingerprint_one(
    store: ContentStore,
    asset_id: str,
    *,
    settings: Settings,
    arriving: bool = False,
    has_retries: bool = False,
    source: Source | None = None,
) -> bool | None:
    written, refused = await _fingerprint_one(
        store,
        asset_id,
        settings=settings,
        arriving=arriving,
        has_retries=has_retries or arriving,
        source=source,
    )
    if has_retries and refused is not None:
        raise _in_the_files_words(refused) from refused
    return written


def _in_the_files_words(refused: Unusable) -> Unusable:
    return Unusable(why_left_out(refused.code, str(refused)), reason=refused.reason)


async def _fingerprint_one(
    store: ContentStore,
    asset_id: str,
    *,
    settings: Settings,
    arriving: bool,
    has_retries: bool,
    source: Source | None,
) -> tuple[bool | None, Unusable | None]:
    if source is None:
        try:
            source = await resolve_decodable(store, asset_id, settings=settings)
        except (MissingAsset, NoReadableCopy):
            if has_retries:
                raise
            return None, None

    video = source.asset.media_type not in (_IMAGE, _GIF)
    try:
        measured = await _measured(store, source, settings=settings)
    except (ffmpeg.FFmpegError, OSError, hashing.FileStillChanging) as exc:
        if has_retries:
            raise
        await _left_for_the_next_pass(store, asset_id, exc)
        return None, None
    if isinstance(measured, Unusable):
        await _unreadable(store, asset_id, source, measured, arriving=arriving, video=video)
        return False, measured

    frame, whole, exact, scene = measured
    if video and exact is None:
        exact = ""
    await store.record_fingerprints(
        asset_id,
        phash=frame,
        videohash=(
            None if source.asset.media_type == _IMAGE else (whole if whole is not None else "")
        ),
        oshash=exact,
        video_phash=(scene if scene is not None else "") if video else None,
        name=source.asset.title or source.location.filename or source.asset.original_filename,
        arriving=arriving,
    )
    return scene is not None, None


class _Measured(NamedTuple):
    frame: str
    whole: str | None
    exact: str | None
    scene: str | None


async def _measured(
    store: ContentStore, source: Source, *, settings: Settings
) -> _Measured | Unusable:
    first = await _looked_at(store, source, settings=settings)
    if not isinstance(first, Unusable) or first.reason is Reason.FORMAT_NOT_PROCESSED:
        return first
    if source.asset.media_type in (_IMAGE, _GIF):
        size = (await lanes.read(source.path, partial(os.stat, system_path(source.path)))).st_size
        await hashing.whole_digest_of(source.path, size)
    with media.prepared(media.PreparedFrames()):
        return await _looked_at(store, source, settings=settings)


async def _looked_at(
    store: ContentStore, source: Source, *, settings: Settings
) -> _Measured | Unusable:
    video = source.asset.media_type not in (_IMAGE, _GIF)
    try:
        probed = await probed_of(store, source, settings=settings)
        async with _read_once(source, probed, settings=settings):
            frame, whole = await _fingerprint(source, probed, settings=settings)
            exact = await hashing.oshash_file(source.path) if video else None
            scene = await _video_phash(source, probed, settings=settings) if video else None
    except ffmpeg.FFmpegError as exc:
        if not media.refuses_the_bytes(str(exc)):
            raise
        return undecodable(exc)
    if frame is None:
        return Unusable("no frame of this file could be decoded")
    return _Measured(frame, whole, exact, scene)


async def _left_for_the_next_pass(store: ContentStore, asset_id: str, exc: Exception) -> None:
    log.warning("stash_box.read_failed", asset_id=asset_id, reason=str(exc))
    out_of_time = isinstance(exc.__cause__, TookTooLong)
    await store.record_verdict(
        asset_id,
        VerdictProduct.FINGERPRINTS,
        code="timed_out" if out_of_time else "unreadable",
        reason="Sift couldn't open this file right now.",
        transient=True,
    )


async def _unreadable(
    store: ContentStore,
    asset_id: str,
    source: Source,
    refused: Unusable,
    *,
    arriving: bool,
    video: bool,
) -> None:
    await _no_fingerprints(store, asset_id, refused)
    if arriving or _has_any_fingerprint(source.asset):
        log.info("stash_box.refused_kept", asset_id=asset_id, reason=str(refused))
        return
    log.warning("stash_box.unreadable", asset_id=asset_id, reason=str(refused))
    await store.record_fingerprints(
        asset_id,
        phash="",
        videohash="" if source.asset.media_type != _IMAGE else None,
        oshash="" if video else None,
        video_phash="" if video else None,
        name=source.asset.title or source.location.filename or source.asset.original_filename,
        arriving=arriving,
    )


async def fingerprint_arrival(
    context: JobContext, *, settings: Settings, settles_into: SettlingJobs = ()
) -> None:
    asset_id = _asset_id(context)
    asset = await context.content.get(asset_id)
    if asset is None:
        raise MissingAsset
    if _has_its_fingerprints(asset):
        log.info("probe.fingerprints_already_kept", asset_id=asset_id)
        return
    with timing_hook("fingerprint.file", asset_id=asset_id, media_type=asset.media_type):
        _written, refused = await _fingerprint_one(
            context.content,
            asset_id,
            settings=settings,
            arriving=True,
            has_retries=True,
            source=None,
        )
    if refused is not None:
        raise _in_the_files_words(refused) from refused
    await context.queue.settle_into(settles_into)
    await context.set_progress(1.0)
