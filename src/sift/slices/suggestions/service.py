# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.wiring import Part
from sift.slices.suggestions.ladder import dominant
from sift.slices.suggestions.service_base import (
    FILED_QUEUE,
    FILENAMES_QUEUE,
    FROM_FILENAME,
    ODD_FIRST,
    PAGE,
    QUEUE,
    SILENT,
    TAKEN_BACK,
    Applied,
    Arrivals,
    FolderTakenOff,
    MadeSet,
    NotFound,
    Page,
    PictureFields,
    PostSets,
    Proposal,
    SuggestionError,
    SwapFolders,
    Written,
)
from sift.slices.suggestions.service_confirm import ConfirmMixin
from sift.slices.suggestions.service_pass import PassMixin, _signature
from sift.slices.suggestions.service_screen import ScreenMixin, _a_face_to_show
from sift.slices.suggestions.service_showing_others import ShowingOthersMixin
from sift.slices.suggestions.service_undo import UndoMixin


class SuggestionService(PassMixin, ConfirmMixin, UndoMixin, ScreenMixin, ShowingOthersMixin):
    pass


__all__ = [
    "FILED_QUEUE",
    "FILENAMES_QUEUE",
    "FROM_FILENAME",
    "ODD_FIRST",
    "PAGE",
    "QUEUE",
    "SILENT",
    "TAKEN_BACK",
    "Applied",
    "Arrivals",
    "FolderTakenOff",
    "MadeSet",
    "NotFound",
    "Page",
    "PictureFields",
    "PostSets",
    "Proposal",
    "SuggestionError",
    "SuggestionService",
    "SwapFolders",
    "Written",
    "_a_face_to_show",
    "_signature",
    "dominant",
]


SERVICE: Part[SuggestionService] = Part("suggestions")
