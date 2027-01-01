# SPDX-License-Identifier: AGPL-3.0-or-later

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


WORTH_OPENING = ALLOWED_EXTENSIONS | ARCHIVE_EXTENSIONS


_STILL_EXTENSIONS = frozenset(
    extension
    for media in ALLOWED_MEDIA
    if media.kind is not Kind.VIDEO
    for extension in media.extensions
)


class RootIsGone(NoLongerApplies):
    pass


class FolderIsGone(NoLongerApplies):
    pass


ROOT_GONE = "You removed the library folder before Sift scanned it."
FOLDER_GONE = "You removed the folder before Sift scanned it."


@dataclass(frozen=True, slots=True)
class Walked:
    rel_path: str
    path: Path
    size: int
    mtime_ns: int


@dataclass(frozen=True, slots=True)
class Walk:
    files: tuple[Walked, ...]
    directories: tuple[str, ...]
    mtimes: dict[str, float | None] = field(default_factory=dict)
    looked: bool = True
    unlisted: tuple[str, ...] = ()


def _worth_reading(entry: os.DirEntry[str], path: str, stack: list[Path]) -> os.stat_result | None:
    # quirk: Python says a Windows junction is no symlink, and anybody may make one
    try:
        if entry.is_junction():
            return None
        if entry.is_dir(follow_symlinks=False):
            stack.append(Path(path))
            return None
        if not entry.is_file(follow_symlinks=False):
            return None
        if Path(entry.name).suffix.lower() not in WORTH_OPENING:
            return None
        return entry.stat(follow_symlinks=False)
    except OSError:
        return None


class FileFacts(Protocol):
    @property
    def st_size(self) -> int: ...

    @property
    def st_mtime_ns(self) -> int: ...


@dataclass(frozen=True, slots=True)
class _Listing:
    seen_at: float | None
    error: OSError | None = None
    files: tuple[tuple[str, FileFacts], ...] = ()
    subdirectories: tuple[Path, ...] = ()


def _scanned(directory: Path) -> tuple[list[tuple[str, FileFacts]], list[Path]]:
    subdirectories: list[Path] = []
    files: list[tuple[str, FileFacts]] = []
    for entry in list(os.scandir(system_path(directory))):
        path = os.path.join(str(directory), entry.name)
        stat = _worth_reading(entry, path, subdirectories)
        if stat is not None:
            files.append((path, stat))
    return files, subdirectories


def _fetched(directory: Path) -> tuple[list[tuple[str, FileFacts]], list[Path]]:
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


_LISTER = _fetched if sys.platform == "win32" else _scanned


def _list(directory: Path) -> _Listing:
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
    if moved is None:
        return False
    if moved.abandoned:
        return True
    moved(directory)
    return False


def walk_media(root: Path, moved: lanes.Moved | None = None) -> Walk:
    files: list[Walked] = []
    directories: list[str] = []
    mtimes: dict[str, float | None] = {}
    unlisted: list[str] = []
    looked = False
    with closing(_listings(root, lanes.reads_at_once(root), moved=moved)) as listings:
        for directory, listing in listings:
            here = "." if directory == root else str(directory.relative_to(root).as_posix())
            if listing.error is not None:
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
    files: list[Walked] = []
    directories: set[str] = set()
    for rel_path in rel_paths:
        candidate = root_abs / rel_path
        if _given_up(moved, candidate.parent):
            break
        try:
            path = confine(root_abs, candidate)
        except PathEscape:
            log.warning("library.scan.named_path_outside_root")
            continue
        try:
            if os.path.isjunction(system_path(path)) or not os.path.isfile(system_path(path)):
                continue
            if path.suffix.lower() not in WORTH_OPENING:
                continue
            stat = stat_whole(path)
        except OSError:
            continue
        files.append(
            Walked(rel_path=rel_path, path=path, size=stat.st_size, mtime_ns=stat.st_mtime_ns)
        )
        parent = str(PurePosixPath(rel_path).parent)
        directories.add("." if parent == "." else parent)
    return Walk(files=tuple(files), directories=tuple(sorted(directories)), looked=True)


ROOT_WAIT = 600.0


class FolderStoppedAnswering(JobHeld):
    def __init__(self, message: str, *, retry_in: float = ROOT_WAIT) -> None:
        super().__init__(message, retry_in=retry_in)


class RootUnreachable(JobHeld):
    def __init__(self, message: str, *, retry_in: float = ROOT_WAIT) -> None:
        super().__init__(message, retry_in=retry_in)


FOLDER_MOVING = "Sift is moving a folder in this library folder. The scan continues when it's done."


class FolderMoving(JobHeld):
    def __init__(self, message: str = FOLDER_MOVING, *, retry_in: float = ROOT_WAIT) -> None:
        super().__init__(message, retry_in=retry_in)


ANOTHER_SCAN_WAIT = 120.0

ANOTHER_SCAN = "Waiting for an earlier scan of this library folder to finish."


class AnotherScanRunning(JobHeld):
    def __init__(self, message: str = ANOTHER_SCAN, *, retry_in: float = ANOTHER_SCAN_WAIT) -> None:
        super().__init__(message, retry_in=retry_in)


def _root_answer(root_abs: Path) -> OSError | None:
    try:
        found = stat_whole(root_abs)
    except OSError as error:
        return error
    if not stat_module.S_ISDIR(found.st_mode):
        return NotADirectoryError(errno.ENOTDIR, "the library path is not a folder")
    return None


def _quiet_from(base: Path, directory: Path) -> Path:
    while base in directory.parents and _root_answer(directory.parent) is not None:
        directory = directory.parent
    return directory


def _walk_confined(root_abs: Path, base: Path, moved: lanes.Moved | None = None) -> Walk:
    try:
        confine(root_abs, base)
    except PathEscape:
        log.warning("library.scan.folder_outside_root")
        return Walk(files=(), directories=(), looked=False)
    return walk_media(base, moved)


class _Rows(Protocol):
    @property
    def library(self) -> LibraryStore: ...

    @property
    def content(self) -> ContentStore: ...


def _renamed(rel_path: str, old: str, new: str) -> str:
    if rel_path == old:
        return new
    if rel_path.startswith(old + "/"):
        return new + rel_path[len(old) :]
    return rel_path


@dataclass(frozen=True, slots=True)
class FolderMoves:
    pairs: tuple[tuple[str, str], ...] = ()

    def before(self, rel_path: str) -> str:
        for was, now in reversed(self.pairs):
            rel_path = _renamed(rel_path, now, was)
        return rel_path

    def after(self, rel_path: str) -> str:
        for was, now in self.pairs:
            rel_path = _renamed(rel_path, was, now)
        return rel_path

    def of(self, location: Location) -> Location:
        if not self.pairs:
            return location
        archive = location.archive_rel_path
        return replace(
            location,
            rel_path=self.after(location.rel_path),
            archive_rel_path=None if archive is None else self.after(archive),
        )


NO_MOVES = FolderMoves()
