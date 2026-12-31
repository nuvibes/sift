# SPDX-License-Identifier: AGPL-3.0-or-later
"""Walking a library folder: what is on disk under it, and what a walk could not learn."""

from __future__ import annotations

import errno
import os
import stat as stat_module
import sys
from collections.abc import Generator, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Protocol

from sift.kernel import lanes
from sift.kernel.archives import ARCHIVE_EXTENSIONS
from sift.kernel.content import (
    ContentStore,
    LibraryStore,
    Location,
)
from sift.kernel.ingress import (
    ALLOWED_EXTENSIONS,
    ALLOWED_MEDIA,
    Kind,
)
from sift.kernel.jobs import (
    JobHeld,
    NoLongerApplies,
)
from sift.kernel.log import get_logger
from sift.kernel.long_paths import stat_whole, system_path
from sift.kernel.paths import PathEscape, confine

log = get_logger(__name__)


#: What the walk stops to look at: media, and the archives media can be indexed out of, in one
#: `scandir`. A separate name from `ALLOWED_EXTENSIONS`: an archive is never itself an asset.
WORTH_OPENING = ALLOWED_EXTENSIONS | ARCHIVE_EXTENSIONS


#: What is indexed out of an archive: still pictures, built from the allowlist. No video: playing
#: one out of an archive means materialising the whole file, the second copy this design avoids.
_STILL_EXTENSIONS = frozenset(
    extension
    for media in ALLOWED_MEDIA
    if media.kind is not Kind.VIDEO
    for extension in media.extensions
)


class RootIsGone(NoLongerApplies):
    """The root a scan was queued for has been removed."""


class FolderIsGone(NoLongerApplies):
    """The folder a scan was queued for is not there, or is not in this root."""


ROOT_GONE = "The library folder was removed from the library, so there was nothing to scan."
FOLDER_GONE = "The folder was removed from the library, so there was nothing to scan."


@dataclass(frozen=True, slots=True)
class Walked:
    """A file the walk found, and what it looked like when it was found.

    The size and the mtime come from the directory entry, in the same syscall that found the file:
    two answers taken a moment apart may be about different files."""

    rel_path: str
    path: Path
    size: int
    mtime_ns: int


@dataclass(frozen=True, slots=True)
class Walk:
    """What one pass over a directory tree found: the files, and the directories they sat in.

    `directories` (every one descended, the empty ones too, relative to where the walk started,
    not the start itself) is what lets an empty folder exist and a renamed one be recognised.
    `looked` tells a walk that was refused, or of an unplugged drive, from a walk of an empty
    library: anything that DELETES on the strength of not having seen something reads it."""

    files: tuple[Walked, ...]
    directories: tuple[str, ...]
    #: Each directory's own timestamp when the walk reached it (`"."` for the start), read BEFORE
    #: its listing; None where it would not answer. What the catch-up at start compares against.
    mtimes: dict[str, float | None] = field(default_factory=dict)
    #: The starting directory was really listed. False: nothing was learned.
    looked: bool = True
    #: Directories a listing named that would not list themselves: nothing under them is judged.
    unlisted: tuple[str, ...] = ()


def _worth_reading(entry: os.DirEntry[str], path: str, stack: list[Path]) -> os.stat_result | None:
    """A media file's stat, or None; a directory to descend goes on `stack`. Blocking.

    `follow_symlinks=False` keeps out a link to an ancestor (a loop) and a link out of the root. A
    JUNCTION (`mklink /J`, which needs no privilege on Windows) is neither to that test and is
    refused by `is_junction()`. Only a regular file is read: a FIFO blocks its reader for ever."""
    try:
        if entry.is_junction():
            return None
        if entry.is_dir(follow_symlinks=False):
            stack.append(Path(path))
            return None
        if not entry.is_file(follow_symlinks=False):
            return None
        if Path(entry.name).suffix.lower() not in WORTH_OPENING:
            # A hint only, to avoid opening every document: the gate reads the bytes.
            return None
        return entry.stat(follow_symlinks=False)
    except OSError:
        # Gone between being listed and being asked about; the next pass finds it.
        return None


class FileFacts(Protocol):
    """What a listing says of a file: `os.stat_result`'s two names."""

    @property
    def st_size(self) -> int: ...

    @property
    def st_mtime_ns(self) -> int: ...


@dataclass(frozen=True, slots=True)
class _Listing:
    """One directory's timestamp and what its listing held, or the error that refused it."""

    seen_at: float | None
    error: OSError | None = None
    files: tuple[tuple[str, FileFacts], ...] = ()
    subdirectories: tuple[Path, ...] = ()


def _scanned(directory: Path) -> tuple[list[tuple[str, FileFacts]], list[Path]]:
    """A folder's media files and subfolders, by `os.scandir`. Blocking."""
    subdirectories: list[Path] = []
    files: list[tuple[str, FileFacts]] = []
    for entry in list(os.scandir(system_path(directory))):
        path = os.path.join(str(directory), entry.name)
        stat = _worth_reading(entry, path, subdirectories)
        if stat is not None:
            files.append((path, stat))
    return files, subdirectories


def _fetched(directory: Path) -> tuple[list[tuple[str, FileFacts]], list[Path]]:
    """`_scanned`, by Windows' large-fetch listing (`walking_windows`). Blocking."""
    from sift.slices.library_roots import walking_windows

    subdirectories: list[Path] = []
    files: list[tuple[str, FileFacts]] = []
    for entry in list(walking_windows.entries(str(directory))):
        path = os.path.join(str(directory), entry.name)
        if entry.is_directory:
            subdirectories.append(Path(path))
        elif Path(entry.name).suffix.lower() in WORTH_OPENING:
            files.append((path, entry.found))
    return files, subdirectories


#: How a folder is listed here: on a network share Windows' large fetch takes fewer round trips.
_LISTER = _fetched if sys.platform == "win32" else _scanned


def _list(directory: Path) -> _Listing:
    """Stat a directory, then list it. Blocking; safe to run on a worker thread."""
    # BEFORE the listing: a change made in between leaves the older timestamp recorded, so the
    # folder is looked at again next time, the safe direction.
    try:
        seen_at: float | None = stat_whole(directory).st_mtime
    except OSError:
        seen_at = None
    try:
        files, subdirectories = _LISTER(directory)
    except OSError as exc:
        return _Listing(seen_at, error=exc)
    return _Listing(seen_at, files=tuple(files), subdirectories=tuple(subdirectories))


def _listings(
    root: Path, width: int, *, moved: lanes.Moved | None = None
) -> Generator[tuple[Path, _Listing]]:
    """Every directory under `root` with its listing, depth first, last found first.

    Above one, the next `2 * width` directories the walk will take are listed ahead on `width`
    threads; each is still handed out in that same order, so the result does not depend on it.
    `moved` is told of each directory as the walk waits for it, and ends a walk given up on."""
    if width <= 1:
        stack = [root]
        while stack:
            directory = stack.pop()
            if _given_up(moved, directory):
                return
            listing = _list(directory)
            stack.extend(listing.subdirectories)
            yield directory, listing
        return
    ahead = 2 * width
    pool = ThreadPoolExecutor(max_workers=width, thread_name_prefix="walk")
    try:
        pending: list[tuple[Path, Future[_Listing] | None]] = [(root, None)]
        while pending:
            directory, future = pending.pop()
            if _given_up(moved, directory):
                return
            if future is None:
                future = pool.submit(_list, directory)
            listing = future.result()
            pending.extend((below, None) for below in listing.subdirectories)
            for at in range(max(0, len(pending) - ahead), len(pending)):
                if pending[at][1] is None:
                    pending[at] = (pending[at][0], pool.submit(_list, pending[at][0]))
            yield directory, listing
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


def _given_up(moved: lanes.Moved | None, directory: Path) -> bool:
    """Whether the walk was given up on; otherwise each folder gets the first answer's allowance."""
    if moved is None:
        return False
    if moved.abandoned:
        return True
    moved(directory)
    return False


def walk_media(root: Path, moved: lanes.Moved | None = None) -> Walk:
    """Every file under a root that might be media, and every directory they sat in. Blocking.

    `os.scandir` rather than `Path.rglob`: it carries the stat along with the name. What is taken
    from each entry is `_worth_reading`'s to say. As many directories are listed together as the
    root's storage reads files together (`lanes.reads_at_once`)."""
    files: list[Walked] = []
    directories: list[str] = []
    mtimes: dict[str, float | None] = {}
    unlisted: list[str] = []
    looked = False
    with closing(_listings(root, lanes.reads_at_once(root), moved=moved)) as listings:
        for directory, listing in listings:
            here = "." if directory == root else str(directory.relative_to(root).as_posix())
            if listing.error is not None:
                # A shut folder is not an empty one, nor a reason to stop: kept, and looked at again.
                log.warning("library.directory_unreadable", error=listing.error.strerror)
                if here != ".":
                    directories.append(here)
                    unlisted.append(here)
                    mtimes[here] = None
                continue

            if here == ".":
                looked = True
            else:
                directories.append(here)
            mtimes[here] = listing.seen_at

            for entry_path, stat in listing.files:
                files.append(
                    Walked(
                        rel_path=str(Path(entry_path).relative_to(root).as_posix()),
                        path=Path(entry_path),
                        size=stat.st_size,
                        mtime_ns=stat.st_mtime_ns,
                    )
                )

    return Walk(
        files=tuple(files),
        directories=tuple(directories),
        looked=looked,
        mtimes=mtimes,
        unlisted=tuple(unlisted),
    )


def look_at(root_abs: Path, rel_paths: Sequence[str], moved: lanes.Moved | None = None) -> Walk:
    """A walk of the NAMED files only, each confined before it is touched; anything gone or not a
    plain file is left out. `looked` is true: each path was looked at, so the sweep may conclude."""
    files: list[Walked] = []
    directories: set[str] = set()
    for rel_path in rel_paths:
        candidate = root_abs / rel_path
        if _given_up(moved, candidate.parent):
            break
        try:
            path = confine(root_abs, candidate)
        except PathEscape:
            # Refused as the walk refuses its starting directory outside the root.
            log.warning("library.scan.named_path_outside_root")
            continue
        try:
            if os.path.isjunction(system_path(path)) or not os.path.isfile(system_path(path)):
                continue
            if path.suffix.lower() not in WORTH_OPENING:
                continue
            stat = stat_whole(path)
        except OSError:
            # Gone since the notification, or unreadable: the sweep decides whether it is absent.
            continue
        files.append(
            Walked(rel_path=rel_path, path=path, size=stat.st_size, mtime_ns=stat.st_mtime_ns)
        )
        parent = str(PurePosixPath(rel_path).parent)
        directories.add("." if parent == "." else parent)
    return Walk(files=tuple(files), directories=tuple(sorted(directories)), looked=True)


#: How long a walk whose folder did not answer waits before it asks again.
ROOT_WAIT = 600.0


class FolderStoppedAnswering(JobHeld):
    """The folder being scanned stopped answering partway through: nothing in it was judged. The
    walk waits for it with its attempt handed back, as for a library folder that does not answer."""

    def __init__(self, message: str, *, retry_in: float = ROOT_WAIT) -> None:
        super().__init__(message, retry_in=retry_in)


class RootUnreachable(JobHeld):
    """The library folder did not answer, so the pass did nothing yet.

    Not `RootIsGone` (a row somebody removed): a drive not plugged in, a share that is off. The
    walk waits for it with its attempt handed back, and carries on from its plan once it answers."""

    def __init__(self, message: str, *, retry_in: float = ROOT_WAIT) -> None:
        super().__init__(message, retry_in=retry_in)


FOLDER_MOVING = (
    "Sift is moving a folder in this library folder. The scan continues once that move has "
    "finished."
)


class FolderMoving(JobHeld):
    """A folder is leaving this library folder, or this one is a folder still arriving: its rows
    and its disk disagree until every file has moved, so the walk waits rather than judge them."""

    def __init__(self, message: str = FOLDER_MOVING, *, retry_in: float = ROOT_WAIT) -> None:
        super().__init__(message, retry_in=retry_in)


#: How long a scan waits before it looks again whether another scan of its folder has ended. The
#: one ending starts it (`whole_walks`), so this is for an end nobody told it of, as a restart is.
ANOTHER_SCAN_WAIT = 120.0

ANOTHER_SCAN = (
    "Waiting for an earlier scan of this library folder to finish. This scan starts after that."
)


class AnotherScanRunning(JobHeld):
    """Another scan walks this whole library folder: two at once would read and sweep the same
    files twice, so this one waits and then finds what was added meanwhile."""

    def __init__(self, message: str = ANOTHER_SCAN, *, retry_in: float = ANOTHER_SCAN_WAIT) -> None:
        super().__init__(message, retry_in=retry_in)


def _root_answer(root_abs: Path) -> OSError | None:
    """Whether the root's own directory answers, as the error it gave if not. Blocking.

    One `stat`, before anything else; a root whose path has become a file is as unusable as one
    that is gone."""
    try:
        found = stat_whole(root_abs)
    except OSError as error:
        return error
    if not stat_module.S_ISDIR(found.st_mode):
        return NotADirectoryError(errno.ENOTDIR, "the library path is not a folder")
    return None


def _quiet_from(base: Path, directory: Path) -> Path:
    """The highest folder from `directory` up to `base` that does not answer. Blocking."""
    while base in directory.parents and _root_answer(directory.parent) is not None:
        directory = directory.parent
    return directory


def _walk_confined(root_abs: Path, base: Path, moved: lanes.Moved | None = None) -> Walk:
    """Walk `base` for media, but only once it is proved to sit under the root.

    `os.scandir` follows the *starting* directory, and a folder row can name a link or a junction
    that leads out of the root. A refusal comes back as a walk that SAW NOTHING (`looked` False)."""
    try:
        confine(root_abs, base)
    except PathEscape:
        log.warning("library.scan.folder_outside_root")
        return Walk(files=(), directories=(), looked=False)
    return walk_media(base, moved)


class _Rows(Protocol):
    """The two stores a scan reads its rows through: a job's context, or a plan's."""

    @property
    def library(self) -> LibraryStore: ...

    @property
    def content(self) -> ContentStore: ...


def _renamed(rel_path: str, old: str, new: str) -> str:
    """This path with the folder `old` renamed to `new`, as `LibraryStore.move_folder` rewrites it."""
    if rel_path == old:
        return new
    if rel_path.startswith(old + "/"):
        return new + rel_path[len(old) :]
    return rel_path


@dataclass(frozen=True, slots=True)
class FolderMoves:
    """The folders a pass moves, as (from, to), in the order it moves them.

    A plan makes none of them, so its rows still sit at the old paths: a file is looked up where
    the rows record it now (`before`), and a row is judged at the path it would have (`of`)."""

    pairs: tuple[tuple[str, str], ...] = ()

    def before(self, rel_path: str) -> str:
        """Where the rows record, now, what will be at this path once the moves are made."""
        for was, now in reversed(self.pairs):
            rel_path = _renamed(rel_path, now, was)
        return rel_path

    def after(self, rel_path: str) -> str:
        """Where what the rows record at this path will be once the moves are made."""
        for was, now in self.pairs:
            rel_path = _renamed(rel_path, was, now)
        return rel_path

    def of(self, location: Location) -> Location:
        """A location as it will read once the moves are made; itself when nothing moves."""
        if not self.pairs:
            return location
        archive = location.archive_rel_path
        return replace(
            location,
            rel_path=self.after(location.rel_path),
            archive_rel_path=None if archive is None else self.after(archive),
        )


#: A pass whose folder rows have already moved, or that moves none.
NO_MOVES = FolderMoves()
