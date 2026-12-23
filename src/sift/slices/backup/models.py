# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the backup endpoints take and give back."""

from __future__ import annotations

from pydantic import ConfigDict, Field

from sift.kernel.wire import DiskPath, MayQuoteAPath, Wire
from sift.slices.backup.libraries import MAX_NAME
from sift.slices.backup.service import (
    MAX_EVERY_DAYS,
    MAX_KEEP_DAYS,
    MAX_KEEP_MONTHS,
    MAX_KEEP_WEEKS,
)

#: Repeated from the setting's declaration: a body is checked before preferences are read.
MAX_KEEP = 60

MAX_FOLDER = 1024


MAX_AT = 5

#: A folder of backups holds a few hundred at most; past this a request is not from the screen.
MAX_SHOWN = 10_000


class KeptFigures(Wire):
    """How many days, weeks and months keep their newest automatic backup, and the floor of newest
    kept whatever their day. A day is never below one: the newest backup is always kept."""

    model_config = ConfigDict(extra="forbid")

    daily: int = Field(ge=1, le=MAX_KEEP_DAYS)
    weekly: int = Field(ge=0, le=MAX_KEEP_WEEKS)
    monthly: int = Field(ge=0, le=MAX_KEEP_MONTHS)
    keep: int = Field(ge=1, le=MAX_KEEP)


class ScheduleUpdate(Wire):
    """The automatic-backup settings, saved together; how often and when are the task's. A figure
    left out keeps what is stored."""

    model_config = ConfigDict(extra="forbid")

    keep: int | None = Field(default=None, ge=1, le=MAX_KEEP)
    daily: int | None = Field(default=None, ge=1, le=MAX_KEEP_DAYS)
    weekly: int | None = Field(default=None, ge=0, le=MAX_KEEP_WEEKS)
    monthly: int | None = Field(default=None, ge=0, le=MAX_KEEP_MONTHS)
    folder: str = Field(default="", max_length=MAX_FOLDER)
    every_days: int | None = Field(default=None, ge=1, le=MAX_EVERY_DAYS)
    at: str | None = Field(default=None, max_length=MAX_AT)


class ScheduleView(Wire):
    """The schedule as it now stands, and where the next one will be written."""

    every_days: int
    at: str
    keep: int
    daily: int
    weekly: int
    monthly: int
    folder: str
    beside_sift_data: bool
    working: str | None = None


class KeptBackupView(Wire):
    """One of this library's backups in the folder. `reason` says why it is kept: by_hand, month,
    week, day or newest; null where the figures delete it."""

    name: str
    taken_at: int
    size_bytes: int
    reason: str | None = None


class KeepingView(Wire):
    """What a set of figures keeps and deletes in the backup folder now, newest first. Nothing is
    deleted while `readable` is false: the folder could not be reached or read whole."""

    folder: str
    readable: bool
    kept: list[KeptBackupView]
    going: list[KeptBackupView]
    going_bytes: int


class PruneRequest(KeptFigures):
    """Save these figures and delete what they let go now: refused unless `going` names exactly
    the backups they delete, which is what the screen showed."""

    going: list[str] = Field(max_length=MAX_SHOWN)


class UnmarkedBackupView(Wire):
    """One backup no rule deletes: unmarked by library, or saved here by hand."""

    name: str
    taken_at: int
    size_bytes: int
    saved: bool = False
    #: Where it is, as the computer running Sift names it.
    path: str = ""


class BackupStarted(Wire):
    """The task saving the backup a press asked for, for the screen to follow."""

    job_id: str


class UnmarkedBackupsView(Wire):
    """The backups no library's rule deletes, newest first, and what a Delete of one does."""

    backups: list[UnmarkedBackupView]
    #: A network share or a removable drive has no bin.
    recycle_bin: bool
    #: The backup folder they are in; empty when it cannot be reached.
    folder: str = ""


class RestoreResult(Wire):
    """What the restored file said about itself."""

    app_version: str
    created_at: int
    carried: list[str] = Field(default_factory=list)


class ContentPart(Wire):
    """One folder a backup can carry beside the database, and what it held when last measured."""

    name: str
    label: str
    #: Null until the folder has been measured once.
    files: int | None
    bytes: int | None
    included: bool


class ContentsView(Wire):
    """What the next backup would hold beside the database. The screen says it in one sentence."""

    parts: list[ContentPart]
    #: The folders are being measured now; a part's figures follow.
    measuring: bool


# --- libraries ------------------------------------------------------------------------------

MAX_ID = 64


class LibraryEntry(Wire):
    """One library the server knows of."""

    id: str
    name: str
    data_dir: DiskPath
    in_folder: bool
    current: bool
    verdict: str
    detail: MayQuoteAPath
    opens_at_start: bool = False


class LibrariesView(Wire):
    """Every library the server knows of, the running one first."""

    folder: DiskPath
    can_switch: bool
    libraries: list[LibraryEntry]


class NewLibrary(Wire):
    """A library to make, by name, in the libraries folder or in a folder chosen on the computer
    running Sift."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=MAX_NAME)
    folder: str | None = Field(default=None, min_length=1, max_length=MAX_FOLDER)


class OpenLibrary(Wire):
    """A library from the list, by its id, and whether an older one may be upgraded."""

    model_config = ConfigDict(extra="forbid")

    library: str = Field(min_length=1, max_length=MAX_ID)
    upgrade: bool = False


class OpensAtStart(Wire):
    """Which library opens when Sift starts, by its id; null for whichever was open last."""

    model_config = ConfigDict(extra="forbid")

    library: str | None = Field(default=None, min_length=1, max_length=MAX_ID)


class DeleteLibrary(Wire):
    """A library to move to the Recycle Bin, by its id, with its name typed to say it is meant."""

    model_config = ConfigDict(extra="forbid")

    library: str = Field(min_length=1, max_length=MAX_ID)
    name: str = Field(min_length=1, max_length=MAX_NAME)


class ForgetLibrary(Wire):
    """A library kept elsewhere to take off the list, by its id. Its folder is left alone."""

    model_config = ConfigDict(extra="forbid")

    library: str = Field(min_length=1, max_length=MAX_ID)


class SwitchView(Wire):
    """What was asked. `switching` False means the library named is the one already running."""

    switching: bool
    library: str
    #: The library was last opened by an older Sift, so its start checks it before bringing it
    #: forward, which on a large library takes a while.
    checking: bool = False


class DuplicatePlan(Wire):
    """What the Duplicate form says before anything is pressed."""

    folder: str
    #: None until the folders have been measured; `measuring` says a walk is under way.
    records_bytes: int | None
    pictures_bytes: int | None
    free_bytes: int
    measuring: bool
    refusal: str | None = None


class DuplicateLibrary(Wire):
    """A duplicate to make: its name, and whether the pictures Sift made come along."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=MAX_NAME)
    pictures: bool = True


class DuplicateStarted(Wire):
    """The task making the copy, for the screen to follow."""

    job_id: str
