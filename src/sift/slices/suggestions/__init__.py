# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.jobs.schedules import ScheduledTask, register_schedule
from sift.slices.suggestions import schema, settings
from sift.slices.suggestions.jobs import SUGGESTION_SCAN, register_handlers
from sift.slices.suggestions.ladder import (
    DOMINANT_FLOOR,
    DOMINANT_LEAD,
    DOMINANT_SHARE,
    DOMINANT_SHARE_WITH_A_LEAD,
    Action,
    Evidence,
    Verdict,
    decide,
    dominant,
)
from sift.slices.suggestions.metadata import Fields as PictureMetadata
from sift.slices.suggestions.metadata import read_fields as read_picture_fields
from sift.slices.suggestions.queue import NAME as FOLDER_QUEUE
from sift.slices.suggestions.queue import (
    FiledFromFilenamesQueue,
    FiledQueue,
    FolderQueue,
    ShowingOthersQueue,
)
from sift.slices.suggestions.router import router
from sift.slices.suggestions.service import (
    PAGE,
    SERVICE,
    Applied,
    Arrivals,
    MadeSet,
    NotFound,
    Page,
    PictureFields,
    PostSets,
    Proposal,
    SuggestionError,
    SuggestionService,
    SwapFolders,
)
from sift.slices.suggestions.store import Store

register_schedule(
    ScheduledTask(
        id="suggestions",
        title="Suggest People from your folders",
        explain="Suggests a Person for folders Sift thinks are named after someone.",
        job_type=SUGGESTION_SCAN,
        set_in="importing",
    )
)

__all__ = [
    "DOMINANT_FLOOR",
    "DOMINANT_LEAD",
    "DOMINANT_SHARE",
    "DOMINANT_SHARE_WITH_A_LEAD",
    "FILE_FROM_FILENAMES_KEY",
    "FOLDER_QUEUE",
    "PAGE",
    "READ_METADATA_KEY",
    "SCAN_KEY",
    "SERVICE",
    "SUGGESTION_SCAN",
    "Action",
    "Applied",
    "Arrivals",
    "Evidence",
    "FiledFromFilenamesQueue",
    "FiledQueue",
    "FolderQueue",
    "MadeSet",
    "NotFound",
    "Page",
    "PictureFields",
    "PictureMetadata",
    "PostSets",
    "Proposal",
    "ShowingOthersQueue",
    "Store",
    "SuggestionError",
    "SuggestionService",
    "SwapFolders",
    "Verdict",
    "decide",
    "dominant",
    "read_picture_fields",
    "register_handlers",
    "router",
    "schema",
]

FILE_FROM_FILENAMES_KEY = settings.FILE_FROM_FILENAMES_KEY
READ_METADATA_KEY = settings.READ_METADATA_KEY
SCAN_KEY = settings.SCAN_KEY

settings.register()
