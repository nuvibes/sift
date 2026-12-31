# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the library screens send and receive: ids, never paths, except where a folder is chosen."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from sift.kernel.content import RootKind
from sift.kernel.wire import HistoryDetail, HistoryPiece, Wire


class RootView(Wire):
    """A library root, as a screen is allowed to see it; the path only reaches an admin."""

    id: str
    #: Read off the path every time, so a folder renamed on the host is never stale.
    name: str
    path: str
    kind: RootKind
    vault: bool
    created_at: int
    #: The tree's four marks, read off this root's top folder. Filled for an admin only.
    shared: bool = False
    restricted: bool = False
    shared_here: bool = False
    restricted_here: bool = False
    #: Shared, and every guest it is shared with has sign-in turned off.
    guests_off: bool = False
    machine: str | None = None
    reachable: bool | None = None
    #: The folder answered (here), its drive or share did not (silent), or the folder is gone
    #: (missing).
    presence: Literal["here", "silent", "missing"] | None = None
    #: Why Sift may not write in the folder, said for the person; None where it may, and where
    #: `presence` already says what is wrong.
    cannot_write: str | None = None
    #: A scan of it is waiting or under way, so folders inside it may still arrive.
    scanning: bool = False
    #: Answered when it is shown again: the files that left it and stay hidden by themselves.
    still_hidden: int = 0


class RootsView(Wire):
    roots: list[RootView]
    #: Whether a folder in the asker's Hidden is not among them, Hidden being locked.
    hidden_left_out: bool = False


class RejectionView(Wire):
    """One file Sift walked past, and why: `reason` to group by, `detected` to read."""

    rel_path: str
    reason: str
    detected: str | None
    size_bytes: int
    first_seen_at: int
    last_seen_at: int


class QuarantinedView(Wire):
    """One file Sift moved out of the way, and why."""

    id: str = Field(
        description="What to name this file in a request to delete it. A bare filename, never a path."
    )
    original_name: str
    reason: str
    detected: str | None = None
    origin: str
    size_bytes: int | None = None
    quarantined_at: int
    explained: bool = Field(
        default=True,
        description=(
            "False where no reason was recorded beside the file. It is still listed, because a "
            "file sitting in quarantine unexplained is exactly what somebody needs to be told."
        ),
    )


class RootRejectionsView(Wire):
    """What one library folder is refusing, with the folder named so the list can say where."""

    root_id: str
    root_name: str
    rejections: list[RejectionView]
    rejections_total: int = 0
    #: How many of `rejections_total` were removed from Sift, for the press that brings them back.
    removed_total: int = 0


class SkippedFile(Wire):
    """One file under Skipped, by its folder and its path there."""

    root_id: str
    rel_path: str


class BringBack(Wire):
    """Files to bring back: the ones named, or every file removed from Sift."""

    files: list[SkippedFile] = Field(default_factory=list, max_length=500)
    every_removed: bool = False


class BroughtBack(Wire):
    """How many files the next scan looks at again."""

    brought_back: int


class QuarantineView(Wire):
    """Both piles together: `moved` is in Sift's folder; `left_alone` is still where somebody put
    it."""

    moved: list[QuarantinedView]
    left_alone: list[RootRejectionsView]
    keep_days: int = Field(
        description="How long a moved file is kept before it is removed. Zero means for ever."
    )
    #: Whether files removed from Sift before Sift kept whose Hidden held them are left out.
    hidden_left_out: bool = False


class NewRoot(Wire):
    """Where somebody's files are, as a string so a bad one is refused with a sentence."""

    abs_path: str = Field(min_length=1)
    vault: bool = False
    #: False adds the folder unread; no screen asks for it.
    scan: bool = True


class RootChange(Wire):
    """What may be changed about a root after it exists: only the vault. None leaves it alone."""

    vault: bool | None = None


class BrowseEntry(Wire):
    """A folder somebody could pick, and where it is."""

    name: str
    path: str


class GrantView(Wire):
    """A folder somebody handed to Sift, with its whole path so similar names are told apart."""

    id: str
    path: str
    granted_at: int


class GrantsView(Wire):
    """Every folder Sift has been given."""

    grants: list[GrantView]


class NewGrant(Wire):
    """A folder chosen in the operating system's own dialog; a string, refused with a sentence."""

    path: str = Field(min_length=1)


class BrowseView(Wire):
    """One directory's subfolders, the way back out, and what Sift could do here."""

    path: str
    entries: list[BrowseEntry]
    breadcrumb: list[BrowseEntry]
    #: A count, never names, so a folder with only files does not read as empty.
    file_count: int = 0
    nothing_granted: bool
    writable: bool
    read_only_mount: bool
    #: The files matching the names asked for (`files`), for a chooser of a file; else none.
    files: list[BrowseEntry] = Field(default=[])


class FolderView(Wire):
    """A folder in the tree. No `has_children`: that would be a second copy of the visibility rule."""

    id: str
    root_id: str
    parent_id: str | None
    name: str
    #: Names repeat, so this is shown beside a folder and sent to name one.
    rel_path: str = ""
    #: Whether anybody can reach this folder, and whether decided here. Filled for an admin only.
    shared: bool = False
    restricted: bool = False
    shared_here: bool = False
    restricted_here: bool = False
    #: Shared, and every guest it is shared with has sign-in turned off.
    guests_off: bool = False
    #: In the vault and listed because the vault is open.
    hidden: bool = False
    #: Reaching every file under it. Filled for an admin only.
    keep_local: bool = False
    keep_from_swaps: bool = False
    #: Asked of the disk only with `writable=true`.
    writable: bool | None = None


class FoldersView(Wire):
    folders: list[FolderView]


class FolderDetail(Wire):
    """One folder, and how many files the viewer may see in it and everything under it."""

    id: str
    root_id: str
    parent_id: str | None
    name: str
    file_count: int


class FolderFacts(Wire):
    """One folder, as much of it as an ORDER needs."""

    id: str
    file_count: int
    size_bytes: int
    #: Absent for an empty folder, which sorts last both ways, and where `newest` was not asked.
    newest_at: int | None


class FoldersFacts(Wire):
    """The facts an order needs, for every folder directly inside one. Admin-only."""

    folders: list[FolderFacts]


class FolderProperties(Wire):
    """What a folder IS, for the properties panel. Admin-only; `created_at` absent where unreadable."""

    location: str
    #: Over its files, each once, subfolders included.
    size_bytes: int
    file_count: int
    folder_count: int
    created_at: float | None
    #: The copies present on disk under it, what deleting it removes: absent where not asked for.
    copies_on_disk: int | None


class NewFolder(Wire):
    """Somewhere to put things, inside a library folder that was handed over read-write."""

    #: Always inside another folder, which the permission was resolved against.
    parent_id: str
    name: str


class FolderChange(Wire):
    """Renaming a folder, moving it, or both. None leaves a field alone."""

    name: str | None = None
    #: Inside the same library folder: between libraries permissions would change.
    parent_id: str | None = None


class RootMoved(Wire):
    """A library folder that is not where Sift last saw it, and where it is now."""

    abs_path: str


class LocationChange(Wire):
    """Where library folders were, and where their files are now: two starts, the rest the same."""

    old_start: str = Field(min_length=1, max_length=4096)
    new_start: str = Field(min_length=1, max_length=4096)


class LocationCheckAsked(LocationChange):
    """The library folders to check at their new place, of those under the old start."""

    root_ids: list[str] = Field(min_length=1, max_length=1000)


class PlannedFolderView(Wire):
    """One library folder under the old start, and where it would be."""

    root_id: str
    name: str
    path: str
    new_path: str


class LocationPlanView(Wire):
    folders: list[PlannedFolderView]


class FolderCheckView(Wire):
    """One library folder's part of a check, as it stands now."""

    root_id: str
    name: str
    path: str
    new_path: str
    state: Literal["waiting", "listing", "opening", "done", "canceled"]
    folders_listed: int
    files_found: int
    known: int
    same: int
    missing: int
    other_size: int
    unknown: int
    sampled: int
    #: None until the folder is checked: go, go knowingly, or not this place.
    verdict: Literal["go", "some_missing", "refused"] | None
    said: str
    #: `said` as pieces, naming the file where there is one.
    said_pieces: list[HistoryPiece] = Field(default_factory=list)
    which: list[HistoryDetail] = Field(
        default=[],
        description="The missing files and those with another size, at most 100 of each, where "
        "`said` counts several.",
    )


class LocationCheckView(Wire):
    id: str
    state: Literal["running", "done", "canceled"]
    folders: list[FolderCheckView]


class LocationChangeAsked(Wire):
    """Change the location of these folders of a finished check. `go_on` says yes to missing files."""

    check_id: str = Field(min_length=1, max_length=64)
    root_ids: list[str] = Field(min_length=1, max_length=1000)
    go_on: bool = False


class LocationChanged(Wire):
    """What changed, and what the person may still need to do, in sentences."""

    moved: list[RootView]
    notes: list[str]


class LastLocationChange(Wire):
    """The newest change of location, for taking it back: the same folders, the other way."""

    id: str
    moved_at: int
    from_start: str
    to_start: str
    root_ids: list[str]
