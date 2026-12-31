# SPDX-License-Identifier: AGPL-3.0-or-later
"""The near-duplicate fingerprints: an arriving file's own, and the pass that fills in the rest."""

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

#: The fingerprints' arithmetic is pure Python: it runs in the preparation pool, never here.
FRAME_HASHES = Step("sift.slices.media_jobs.fingerprinting", "frame_hashes")
SCENE_HASH = Step("sift.slices.media_jobs.fingerprinting", "scene_hash")


def fingerprint_requests(probed: ffmpeg.Probed) -> list[media.FrameRequest]:
    """What a video's fingerprints read: the thirty hash frames `_fingerprint` asks for and the
    twenty-five stills `_video_phash` asks for, built from the same pieces and the same reading
    of the file, so a read made for them serves every ask."""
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
    """The frame `_fingerprint` reads of a still, as a request a reader that decodes the still for
    something else can fill (`thumbnails.thumbnail`)."""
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
    """What the probe read of this file, from the answer it kept; the tool is asked again only
    where none was kept or it holds no picture, and only if `ask`. A still's fingerprint needs
    none of it.

    The kept answer is also handed to the frame readers, so they do not ask the tool either.
    """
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
    """Decode a video once for its fingerprints, where that is cheaper than seeking each moment.

    A seek decodes from the keyframe before its moment, so fifty-five seeks into a short clip
    decode most of it fifty-five times; `media.choose_read_shape` weighs that against one decode.
    What the task already prepared is not read again. Inside, the fingerprints ask exactly as
    they would without it and are served the same frames; a decode the tool refuses leaves them
    to seek.
    """
    if source.asset.media_type in (_IMAGE, _GIF):
        yield
        return
    already = media.prepared_now()
    try:
        planned = fingerprint_requests(probed)
    except ValueError as error:
        # A moment the plan cannot place is one the asks cannot place either; they say so.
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
            # The asks seek, as they would have without this, and meet whatever the tool said.
            log.info("fingerprint.decode_refused", asset_id=source.asset.id, detail=str(error))
        if frames is None:
            yield
            return
        with media.prepared(already.merged(frames) if already is not None else frames):
            yield


async def _no_fingerprints(store: ContentStore, asset_id: str, refused: Unusable) -> None:
    """Write down that this file cannot be fingerprinted, in the decoder's own words.

    Filed under its own product: the file page says it, and `unfingerprinted` stops offering it.
    """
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
    """The near-duplicate fingerprints: one for a frame, one for the whole thing.

    A still gets a frame fingerprint and no video one (there is no timeline to walk), and the
    two are different lengths on purpose, so nothing can compare a photograph to a video.
    """
    if source.asset.media_type == _IMAGE:
        frame = await _grey_frame(source.path, 0, settings=settings)
        (one,) = await _hashes_of([frame])
        return one, None

    hashes: list[str | None]
    if source.asset.media_type == _GIF:
        # A GIF cannot seek cheaply, so its thirty frames come from one decode, not thirty.
        hashes = await _gif_frame_hashes(source.path, settings=settings)
    else:
        # Thirty moments from one process, a moment that read nothing kept in its place. Across the
        # picture, not the file (see `sampler.picture_span`); the stash-box grid below divides the
        # file's length, because that is what other people's software divides.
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
    """The whole-video fingerprint the public stash-boxes match on. None if it cannot be built.

    Twenty-five stills at moments from the running time, as a grid reduced to one number. No
    running time, or a still that reads back nothing, is no fingerprint rather than a wrong one.
    Nothing here fails the caller but a refusal of the bytes, or a read that failed.
    """
    if not probed.duration_seconds:
        return None

    try:
        # Twenty-five stills from ONE process, each written as its own file and read back in order.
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
    """Fill in the moments that read back nothing, so the fingerprint is always the same length.

    A seek past a file's real end returns nothing, and a shorter fingerprint compares to nothing.
    A gap holds the previous frame's hash, leading gaps the first that read: deterministic, so two
    copies of one file agree. None if nothing read at all.
    """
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
    """The fingerprint frames of a GIF, read in one decode instead of thirty seeks.

    Decoded once to grey squares, MAX_FRAMES of them taken evenly by POSITION (a raw frame carries
    no timestamp). Every picked index is in range for a non-empty decode, so there are no gaps.
    """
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
    """A fingerprint step's answer from the preparation pool, waited for off the loop. An error
    the step raised is raised here as the same kind where the callers name it."""
    try:
        return await asyncio.to_thread(steps.POOL.run, step, picture, params)
    except StepFailed as error:
        if error.kind == "ValueError":
            raise ValueError(error.message) from error
        raise


async def _hashes_of(frames: Sequence[media.Pixels | None]) -> list[str | None]:
    """Each frame's fingerprint, None where there is no frame, from one ask: the frames cross as
    one block, the pure-Python arithmetic runs in a preparation process."""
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
    """The frames at these moments, each reduced to what the fingerprint reads, in order. None
    where there is nothing there (a seek past the last frame; see `media.raw_moments`); a read that
    failed raises."""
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
    """One frame, reduced to what the fingerprint reads. None if there is nothing there. The
    one-moment form of `_grey_frames`, for a still."""
    (frame,) = await _grey_frames(path, [timestamp_ms], settings=settings)
    return frame


def _has_any_fingerprint(asset: Asset) -> bool:
    """Whether this file carries any fingerprint that was measured, of any generation."""
    return any(one for one in (asset.phash, asset.videohash, asset.oshash, asset.video_phash))


def _has_its_fingerprints(asset: Asset) -> bool:
    """Whether this file already carries every fingerprint a full probe would write for it.

    Per media type, all of them rather than some, and of the generation in use: a row below
    `perceptual.FINGERPRINT_VERSION` holds values the arithmetic in use would not produce.
    """
    version = asset.fingerprint_version
    if version is not None and version < perceptual.FINGERPRINT_VERSION:
        return False
    if asset.media_type == _IMAGE:
        return asset.phash is not None
    if asset.media_type == _GIF:
        return asset.videohash is not None
    return None not in (asset.phash, asset.videohash, asset.oshash, asset.video_phash)


def _from(skip: int, *, wrote: bool) -> dict[str, int | bool]:
    """The fingerprint chain's payload for a page after the first: how many files it left behind,
    which it is not to meet again, and whether any page has written."""
    return {**({"skip": skip} if skip else {}), **({WROTE: True} if wrote else {})}


#: In a page's payload: an earlier page of this chain recorded something, so what reads the
#: fingerprints is asked for at the end whatever the last page did.
WROTE = "wrote"


def _may_step_over(skipped: int) -> bool:
    """Whether the chain has any of its walk left. See `tuning.FINGERPRINT_SKIP_PAGES`."""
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
    """Give every near-duplicate fingerprint to every file that is missing one.

    A library from before the fingerprints, and every file a scan-only read did not fingerprint.
    All four from one decode, a batch at a time, each batch asking for the next when the queue is
    quiet, so it is a row somebody can watch and cancel. `settles_into` is what reads the
    fingerprints (the duplicate sweep), asked for once the chain has written its last page.
    """
    store = context.content
    # WHERE IN THE LIST TO START, only ever the pass stepping over its own stuck head. In the
    # payload rather than stored: anything that asks for the pass afresh reads from the beginning,
    # which is what makes a drive coming back fix itself.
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
    # As many files' work, not one's: what a file costs is read from it.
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
    """Ask for the chain's next page (at the chain's own urgency, read from the row), step over a
    stuck one, or ask for what reads the result."""
    # **`recorded` is what makes this terminate, and a full batch alone is not**: a file on a
    # drive that is not plugged in stays in the work list, so the next page would be the same page.
    if page == tuning.FINGERPRINT_BATCH and recorded > 0:
        # What this page recorded has left the work list; what it could not read is stepped over,
        # so no file is read twice by one chain.
        await context.queue.enqueue_when_settled(
            FINGERPRINT_FOR_STASH_BOXES,
            _from(skipped + page - recorded, wrote=wrote),
            priority=context.hands_out_at,
        )
    elif recorded == 0 and page == tuning.FINGERPRINT_BATCH and _may_step_over(skipped):
        # NOTHING RECORDED, AND THERE IS MORE BEHIND IT: a drive that is away, or files the decoder
        # will never give up, which would hold every file behind them. Stepped over, within
        # `FINGERPRINT_SKIP_PAGES`; nothing is written, so a fresh request offers them again.
        log.info("stash_box.backfill_stepped_over", skipped=skipped, count=page)
        await context.queue.enqueue_when_settled(
            FINGERPRINT_FOR_STASH_BOXES,
            _from(skipped + page, wrote=wrote),
            priority=context.hands_out_at,
        )
    elif wrote:
        # The chain's last page, and the chain wrote something. The duplicate sweep probing settles into
        # ran before this chain started, so it compared fingerprints that did not exist yet.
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
    """Every near-duplicate fingerprint for one file, recorded. The unit the sweep, the Build and an
    arriving file's own job share; `arriving` is that last one's, and writes no line of history
    (see `ContentStore.record_fingerprints`). `source` is the file as a caller already resolved it.

    Whether the stash-box grid was made; a file whose bytes the decoder refuses is written down.
    A read that failed is never written as that: it raises for a job that `has_retries`, and is
    None otherwise, the file left for the next pass. That job, which is this file's alone, is also
    failed by the refusal.
    """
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
    """The refusal as a failed task says it: in the words the file's page uses."""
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
    """`fingerprint_one`, and the refusal written on the file where it could not be read."""
    if source is None:
        try:
            source = await resolve_decodable(store, asset_id, settings=settings)
        except (MissingAsset, NoReadableCopy):
            if has_retries:
                # The file's own task says so: held while its drive is away, failed where it is gone.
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
        # Too small to have an exact-file hash at all, which is also permanent: empty, not NULL.
        exact = ""
    await store.record_fingerprints(
        asset_id,
        phash=frame,
        videohash=(
            None if source.asset.media_type == _IMAGE else (whole if whole is not None else "")
        ),
        oshash=exact,
        video_phash=(scene if scene is not None else "") if video else None,
        # What the file was called at this moment, for the event the store writes, in the file
        # page's order; read off the copy just decoded rather than queried again per file.
        name=source.asset.title or source.location.filename or source.asset.original_filename,
        arriving=arriving,
    )
    return scene is not None, None


class _Measured(NamedTuple):
    """What one file gave; `exact` and `scene` are a video's only."""

    frame: str
    whole: str | None
    exact: str | None
    scene: str | None


async def _measured(
    store: ContentStore, source: Source, *, settings: Settings
) -> _Measured | Unusable:
    """The file's fingerprints, or its refusal once the decoder has refused it twice.

    A read cut short is refused in the words a damaged file is, so between the two a picture is
    read to its end, and the second look decodes afresh. A read that failed raises.
    """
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
            # Video only, as probing has it: a stash-box value for a photograph or a GIF would
            # have nothing to compare to, and a file that can never satisfy the query never
            # leaves it.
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
    """Say on the file that its read failed. Transient, so the next pass still offers it and the
    next scan reads it again."""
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
    """Write down a file the decoder refused, in the decoder's own words, every column its kind is
    asked for empty (`ContentStore.clear_verdicts` takes both back)."""
    await _no_fingerprints(store, asset_id, refused)
    # What the file already had is kept: empties would blank numbers it was given while it still
    # decoded. An arriving file's job writes no empties at all.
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
    """One arriving file's fingerprints, handed out by its read after its pictures. See
    `FINGERPRINT_FILE`.

    A file that already has them is left alone. What reads the fingerprints is asked for once they
    are written, a settle after the last file's fingerprints rather than its read. A file no
    decoder reads fails the job for good, its verdict written.
    """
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
