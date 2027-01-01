# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.media import MissingAsset, NoReadableCopy, Source, resolve, resolve_decodable
from sift.slices.media_jobs.corrections import (
    reclassify,
    reidentify,
)
from sift.slices.media_jobs.fingerprints import _grey_frames as _grey_frames
from sift.slices.media_jobs.fingerprints import _video_phash as _video_phash
from sift.slices.media_jobs.fingerprints import (
    fingerprint_arrival,
    fingerprint_one,
    fingerprint_stash_box,
)
from sift.slices.media_jobs.job_types import (
    BECAUSE_CONTAINER,
    BECAUSE_INTERLEAVE,
    FINGERPRINT_FILE,
    FINGERPRINT_FOR_STASH_BOXES,
    KEEP_PROBES,
    LOOP_THUMBNAIL,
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
    ChosenShape,
    FollowOnJobs,
    FollowOnPayloads,
    SettlingJobs,
    ShouldGenerate,
)
from sift.slices.media_jobs.pictures import (
    PICTURES,
    Picture,
    build_picture,
    picture_lack,
    picture_lacking_among,
    picture_switched_on,
)
from sift.slices.media_jobs.previews import (
    PREVIEW_RECIPE_VERSION,
    from_the_still,
    preview,
    preview_recipe,
    rebuild_previews,
)
from sift.slices.media_jobs.probing import (
    keep_probes,
    probe,
    probe_is_coming,
    read_unread,
)
from sift.slices.media_jobs.registration import (
    register_handlers,
)
from sift.slices.media_jobs.repairs import (
    UNPLAYED_COPY_DAYS,
    drop_unplayed_copies,
    remux,
)
from sift.slices.media_jobs.shared import (
    Unusable,
    broken_bytes,
    recording_verdicts,
)
from sift.slices.media_jobs.sprites import (
    sprite,
)
from sift.slices.media_jobs.thumbnails import (
    BLACK_BELOW,
    FADE_DIM_BELOW,
    FADE_FLAT_BELOW,
    FLAT_BELOW,
    STILL_FRACTIONS,
    STILL_LEVEL_SIZE,
    StillLevels,
    loop_thumbnail,
    rebuild_thumbnails,
    still_candidates,
    still_level_filter,
    still_levels,
    thumbnail,
)

__all__ = [
    "BECAUSE_CONTAINER",
    "BECAUSE_INTERLEAVE",
    "BLACK_BELOW",
    "FADE_DIM_BELOW",
    "FADE_FLAT_BELOW",
    "FINGERPRINT_FILE",
    "FINGERPRINT_FOR_STASH_BOXES",
    "FLAT_BELOW",
    "KEEP_PROBES",
    "LOOP_THUMBNAIL",
    "PICTURES",
    "PREVIEW",
    "PREVIEW_RECIPE_VERSION",
    "PROBE",
    "READ_UNREAD",
    "REBUILD_PREVIEWS",
    "REBUILD_THUMBNAILS",
    "RECLASSIFY",
    "REIDENTIFY",
    "REMUX",
    "SPRITE",
    "STILL_FRACTIONS",
    "STILL_LEVEL_SIZE",
    "THUMBNAIL",
    "UNPLAYED_COPIES",
    "UNPLAYED_COPY_DAYS",
    "ChosenShape",
    "FollowOnJobs",
    "FollowOnPayloads",
    "MissingAsset",
    "NoReadableCopy",
    "Picture",
    "SettlingJobs",
    "ShouldGenerate",
    "Source",
    "StillLevels",
    "Unusable",
    "broken_bytes",
    "build_picture",
    "drop_unplayed_copies",
    "fingerprint_arrival",
    "fingerprint_one",
    "fingerprint_stash_box",
    "from_the_still",
    "keep_probes",
    "loop_thumbnail",
    "picture_lack",
    "picture_lacking_among",
    "picture_switched_on",
    "preview",
    "preview_recipe",
    "probe",
    "probe_is_coming",
    "read_unread",
    "rebuild_previews",
    "rebuild_thumbnails",
    "reclassify",
    "recording_verdicts",
    "register_handlers",
    "reidentify",
    "remux",
    "resolve",
    "resolve_decodable",
    "sprite",
    "still_candidates",
    "still_level_filter",
    "still_levels",
    "thumbnail",
]
