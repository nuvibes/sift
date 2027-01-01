# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence

from sift.kernel.content import DerivativeKind

PROBE = "probe"
THUMBNAIL = "thumbnail"
LOOP_THUMBNAIL = "loop_thumbnail"
PREVIEW = "preview"
SPRITE = "sprite"
REMUX = "remux"

BECAUSE_INTERLEAVE = "interleave"
BECAUSE_CONTAINER = "container"
FINGERPRINT_FOR_STASH_BOXES = "fingerprint_stash_box"
FINGERPRINT_FILE = "fingerprint_file"
REIDENTIFY = "reidentify"
REBUILD_PREVIEWS = "rebuild_previews"
REBUILD_THUMBNAILS = "rebuild_thumbnails"
KEEP_PROBES = "keep_probes"
READ_UNREAD = "read_unread"
RECLASSIFY = "reclassify"
UNPLAYED_COPIES = "unplayed_copies"

_DERIVATIVE_JOBS = (THUMBNAIL, PREVIEW, SPRITE)

ShouldGenerate = Callable[[str, str | None], Awaitable[bool]]

WantedAnywhere = Callable[[str], Awaitable[bool]]

ChosenShape = Callable[[], Awaitable[str]]

FollowOnJobs = Sequence[str]

FollowOnPayloads = Mapping[str, Mapping[str, object]]

SettlingJobs = Sequence[str]

_IMAGE = "image"
_GIF = "gif"

_PICTURE_KINDS: dict[str, DerivativeKind] = {
    THUMBNAIL: DerivativeKind.THUMB,
    PREVIEW: DerivativeKind.PREVIEW,
    SPRITE: DerivativeKind.SPRITE,
}

STEPS_IN = (PROBE, THUMBNAIL, PREVIEW, SPRITE)
