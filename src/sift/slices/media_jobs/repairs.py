# SPDX-License-Identifier: AGPL-3.0-or-later
"""The repaired copy: a file's streams copied into a container a browser can seek through."""

from __future__ import annotations

import time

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
    resolve_decodable,
)
from sift.slices.media_jobs import ffmpeg, tuning
from sift.slices.media_jobs.job_types import BECAUSE_INTERLEAVE, ShouldGenerate
from sift.slices.media_jobs.shared import _asset_id, _render, _size_of

log = get_logger(__name__)

#: A second copy nobody has played for this long is deleted; the next play creates it again, from
#: a stream copy that costs a read of the file and no encoding.
UNPLAYED_COPY_DAYS = 7
_DAY_SECONDS = 86_400


async def remux(
    context: JobContext,
    *,
    settings: Settings,
    hardware: HardwareReport,
    should_generate: ShouldGenerate | None = None,
) -> None:
    """Build a playable copy of a file whose audio sits too far from its video.

    Only the container changes: every stream is copied untouched, and ffmpeg interleaves as it
    writes. The original is never touched; the copy is a derivative in the cache like any other.

    Two reasons ask for it. The interleave repair re-reads the gap first, since the file may have
    been replaced since it was measured; the player's remux tier (`BECAUSE_CONTAINER`) asks for
    the same whole-file copy for a container the browser cannot read, with nothing to re-measure.
    """
    asset_id = _asset_id(context)
    store = context.content
    source = await resolve_decodable(store, asset_id, settings=settings)

    because = str(context.payload.get("because") or BECAUSE_INTERLEAVE)
    gap = source.asset.interleave_gap
    if because == BECAUSE_INTERLEAVE and (gap is None or gap < tuning.MAX_INTERLEAVE_GAP_BYTES):
        log.info("remux.not_needed", asset_id=asset_id, interleave_gap=gap)
        return
    # The repair is asked of its switch and the file's folder; a container's copy is how the file
    # plays at all.
    if (
        because == BECAUSE_INTERLEAVE
        and should_generate is not None
        and not await should_generate(context.job.type, asset_id)
    ):
        log.info("remux.not_wanted", asset_id=asset_id)
        return

    destination = store.derivative_path(asset_id, DerivativeKind.REMUX, extension="mp4")
    with timing_hook("remux.copy", asset_id=asset_id, interleave_gap=gap):
        await _render(
            ffmpeg.remux_args(source.path, destination, settings=settings),
            destination,
            reads=source.path,
        )

    await store.add_derivative(
        asset_id,
        DerivativeKind.REMUX,
        extension="mp4",
        size_bytes=await _size_of(destination),
    )


async def drop_unplayed_copies(context: JobContext, *, now: float | None = None) -> None:
    """Delete every second copy neither created nor played in `UNPLAYED_COPY_DAYS`."""
    at = time.time() if now is None else now
    cutoff = int(at) - UNPLAYED_COPY_DAYS * _DAY_SECONDS
    removed, freed = await context.content.drop_copies_unplayed_since(cutoff)
    if removed:
        # What History says of the run; a run that deleted nothing says nothing and writes none.
        copies = "1 copy" if removed == 1 else f"{removed:,} copies"
        await context.set_note(
            f"Deleted {copies} that nobody played for {UNPLAYED_COPY_DAYS} days."
        )
    await context.set_progress(1.0)
    log.info("remux.unplayed_dropped", removed=removed, bytes=freed)
