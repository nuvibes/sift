# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

VIA_DOWNLOAD = "download"
VIA_FOLDER = "folder"
VIA_FILENAME = "filename"
VIA_MIRROR = "mirror"
VIA_FACES = "faces"
VIA_STASH = "stash"
VIA_WATERMARK = "watermark"
VIA_PRODUCED = "produced"
VIA_ARCHIVE = "archive"
VIA_METADATA = "metadata"
VIA_SHOOT = "shoot"
VIA_SWAP = "swap"
VIA_STASH_LIBRARY = "stash_library"
VIA_STASH_UNATTACHED = "stash_unattached"
VIA_MUSIC_LOOKUP = "music_lookup"
VIA_FACIAL_FINGERPRINTS = "facial_fingerprints"

MADE_VIAS = (
    VIA_DOWNLOAD,
    VIA_FOLDER,
    VIA_FILENAME,
    VIA_MIRROR,
    VIA_FACES,
    VIA_STASH,
    VIA_WATERMARK,
    VIA_PRODUCED,
    VIA_ARCHIVE,
    VIA_METADATA,
    VIA_SHOOT,
    VIA_SWAP,
    VIA_STASH_LIBRARY,
    VIA_STASH_UNATTACHED,
    VIA_MUSIC_LOOKUP,
    VIA_FACIAL_FINGERPRINTS,
)

ACT_COMPRESS = "compress"
ACT_EDIT = "edit"

MADE_ACTS = (ACT_COMPRESS, ACT_EDIT)


VIA_FINGERPRINT = "fingerprint"
FINGERPRINTS_EMPTY = "empty"
DEPARTURES_KEPT = "departures_kept"
BOXES_RECORDED = "boxes_recorded"
VIA_PHOTO_SET_FLOOR = "photo_set_floor"
VIA_UPDATE = "update"
UPDATE_TO = "update_to"
VIA_BACKUP = "backup"

VIA_BENCHMARK = "benchmark"

VIA_INSIGHTS = "insights"
VIA_MOVE_RULE = "move_rule"

TASK_VIAS = (
    VIA_FINGERPRINT,
    VIA_PHOTO_SET_FLOOR,
    VIA_UPDATE,
    VIA_BACKUP,
    VIA_BENCHMARK,
    VIA_INSIGHTS,
    VIA_MOVE_RULE,
)

SIFT_ACTS_BY = MADE_VIAS + TASK_VIAS


LEDGER_QUEUE = "ledger"

RENAME_QUEUE = "batch-rename"
MOVE_QUEUE = "file-move"

OFF_FILES_QUEUE = "people_off_files"
PEOPLE_ON_FILES_QUEUE = "people_on_files"
TAGS_ON_FILES_QUEUE = "tags_on_files"
ON_FILES_QUEUES = frozenset({PEOPLE_ON_FILES_QUEUE, TAGS_ON_FILES_QUEUE})
OFF_SITES_QUEUE = "people_off_sites"
DISAGREEMENTS_QUEUE = "disagreements"

RECEIPT_KEPT = "kept_answers"
KEPT_BY_THE_PRESS = "kept"
KEPT_BY_TAKING_ANOTHER = "set_aside"

RECEIPT_FACES = "faces_answered"
FACE_SAID_YES = "confirmed"
FACE_SAID_NO = "refused"

SubjectKind = Literal[
    "asset",
    "person",
    "folder",
    "pile",
    "username",
    "tag",
    "site",
    "collection",
    "photo_set",
    "song",
    "shoot",
    "box",
    "grant",
    "setting",
    "download",
    "login",
    "guest_group",
    "run",
    "swap",
    "backup",
    "database_file",
    "computer",
    "saved_filter",
    "recap",
]


@dataclass(frozen=True, slots=True)
class Subject:
    kind: SubjectKind
    id: str
    name: str | None = None
