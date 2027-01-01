# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import os
import struct
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any

from sift.kernel import heif, lanes, media, mp4
from sift.kernel.config import Settings
from sift.kernel.content import (
    Asset,
    ContentStore,
    ProbeKeep,
)
from sift.kernel.hardware import HardwareReport
from sift.kernel.ingress import (
    IngressRejected,
    IngressResult,
    Kind,
    Origin,
    verify_decodable,
    verify_ingress,
    verify_probed,
)
from sift.kernel.jobs import (
    BACKGROUND_PRIORITY,
    JobCanceled,
    JobContext,
    JobQueue,
    JobSwitchedOff,
    in_claim_order,
)
from sift.kernel.jobs.failure_words import why_left_out
from sift.kernel.log import get_logger, timing_hook
from sift.kernel.long_paths import system_path, write_bytes
from sift.kernel.media import (
    MissingAsset,
    NoReadableCopy,
    Source,
    resolve_decodable,
)
from sift.kernel.ml import steps
from sift.kernel.ml.steps import Step
from sift.slices.media_jobs import ffmpeg, tuning
from sift.slices.media_jobs.fingerprints import _has_its_fingerprints
from sift.slices.media_jobs.job_types import (
    _DERIVATIVE_JOBS,
    _GIF,
    _IMAGE,
    _PICTURE_KINDS,
    FINGERPRINT_FILE,
    FINGERPRINT_FOR_STASH_BOXES,
    KEEP_PROBES,
    PROBE,
    RECLASSIFY,
    THUMBNAIL,
    FollowOnJobs,
    FollowOnPayloads,
    SettlingJobs,
    ShouldGenerate,
)
from sift.slices.media_jobs.shared import Unusable, _asset_id, _made_for

log = get_logger(__name__)

WORST_GAP = Step("sift.slices.media_jobs.interleave", "worst_gap")


async def probe(
    context: JobContext,
    *,
    settings: Settings,
    hardware: HardwareReport,
    should_generate: ShouldGenerate | None = None,
    follow_on: FollowOnJobs = (),
    follow_on_payloads: FollowOnPayloads | None = None,
    settles_into: SettlingJobs = (),
) -> None:
    asset_id = _asset_id(context)
    if context.payload.get(NEW_FILE):
        context.arrived(1)
    store = context.content
    source = await resolve_decodable(store, asset_id, settings=settings)

    with timing_hook("probe.verify", asset_id=asset_id):
        checked, answer = await _verified(source, settings=settings)

    if await _sent_back_to_the_classifier(context, asset_id, source, checked):
        return

    probed, keep = await _read_and_keep(source, asset_id, settings=settings, answer=answer)

    if context.called_off():
        raise JobCanceled(f"job {context.job.id} was stopped while its file was read")

    scan_only = bool(context.payload.get("scan_only"))

    already_hashed = _has_its_fingerprints(source.asset)
    gap = await _interleave_gap(source, asset_id)
    updated = await _record_reading(
        store, asset_id, source=source, checked=checked, probed=probed, gap=gap, keep=keep
    )

    children: list[tuple[str, dict[str, Any]]] = [(THUMBNAIL, {"asset_id": asset_id})]

    if scan_only:
        await _enqueue_children(context, children)
        await _ask_for_the_skipped_fingerprints(
            context, asset_id, already_hashed=already_hashed, should_generate=should_generate
        )
        return

    children += await _hand_out(
        asset_id,
        updated,
        already_hashed=already_hashed,
        should_generate=should_generate,
        follow_on=follow_on,
        follow_on_payloads=follow_on_payloads,
    )
    await _enqueue_children(context, children)
    await _settle(context, settles_into=settles_into, should_generate=should_generate)


async def _enqueue_children(
    context: JobContext, children: list[tuple[str, dict[str, Any]]]
) -> None:
    await context.queue.enqueue_children(context.job.id, children, priority=context.hands_out_at)


async def _sent_back_to_the_classifier(
    context: JobContext, asset_id: str, source: Source, checked: IngressResult
) -> bool:
    if str(checked.media.kind) != source.asset.media_type:
        log.warning(
            "probe.kind_refuted",
            asset_id=asset_id,
            stored=source.asset.media_type,
            read=str(checked.media.kind),
            mime=checked.media.mime,
        )
        await context.content.send_to_classifier(asset_id)
        await context.queue.enqueue_when_settled(RECLASSIFY, priority=BACKGROUND_PRIORITY)
        return True
    return False


async def _read_and_keep(
    source: Source, asset_id: str, *, settings: Settings, answer: dict[str, Any] | None = None
) -> tuple[ffmpeg.Probed, ProbeKeep]:
    with timing_hook("probe.metadata", asset_id=asset_id):
        payload, probed = await _reading_of(source, settings=settings, answer=answer)
        keep = ProbeKeep(
            body=ffmpeg.probe_body(payload), tool=await ffmpeg.probe_tool(settings=settings)
        )
    if _described(source) == source.path:
        await media.remember_reading(source.path, payload)
    return probed, keep


async def _interleave_gap(source: Source, asset_id: str) -> int | None:
    if source.asset.media_type in (_IMAGE, _GIF):
        return None
    with timing_hook("probe.interleave", asset_id=asset_id):
        index = await lanes.read(source.path, lambda: _index_of(source.path))
        return None if index is None else await asyncio.to_thread(_walked, index)


def _index_of(path: Path) -> bytes | None:
    try:
        found = mp4.index_box(path, os.stat(system_path(path)).st_size)
    except (mp4.Malformed, OSError, struct.error, ValueError):
        log.debug("interleave.unreadable", path=str(path))
        return None
    return None if found is None else found[0]


def _walked(index: bytes) -> int | None:
    with tempfile.TemporaryDirectory(prefix="sift-index-") as scratch:
        held = Path(scratch) / "index"
        write_bytes(held, index)
        gap = steps.POOL.run(WORST_GAP, None, {"path": str(held)})["gap"]
    return None if gap is None else int(gap)


async def _record_reading(
    store: ContentStore,
    asset_id: str,
    *,
    source: Source,
    checked: IngressResult,
    probed: ffmpeg.Probed,
    gap: int | None,
    keep: ProbeKeep,
) -> Asset:
    mime = checked.media.mime if checked.media.mime != source.asset.mime else None

    updated = await store.record_probe(
        asset_id,
        keep_fingerprints=True,
        width=probed.width,
        height=probed.height,
        duration_ms=_duration_of(source, probed),
        fps=probed.fps,
        # quirk: ffprobe lists every container that could open a file, not the one it is
        container=checked.media.name,
        vcodec=probed.vcodec,
        acodec=probed.acodec,
        bit_depth=probed.bit_depth,
        color_transfer=probed.color_transfer or "",
        mime=mime,
        interleave_gap=gap,
        audio_channels=probed.audio_channels,
        audio_sample_rate=probed.audio_sample_rate,
        video_duration_ms=_picture_length_of(source.asset.media_type, probed),
        keep=keep,
    )
    if updated is None:
        raise MissingAsset
    return updated


async def _ask_for_the_skipped_fingerprints(
    context: JobContext,
    asset_id: str,
    *,
    already_hashed: bool,
    should_generate: ShouldGenerate | None,
) -> None:
    if already_hashed:
        log.info("probe.fingerprints_already_kept", asset_id=asset_id)
    elif should_generate is None or await should_generate(FINGERPRINT_FOR_STASH_BOXES, asset_id):
        try:
            await context.queue.enqueue_when_settled(
                FINGERPRINT_FOR_STASH_BOXES, priority=BACKGROUND_PRIORITY
            )
        except JobSwitchedOff:
            log.info(
                "media.settling_skipped",
                job_type=FINGERPRINT_FOR_STASH_BOXES,
                reason="switched off",
            )


async def _hand_out(
    asset_id: str,
    updated: Asset,
    *,
    already_hashed: bool,
    should_generate: ShouldGenerate | None,
    follow_on: FollowOnJobs,
    follow_on_payloads: FollowOnPayloads | None,
) -> list[tuple[str, dict[str, Any]]]:
    wanted = [job for job in (*_DERIVATIVE_JOBS, *follow_on) if job != THUMBNAIL]
    wanted.append(FINGERPRINT_FILE)

    children: list[tuple[str, dict[str, Any]]] = []
    for job_type in in_claim_order(wanted):
        kind = _PICTURE_KINDS.get(job_type)
        if kind is not None and not _made_for(kind, updated):
            continue
        if should_generate is not None and not await should_generate(job_type, asset_id):
            continue
        if job_type == FINGERPRINT_FILE:
            if already_hashed:
                log.info("probe.fingerprints_already_kept", asset_id=asset_id)
                continue
            children.append((FINGERPRINT_FILE, {"asset_id": asset_id}))
            continue
        children.append(
            (job_type, {**(follow_on_payloads or {}).get(job_type, {}), "asset_id": asset_id})
        )
    return children


async def _settle(
    context: JobContext, *, settles_into: SettlingJobs, should_generate: ShouldGenerate | None
) -> None:
    for job_type in settles_into:
        if should_generate is not None and not await should_generate(job_type, None):
            continue
        try:
            await context.queue.enqueue_when_settled(job_type, priority=BACKGROUND_PRIORITY)
        except JobSwitchedOff:
            log.info("media.settling_skipped", job_type=job_type, reason="switched off")


def _whole_heif(source: Source) -> bool:
    return heif.is_heif_still(source.asset) and source.path != source.original


def _described(source: Source) -> Path:
    return source.original if _whole_heif(source) else source.path


def _reading_args(source: Source, *, settings: Settings) -> list[str]:
    return ffmpeg.probe_args(
        _described(source), settings=settings, still=source.asset.media_type == _IMAGE
    )


async def _reading_of(
    source: Source, *, settings: Settings, answer: dict[str, Any] | None = None
) -> tuple[dict[str, Any], ffmpeg.Probed]:
    whole = _whole_heif(source)
    described = _described(source)
    payload = (
        answer
        if answer is not None
        else await ffmpeg.run_json(_reading_args(source, settings=settings), reads=described)
    )
    probed = ffmpeg.parse_probe(payload)
    if whole:
        copy = ffmpeg.parse_probe(
            await ffmpeg.run_json(
                ffmpeg.probe_args(source.path, settings=settings), reads=source.path
            )
        )
        probed = replace(probed, width=copy.width, height=copy.height)
    return payload, probed


def _duration_of(source: Source, probed: ffmpeg.Probed) -> int | None:
    # quirk: ffmpeg reads a photograph as a one-frame video of 0.04 seconds
    return None if source.asset.media_type == _IMAGE else probed.duration_ms


def _picture_length_of(media_type: str, probed: ffmpeg.Probed) -> int | None:
    if media_type == _IMAGE:
        return None
    return probed.video_duration_ms or 0


async def _verified(
    source: Source, *, settings: Settings
) -> tuple[IngressResult, dict[str, Any] | None]:
    answer: dict[str, Any] | None = None
    try:
        async with lanes.reading(source.original):
            checked = await lanes.read(
                source.original,
                lambda: verify_ingress(source.original, origin=Origin.SCAN, settings=settings),
            )
            if _read_with_the_check(source, checked):
                answer = await verify_probed(
                    checked, _reading_args(source, settings=settings), settings=settings
                )
            else:
                await verify_decodable(checked, settings=settings)
    except IngressRejected as exc:
        said = why_left_out(exc.reason.value, str(exc), exc.detected)
        raise Unusable(said, reason=exc.reason) from exc
    return checked, answer


def _read_with_the_check(source: Source, checked: IngressResult) -> bool:
    return (
        source.asset.media_type in (_IMAGE, Kind.VIDEO.value)
        and str(checked.media.kind) == source.asset.media_type
        and checked.media.name != "webp-animated"
        and _described(source) == source.original
    )


async def keep_probes(
    context: JobContext,
    *,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    from sift.kernel import jpeg_turn

    store = context.content
    ids = await store.assets_lacking_probe_rows(tuning.STAMP_BATCH)
    if not ids:
        return

    log.info("probe.keep_start", count=len(ids))
    kept = 0
    for index, asset_id in enumerate(ids):
        await context.raise_if_canceled()
        await context.set_progress(index / len(ids))
        try:
            source = await resolve_decodable(store, asset_id, settings=settings)
        except (MissingAsset, NoReadableCopy):
            continue

        photograph = jpeg_turn.needs_a_look(source.asset)
        turned = photograph and source.path != source.original
        if photograph and not turned and await store.probe_still_current(asset_id):
            kept += 1
            continue

        tool = await ffmpeg.probe_tool(settings=settings)
        try:
            payload, probed = await _reading_of(source, settings=settings)
        except (ffmpeg.FFmpegError, OSError) as exc:
            log.warning("probe.keep_unreadable", asset_id=asset_id, reason=str(exc))
            await store.keep_probe(asset_id, ProbeKeep(body=ffmpeg.probe_body({}), tool=tool))
            kept += 1
            continue

        await store.keep_probe(
            asset_id,
            ProbeKeep(body=ffmpeg.probe_body(payload), tool=tool),
            audio_channels=probed.audio_channels,
            audio_sample_rate=probed.audio_sample_rate,
            video_duration_ms=_picture_length_of(source.asset.media_type, probed),
            width=probed.width,
            height=probed.height,
        )
        kept += 1
        if turned:
            await context.queue.enqueue(THUMBNAIL, {"asset_id": asset_id}, dedupe=True)
            log.info("probe.turned_as_the_browser_draws", asset_id=asset_id)

    await context.set_progress(1.0)
    log.info("probe.keep_done", looked_at=len(ids), kept=kept)

    if len(ids) == tuning.STAMP_BATCH and kept > 0:
        await context.queue.enqueue_when_settled(KEEP_PROBES, delay=tuning.STAMP_SETTLE_SECONDS)


async def read_unread(context: JobContext, *, settings: Settings, hardware: HardwareReport) -> None:
    del settings, hardware
    store = context.content
    offset = 0
    handed = 0
    already = 0
    while True:
        await context.raise_if_canceled()
        ids = await store.unread_page(offset=offset, limit=tuning.UNREAD_BATCH)
        if not ids:
            break
        for asset_id in ids:
            if await probe_is_coming(context.queue, asset_id):
                already += 1
                continue
            await context.enqueue_child(
                PROBE, {"asset_id": asset_id, "scan_only": True}, dedupe=True
            )
            handed += 1
        offset += len(ids)
    await context.set_progress(1.0)
    log.info("probe.unread_handed_out", handed=handed, already_coming=already)


NEW_FILE = "new"


def probe_shapes(asset_id: str) -> list[dict[str, object]]:
    return [
        {"asset_id": asset_id, **scan_only, **new}
        for scan_only in ({}, {"scan_only": True})
        for new in ({}, {NEW_FILE: True})
    ]


async def probe_is_coming(queue: JobQueue, asset_id: str) -> bool:
    for shape in probe_shapes(asset_id):
        if await queue.is_live(PROBE, shape):
            return True
    return False
