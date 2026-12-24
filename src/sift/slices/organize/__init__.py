# SPDX-License-Identifier: AGPL-3.0-or-later
"""Renaming and moving files on a read-write library folder, each recorded first so it can be
undone."""

from __future__ import annotations

from sift.slices.organize import schema
from sift.slices.organize.batch import (
    RENAME_BATCH,
    BatchRenamer,
    BatchRenameReceipts,
    register_handlers,
)
from sift.slices.organize.changing import FolderChanger
from sift.slices.organize.move_rows import moved_outside
from sift.slices.organize.moving import (
    MOVE_FILES,
    MOVER,
    Finished,
    Mover,
    MoveReceipts,
    register_mover,
)
from sift.slices.organize.receipts import MoveKind
from sift.slices.organize.router import router
from sift.slices.organize.rules import RuleStore
from sift.slices.organize.service import (
    MAX_FILENAME_LENGTH,
    ORGANIZER,
    NotAllowed,
    NotFound,
    Organizability,
    Organized,
    Organizer,
    OrganizeRefused,
    check_filename,
)

# No preference skips the move confirmation: a question that can be turned off protects nothing.

__all__ = [
    "MAX_FILENAME_LENGTH",
    "MOVER",
    "MOVE_FILES",
    "ORGANIZER",
    "RENAME_BATCH",
    "BatchRenameReceipts",
    "BatchRenamer",
    "Finished",
    "FolderChanger",
    "MoveKind",
    "MoveReceipts",
    "Mover",
    "NotAllowed",
    "NotFound",
    "Organizability",
    "OrganizeRefused",
    "Organized",
    "Organizer",
    "RuleStore",
    "check_filename",
    "moved_outside",
    "register_handlers",
    "register_mover",
    "router",
    "schema",
]
