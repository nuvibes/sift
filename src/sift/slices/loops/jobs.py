# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.jobs import JobContext, register_handler
from sift.kernel.log import get_logger
from sift.slices.loops.service import LoopService

log = get_logger(__name__)

LOOP_STILLS = "loop_stills"

LOOP_WHOLE = "loop_whole"

SWEEP_LIMIT = 500


async def backfill_stills(context: JobContext, *, service: LoopService) -> None:
    pending = await service.marks_without_still(SWEEP_LIMIT)
    for row in pending:
        await service.wants_still(str(row["asset_id"]), int(row["start_ms"]))
    log.info("loops.stills.swept", asked=len(pending), capped=len(pending) == SWEEP_LIMIT)


async def mark_whole(context: JobContext, *, service: LoopService) -> None:
    asset_id = context.require_str("asset_id", "This task needs to know which file to work on.")
    running = int(context.payload.get("duration_ms") or 0)
    if running <= 0:
        log.info("loops.whole.skipped", asset_id=asset_id)
        return
    made = await service.create(
        asset_id=asset_id,
        start_ms=0,
        end_ms=running,
        name=None,
        created_by=None,
        duration_ms=running,
    )
    retired = await _supersede_the_mark(context, service=service, running=running, into=made.id)
    log.info("loops.whole.marked", asset_id=asset_id, duration_ms=running, retired=retired)


async def _supersede_the_mark(
    context: JobContext, *, service: LoopService, running: int, into: str
) -> int:
    cut_from = str(context.payload.get("cut_from_asset_id") or "")
    if not cut_from:
        return 0
    started = int(context.payload.get("cut_from_start_ms") or 0)
    return await service.supersede(cut_from, started, started + running, into=into)


def register_handlers(*, service: LoopService) -> None:
    register_handler(
        LOOP_STILLS,
        lambda context: backfill_stills(context, service=service),
        name="Generating thumbnails for saved Loops",
    )
    register_handler(
        LOOP_WHOLE,
        lambda context: mark_whole(context, service=service),
        name="Saving a clip as a Loop",
    )
