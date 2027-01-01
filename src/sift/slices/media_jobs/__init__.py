# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.jobs.quiet_hours import WHEN_QUIET
from sift.kernel.jobs.schedules import ScheduledTask, register_schedule
from sift.kernel.sampling import sample_frames, sprite_frames
from sift.slices.media_jobs import router
from sift.slices.media_jobs.glance import glances_of
from sift.slices.media_jobs.jobs import (
    BECAUSE_CONTAINER,
    BECAUSE_INTERLEAVE,
    FINGERPRINT_FILE,
    FINGERPRINT_FOR_STASH_BOXES,
    KEEP_PROBES,
    LOOP_THUMBNAIL,
    PICTURES,
    PREVIEW,
    PROBE,
    READ_UNREAD,
    REBUILD_PREVIEWS,
    REBUILD_THUMBNAILS,
    RECLASSIFY,
    REIDENTIFY,
    REMUX,
    SPRITE,
    THUMBNAIL,
    UNPLAYED_COPIES,
    build_picture,
    fingerprint_one,
    picture_lack,
    picture_lacking_among,
    picture_switched_on,
    preview,
    preview_recipe,
    probe_is_coming,
    register_handlers,
    sprite,
    thumbnail,
)
from sift.slices.media_jobs.one_pass import (
    OnePassReader,
    fingerprint_frames,
    picture_frames,
    sprite_tile_frames,
)
from sift.slices.media_jobs.repairs import UNPLAYED_COPY_DAYS
from sift.slices.media_jobs.router_piles import piles

router.router.include_router(piles)

register_schedule(
    ScheduledTask(
        id="unplayed-copies",
        title="Delete unplayed copies",
        explain=(
            f"Deletes playback copies of videos you haven't played for {UNPLAYED_COPY_DAYS}"
            " days to free up disk space."
        ),
        job_type=UNPLAYED_COPIES,
        when_default=WHEN_QUIET,
        every=lambda _values: 86_400,
        set_in="maintenance",
        records_runs=True,
        records_only_what_it_did=True,
        shown=False,
    )
)

__all__ = [
    "BECAUSE_CONTAINER",
    "BECAUSE_INTERLEAVE",
    "FINGERPRINT_FILE",
    "FINGERPRINT_FOR_STASH_BOXES",
    "KEEP_PROBES",
    "LOOP_THUMBNAIL",
    "PICTURES",
    "PREVIEW",
    "PROBE",
    "READ_UNREAD",
    "REBUILD_PREVIEWS",
    "REBUILD_THUMBNAILS",
    "RECLASSIFY",
    "REIDENTIFY",
    "REMUX",
    "SPRITE",
    "THUMBNAIL",
    "UNPLAYED_COPIES",
    "OnePassReader",
    "build_picture",
    "fingerprint_frames",
    "fingerprint_one",
    "glances_of",
    "picture_frames",
    "picture_lack",
    "picture_lacking_among",
    "picture_switched_on",
    "preview",
    "preview_recipe",
    "probe_is_coming",
    "register_handlers",
    "router",
    "sample_frames",
    "sprite",
    "sprite_frames",
    "sprite_tile_frames",
    "thumbnail",
]
