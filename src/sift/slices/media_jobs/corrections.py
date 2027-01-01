# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
from functools import partial

from sift.kernel import lanes
from sift.kernel.config import Settings
from sift.kernel.content import (
    ContentStore,
    VerdictProduct,
    hashing,
)
from sift.kernel.hardware import HardwareReport
from sift.kernel.ingress import (
    TRANSIENT_REASONS,
    IngressRejected,
    Origin,
    detect,
    read_ends,
    verify_ingress,
)
from sift.kernel.jobs import (
    JobContext,
)
from sift.kernel.log import get_logger
from sift.kernel.long_paths import system_path
from sift.kernel.media import (
    MissingAsset,
    NoReadableCopy,
    Source,
    resolve,
)
from sift.kernel.media_sources import InNoFolder
from sift.slices.media_jobs import tuning
from sift.slices.media_jobs.job_types import PROBE, RECLASSIFY, REIDENTIFY

log = get_logger(__name__)


async def reclassify(
    context: JobContext,
    *,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    del hardware
    store = context.content
    ids = await store.unclassified(tuning.STAMP_BATCH)
    if not ids:
        return

    log.info("classify.start", count=len(ids))
    read = 0
    changed_kind = 0
    for index, asset_id in enumerate(ids):
        await context.raise_if_canceled()
        await context.set_progress(index / len(ids))
        moved = await _reclassify_one(context, asset_id, settings=settings)
        if moved is None:
            continue
        read += 1
        changed_kind += moved

    await context.set_progress(1.0)
    log.info("classify.done", looked_at=len(ids), read=read, changed_kind=changed_kind)

    if len(ids) == tuning.STAMP_BATCH and read > 0:
        await context.queue.enqueue_when_settled(RECLASSIFY, delay=tuning.STAMP_SETTLE_SECONDS)


async def _reclassify_one(context: JobContext, asset_id: str, *, settings: Settings) -> bool | None:
    store = context.content
    try:
        source = await resolve(store, asset_id)
    except (MissingAsset, NoReadableCopy):
        return None

    try:
        head, tail, _ = await lanes.read(source.path, lambda: read_ends(source.path))
    except OSError as exc:
        log.warning("classify.unreadable", asset_id=asset_id, reason=str(exc))
        return None

    media = detect(head, tail)
    if media is None:
        log.warning("classify.refused_now", asset_id=asset_id)
    await store.reclassify(asset_id, media)
    if media is None or str(media.kind) == source.asset.media_type:
        return False
    log.info(
        "classify.moved",
        asset_id=asset_id,
        was=source.asset.media_type,
        now=str(media.kind),
        container=media.name,
    )
    await context.queue.enqueue(PROBE, {"asset_id": asset_id}, dedupe=True)
    return True


async def reidentify(context: JobContext, *, settings: Settings, hardware: HardwareReport) -> None:
    del hardware
    store = context.content
    ids = await store.legacy_identity_page(
        tuning.REIDENTIFY_BATCH, after=context.payload.get("after")
    )
    if not ids:
        return
    log.info("identity.reidentify_start", count=len(ids))
    adopted = 0
    given_up = 0
    for index, asset_id in enumerate(ids):
        await context.raise_if_canceled()
        await context.report_progress(index / len(ids))
        outcome = await _reidentify_one(store, asset_id, settings=settings)
        if outcome is None:
            given_up += 1
        else:
            adopted += outcome
    await context.set_progress(1.0)
    log.info("identity.reidentify_done", read=len(ids), adopted=adopted, given_up=given_up)
    if len(ids) == tuning.REIDENTIFY_BATCH:
        await context.queue.enqueue(REIDENTIFY, {"after": ids[-1]}, dedupe=True)


async def _swapped_since_recorded(store: ContentStore, source: Source) -> bool:
    place = source.location
    now = await lanes.ask(source.original, partial(os.stat, system_path(source.original)))
    if place.size_bytes is not None and now.st_size != place.size_bytes:
        return True
    if place.mtime is None or source.original != await store.container_path_of(place):
        return False
    return int(now.st_mtime) != place.mtime


async def _reidentify_one(store: ContentStore, asset_id: str, *, settings: Settings) -> int | None:
    try:
        source = await resolve(store, asset_id)
    except (InNoFolder, NoReadableCopy):
        log.info("identity.reidentify_no_copy", asset_id=asset_id)
        await store.record_verdict(
            asset_id,
            VerdictProduct.IDENTITY,
            code="no_copy",
            reason="Sift couldn't open any copy of this file.",
            transient=True,
        )
        return None
    except MissingAsset:
        return 0
    try:
        checked = await lanes.read(
            source.original,
            lambda: verify_ingress(source.original, origin=Origin.SCAN, settings=settings),
        )
        digest = await hashing.identity_file(checked)
        swapped = await _swapped_since_recorded(store, source)
    except IngressRejected as exc:
        log.info("identity.reidentify_skipped", asset_id=asset_id, reason=str(exc))
        await store.record_verdict(
            asset_id,
            VerdictProduct.IDENTITY,
            code=exc.reason.value,
            reason=f"This file couldn't be read ({exc.reason}).",
            transient=exc.reason in TRANSIENT_REASONS,
        )
        return None
    except (hashing.FileStillChanging, OSError) as exc:
        log.info("identity.reidentify_skipped", asset_id=asset_id, reason=str(exc))
        await store.record_verdict(
            asset_id,
            VerdictProduct.IDENTITY,
            code="unreadable",
            reason="Sift couldn't open this file right now.",
            transient=True,
        )
        return None
    if swapped:
        log.info("identity.reidentify_swapped", asset_id=asset_id)
        await store.record_verdict(
            asset_id,
            VerdictProduct.IDENTITY,
            code="changed",
            reason="The file has changed since Sift last scanned it.",
            transient=True,
        )
        return None
    return await store.adopt_identity(asset_id, digest)
