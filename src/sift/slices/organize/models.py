# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the organize endpoints take and send back: names and ids, never a server path."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

# The rule's own constant, so the bound cannot drift from it.
from sift.kernel.filenames import MAX_FILENAME_LENGTH
from sift.kernel.reach import BulkWriteDone, FileLeft
from sift.kernel.selections import FilesAsked
from sift.kernel.wire import Wire
from sift.slices.organize.batch import MOST_FILES


class RenameRequest(Wire):
    name: str = Field(min_length=1, max_length=MAX_FILENAME_LENGTH)
    location_id: str | None = None


class MoveRequest(Wire):
    """Where to put a file, by opaque folder id."""

    folder_id: str
    location_id: str | None = None


#: The same ceiling every bulk write declares.
MAX_BULK_ASSETS = 500


def _one_files_copy(location_id: str | None, asset_ids: list[str]) -> None:
    if location_id is not None and len(asset_ids) != 1:
        raise ValueError("a copy is named for one file at a time")


class MovesToUndo(Wire):
    """The moves one press made, in the order they were made."""

    move_ids: list[str] = Field(min_length=1, max_length=MAX_BULK_ASSETS)


class MovesUndone(Wire):
    """How many files went back, of how many, and why any stayed."""

    undone: int
    of: int
    said: str | None = None


class MoveManyRequest(FilesAsked):
    asset_ids: list[str] = Field(default=[], max_length=MAX_BULK_ASSETS)
    folder_id: str
    #: Which copy to move, for one file stored in more than one place.
    location_id: str | None = None

    @model_validator(mode="after")
    def _a_copy_is_one_files(self) -> MoveManyRequest:
        _one_files_copy(self.location_id, self.asset_ids)
        return self


#: Bounds what a request may make the server fill a thousand times.
MAX_TEMPLATE_LENGTH = 400


class RenameBatchRequest(Wire):
    """A template to name files by, in shown order (which `{n}` counts), and what a clash does."""

    asset_ids: list[str] = Field(min_length=1, max_length=MOST_FILES)
    template: str = Field(min_length=1, max_length=MAX_TEMPLATE_LENGTH)
    on_clash: Literal["number", "skip"] = "number"
    #: Which copy to rename, for one file stored in more than one folder.
    location_id: str | None = None

    @model_validator(mode="after")
    def _a_copy_is_one_files(self) -> RenameBatchRequest:
        _one_files_copy(self.location_id, self.asset_ids)
        return self


class RenameRow(Wire):
    """One file of a batch rename and its planned `state`, with `reason` when refused."""

    asset_id: str
    before: str
    after: str
    state: Literal["renamed", "numbered", "same", "taken", "twice", "refused"]
    reason: str | None = None


class RenamePreview(Wire):
    """A batch rename planned in full and written nowhere; `rows` is only the start of it."""

    rows: list[RenameRow]
    total: int
    renaming: int
    numbered: int
    same: int
    clashes: int
    refused: int
    as_task: bool
    words: dict[str, str]


class RenamedFile(Wire):
    """One file a batch renamed, by its new name."""

    asset_id: str
    name: str


class KeptFile(Wire):
    """One file a batch could not rename; `name` is empty where this user may not see the file."""

    asset_id: str
    name: str
    reason: str


class RenameBatchDone(Wire):
    """What a batch rename did, or its `job_id` when it runs as a task."""

    renamed: int
    skipped: int
    receipt_id: str | None = None
    job_id: str | None = None
    reason: str | None = None
    #: The first file renamed; None when none was, or when a task will do it.
    first: RenamedFile | None = None
    #: Every file that could not be renamed, each with its reason.
    kept: list[KeptFile] = Field(default_factory=list)
    #: One sentence for all of them, where they are several and share a reason.
    kept_because: str | None = None


class OrganizeDone(Wire):
    """What the file is called now, and the `move_id` its undo names."""

    asset_id: str
    location_id: str
    filename: str
    folder_id: str | None = None
    move_id: str | None = None
    said: str | None = None


class OrganizeCopy(Wire):
    """One place this file is stored, for a screen that asks which copy is meant."""

    location_id: str
    #: The whole path, as the person's own machine names it.
    path: str
    #: Why this copy cannot be renamed or moved; None when it can.
    reason: str | None = None


class OrganizeOptions(Wire):
    """Whether rename and move belong on screen for this asset, with `reason` when not.

    `copies` lists every place the file is stored, for an admin, so a screen can ask which one.
    """

    can_organize: bool
    reason: str | None = None
    undo_move_id: str | None = None
    #: What `undo_move_id` would take back, so the press can say so.
    undo_kind: Literal["rename", "move"] | None = None
    copies: list[OrganizeCopy] = Field(default_factory=list)


class MoveManyDone(BulkWriteDone):
    """A Move over a selection: `changed` moved now, `queued` handed to the task named `job_id`
    because they go to another disk, or because they are a whole selection."""

    queued: int = 0
    job_id: str | None = None
    #: The moves made now, which `/moves/undo` takes back.
    moves: list[str] = Field(default_factory=list)
    #: The files of `skipped` this admin may be shown, by name.
    left: list[FileLeft] = Field(default_factory=list)


class IntoSightView(Wire):
    """Whom a move brings files into sight for (`kernel.access.into_sight`)."""

    yours: bool = False
    someones: bool = False
    guests: list[str] = Field(default_factory=list)


class RuleFolders(Wire):
    folder_path: str = Field(min_length=1, max_length=4096)
    target_path: str = Field(min_length=1, max_length=4096)


class MoveRuleRequest(Wire):
    """Where a folder's files go once Sift has finished with them, and when."""

    #: Both folders as the folder picker names them, each inside one of the library folders.
    folder_path: str = Field(min_length=1, max_length=4096)
    target_path: str = Field(min_length=1, max_length=4096)
    timing: Literal["finished", "pressed"] = "finished"
    checked: bool = True


class MoveRuleView(Wire):
    """One folder's rule, both folders as the computer running Sift names them, or '' for one that
    has left the library."""

    id: str
    folder_id: str
    path: str
    target_folder_id: str
    target_path: str
    timing: Literal["finished", "pressed"]
    #: What the last run said: why the rule is waiting, or which files it left; None when all went.
    said: str | None = None
    #: Whether the rule is waiting for its target to answer or to have room.
    waiting: bool = False
    checked: bool = True
    into_sight: IntoSightView = Field(default_factory=IntoSightView)


class MoveRules(Wire):
    rules: list[MoveRuleView]


class MoveNowDone(Wire):
    """How many rules were handed to the task."""

    queued: int


class FolderLocationRequest(Wire):
    """Where a folder inside a library folder goes, as a library folder of its own."""

    target: str = Field(min_length=1, max_length=4096)


class FolderLocationStarted(Wire):
    """The task that carries the change out, on Tasks and Activity."""

    job_id: str
