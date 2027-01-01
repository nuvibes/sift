# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.jobs.schedules import ScheduledTask, register_schedule
from sift.kernel.settings_registry import register_setting
from sift.slices.dedup import schema
from sift.slices.dedup.copies_pass import REMOVED_QUEUE, ExtraCopies
from sift.slices.dedup.copies_router import COPIES
from sift.slices.dedup.copies_task import EXTRA_COPIES, MODE_LABELS, MODES
from sift.slices.dedup.copies_task import KEY as EXTRA_COPIES_KEY
from sift.slices.dedup.copies_task import register as register_extra_copies
from sift.slices.dedup.copies_undo import CopiesRemoved, Returning
from sift.slices.dedup.grouping import DEFAULT_MAX_GROUP, Group, Rule
from sift.slices.dedup.jobs import DEDUP_SCAN, register_handlers
from sift.slices.dedup.matcher import (
    DEFAULT_ACCURACY,
    DEFAULT_MAX_DURATION_GAP_MS,
    LEVELS,
    NEAR_FRAME_BITS,
    NEAR_VIDEO_FRAMES,
    VIDEO_FRAMES,
    WIDEST,
    Accuracy,
    Matcher,
    Pair,
)
from sift.slices.dedup.queue import CarriedAttributions, DedupQueue, ReclaimQueue
from sift.slices.dedup.router import router
from sift.slices.dedup.service import (
    CARRY_QUEUE,
    DEFAULT_RULE,
    RULE_LABELS,
    RULES,
    SERVICE,
    Candidate,
    CarryOffer,
    DedupError,
    DedupService,
    Dials,
    HeldOpen,
    Method,
    NotAllowed,
    NotFound,
    RemovalRefused,
    Remover,
    Settled,
    Status,
    Verdict,
)

SCAN_KEY = "dedup.scan"


LEVEL_KEY = "dedup.level"
MAX_DURATION_GAP_KEY = "dedup.max_duration_gap_seconds"
KEEP_KEY = "dedup.keep"

register_setting(
    key=LEVEL_KEY,
    scope="app",
    default=DEFAULT_ACCURACY.value,
    choices=tuple(level.value for level in Accuracy),
    choice_labels=(
        "Exact: looks the same",
        "High: almost identical",
        "Medium: very similar",
        "Low: similar",
    ),
    section="Maintenance",
    label="How similar duplicates must be",
    help="Choose how similar files need to be before Sift shows them as duplicates.",
    disclosure=(
        "Exact only finds files that look identical. Low finds the most duplicates, but"
        " also more files that aren't. For a GIF, Low allows 6 of its 30 frames to be"
        " different."
    ),
)

register_setting(
    key=KEEP_KEY,
    scope="app",
    default=DEFAULT_RULE,
    choices=RULES,
    choice_labels=RULE_LABELS,
    section="Maintenance",
    label="Which copy to keep",
    help="Choose how Sift decides which copy to keep in each group of duplicates.",
    disclosure=(
        "Sift doesn't delete anything until you confirm. If two copies are equal, such as"
        " two files with the same size, Sift uses the other rules in order. If it still"
        " can't decide, you choose. The default is Higher resolution, because a newer"
        " copy can be lower quality."
    ),
)

register_setting(
    key=MAX_DURATION_GAP_KEY,
    scope="app",
    default=DEFAULT_MAX_DURATION_GAP_MS // 1000,
    minimum=0,
    maximum=3600,
    unit="sec",
    section="Maintenance",
    label="Maximum difference in length",
    automatic_label="No limit",
    disclosure=(
        "Copies of the same video usually have about the same length, so a larger"
        " difference often means they aren't duplicates. Leave this empty to ignore"
        " length. Sift always shows videos it hasn't measured yet."
    ),
    help=(
        "Only show two videos as duplicates if the difference in their length is within this limit."
    ),
)


register_setting(
    key=EXTRA_COPIES_KEY,
    scope="app",
    default="off",
    choices=MODES,
    choice_labels=MODE_LABELS,
    section="Maintenance",
    label="Remove extra copies automatically",
    help=(
        "Automatically remove newer copies when you have the same file more than once on"
        " the same disk."
    ),
    disclosure=(
        "Sift always keeps the oldest copy, and any copy that's the only one on its disk"
        " or network share. When you turn this on, Sift checks all of your files once,"
        " then only new ones."
    ),
)


register_schedule(
    ScheduledTask(
        id="duplicates",
        title="Find duplicate files",
        explain="Compares your files' fingerprints to find exact and near duplicates.",
        job_type=DEDUP_SCAN,
        set_in="importing",
    )
)

__all__ = [
    "CARRY_QUEUE",
    "COPIES",
    "DEDUP_SCAN",
    "DEFAULT_ACCURACY",
    "DEFAULT_MAX_DURATION_GAP_MS",
    "DEFAULT_MAX_GROUP",
    "DEFAULT_RULE",
    "EXTRA_COPIES",
    "EXTRA_COPIES_KEY",
    "KEEP_KEY",
    "LEVELS",
    "LEVEL_KEY",
    "MAX_DURATION_GAP_KEY",
    "NEAR_FRAME_BITS",
    "NEAR_VIDEO_FRAMES",
    "REMOVED_QUEUE",
    "RULES",
    "RULE_LABELS",
    "SCAN_KEY",
    "SERVICE",
    "VIDEO_FRAMES",
    "WIDEST",
    "Accuracy",
    "Candidate",
    "CarriedAttributions",
    "CarryOffer",
    "CopiesRemoved",
    "DedupError",
    "DedupQueue",
    "DedupService",
    "Dials",
    "ExtraCopies",
    "Group",
    "HeldOpen",
    "Matcher",
    "Method",
    "NotAllowed",
    "NotFound",
    "Pair",
    "ReclaimQueue",
    "RemovalRefused",
    "Remover",
    "Returning",
    "Rule",
    "Settled",
    "Status",
    "Verdict",
    "register_extra_copies",
    "register_handlers",
    "router",
    "schema",
]
