# SPDX-License-Identifier: AGPL-3.0-or-later
"""Before library folders change location: what the library knows, compared with what is at the
new place. Folders are listed and never a file opened, except a small random sample read with the
library's own fingerprint. Nothing is written until the change itself."""

from __future__ import annotations

import asyncio
import random
import threading
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Literal

from sift.kernel import lanes
from sift.kernel.access.sentences_pieces import Line, Part, Piece, text_of
from sift.kernel.access.sentences_pieces import said as say_line
from sift.kernel.content.hashing import FileStillChanging, _identity_settled
from sift.kernel.content.library import LibraryStore
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.log import get_logger
from sift.slices.library_roots.walking import _listings

log = get_logger(__name__)

#: How many files of each folder are opened and fingerprinted at the new place.
SAMPLE_SIZE = 24

#: The most files of each kind a check keeps to list: missing, and with another size.
MOST_LISTED = 100

#: Below this share of its files found, a folder is refused: the wrong folder, or a copy not done.
FOUND_AT_LEAST = 0.5

FolderState = Literal["waiting", "listing", "opening", "done", "canceled"]
Verdict = Literal["go", "some_missing", "refused"]

_KNOWN_ARCHIVES = "SELECT rel_path, size_bytes FROM scan_archives WHERE root_id = ?"
_KNOWN_REFUSED = (
    "SELECT rel_path, size_bytes FROM scan_rejections WHERE root_id = ? AND on_disk = 1"
)


@dataclass(slots=True)
class Known:
    """What the library knows of one folder's files, keyed by the path under the folder."""

    sizes: dict[str, int | None] = field(default_factory=dict)
    #: The files whose pictures are inside them.
    archives: set[str] = field(default_factory=set)
    #: The fingerprint of each plain file whose fingerprint is of the current kind.
    identities: dict[str, str] = field(default_factory=dict)
    #: The files Sift has at each path, several for an archive and none for one it skipped.
    assets: dict[str, list[str]] = field(default_factory=dict)


async def known_files(database: Database, library: LibraryStore, root_id: str) -> Known:
    """What the library knows of one folder: an archive's pictures are one file, the archive."""
    known = Known()
    archive_sizes = {
        str(row["rel_path"]): int(row["size_bytes"])
        for row in await database.fetch_all(_KNOWN_ARCHIVES, (root_id,))
    }
    for row in await library.known_places(root_id):
        archive = row["archive_rel_path"]
        known.assets.setdefault(str(archive or row["rel_path"]), []).append(str(row["asset_id"]))
        if archive is not None:
            known.archives.add(str(archive))
            known.sizes[str(archive)] = archive_sizes.get(str(archive))
            continue
        rel_path = str(row["rel_path"])
        size = row["size_bytes"]
        known.sizes[rel_path] = None if size is None else int(size)
        if row["identity"] and int(row["identity_version"]) >= 1:
            known.identities[rel_path] = str(row["identity"])
    for row in await database.fetch_all(_KNOWN_REFUSED, (root_id,)):
        known.sizes.setdefault(str(row["rel_path"]), int(row["size_bytes"]))
    return known


@dataclass(frozen=True, slots=True)
class CheckedFile:
    """One file that isn't as Sift knows it at the new place: its path under the folder, and every
    file of Sift's it stands for, which says who may be shown it."""

    rel_path: str
    assets: tuple[str, ...]


@dataclass(slots=True)
class FolderCheck:
    """One library folder's part of a check, read by the screen while it runs."""

    root_id: str
    name: str
    old_path: Path
    new_path: Path
    state: FolderState = "waiting"
    #: Folders listed at the new place so far, and the files they held.
    folders_listed: int = 0
    files_found: int = 0
    known: int = 0
    same: int = 0
    missing: int = 0
    other_size: int = 0
    unknown: int = 0
    sampled: int = 0
    sample_differs: int = 0
    #: Set when the new place could not be listed at all.
    unreadable: bool = False
    #: What the change writes, from the listing: each file found as the library knows it (its size
    #: and modified time there), and each folder's own time.
    seen: dict[str, tuple[int, int]] = field(default_factory=dict)
    archives: set[str] = field(default_factory=set)
    #: The first of the files `missing` and `other_size` count.
    missing_files: list[CheckedFile] = field(default_factory=list)
    other_size_files: list[CheckedFile] = field(default_factory=list)
    folder_times: dict[str, float | None] = field(default_factory=dict)

    @property
    def verdict(self) -> Verdict | None:
        if self.state != "done":
            return None
        if self.unreadable or self.sample_differs > 0:
            return "refused"
        if self.known and self.same < self.known * FOUND_AT_LEAST:
            return "refused"
        return "some_missing" if self.missing or self.other_size else "go"

    @property
    def said(self) -> str:
        """The result in plain words, with no file named."""
        return text_of(self.line())

    def line(self, missing: Piece | None = None, other_size: Piece | None = None) -> Line:
        """The result for the screen, naming the one missing file and the one with another size
        where they are handed in."""
        if self.state != "done" or self.verdict == "refused":
            return say_line(self._unfinished_or_refused())
        parts: list[Part] = [
            _all_there(self.known)
            if not (self.missing or self.other_size)
            else f"{self.same:,} of {_files(self.known)} are at the new location."
        ]
        if self.missing:
            parts += [
                " ",
                missing or _files(self.missing),
                f" {'aren' if self.missing > 1 else 'isn'}'t there. Sift "
                f"marks {'the files' if self.missing > 1 else 'the file'} missing and keeps everything you "
                f"added, in case the missing {'files turn' if self.missing > 1 else 'file turns'} up.",
            ]
        if self.other_size:
            parts += [
                " ",
                other_size or _files(self.other_size),
                f" {'have' if self.other_size > 1 else 'has'} a "
                "different size at the new location, so Sift will scan "
                f"{'the files' if self.other_size > 1 else 'the file'} again.",
            ]
        if self.unknown:
            parts.append(
                f" {_files(self.unknown)} at the new location "
                f"{'are' if self.unknown > 1 else 'is'} new to Sift."
            )
        return say_line(*parts)

    def _unfinished_or_refused(self) -> str:
        if self.state == "canceled":
            return "Not checked."
        if self.state != "done":
            return "Checking\u2026"
        if self.unreadable:
            return (
                "Sift can't read the new location, so the folder's location won't change. Check "
                "the path, and that Sift is allowed to read the folder."
            )
        if self.sample_differs:
            return (
                f"{_files(self.sample_differs)} Sift opened at the new location "
                f"{'hold' if self.sample_differs > 1 else 'holds'} something different from what "
                "Sift has on record, so the new location looks like another folder. The "
                "folder's location won't change."
            )
        if self.same == 0:
            found = "none of the folder's files"
        else:
            found = f"only {self.same:,} of the folder's {self.known:,} files"
        return (
            f"Sift found {found} at the new location, so the folder's location won't change. "
            "Check the path, and that the copy has finished."
        )


def _all_there(known: int) -> str:
    """Every file Sift knows of a folder found, in words that hold for none and for one."""
    if known == 0:
        return "Sift has no files on record for the folder."
    if known == 1:
        return "The folder's one file is at the new location."
    return f"All {_files(known)} are at the new location."


def _files(count: int) -> str:
    return f"{count:,} file" if count == 1 else f"{count:,} files"


@dataclass(slots=True)
class Check:
    """A check of several library folders' new places, run in the background."""

    id: str
    folders: list[FolderCheck]
    #: What it was asked as, so the change made from it says the same.
    old_start: str
    new_start: str
    stop: threading.Event = field(default_factory=threading.Event)
    task: asyncio.Task[None] | None = None

    @property
    def state(self) -> Literal["running", "done", "canceled"]:
        if any(one.state == "canceled" for one in self.folders):
            return "canceled"
        if all(one.state == "done" for one in self.folders):
            return "done"
        return "running"


def new_check(folders: Sequence[FolderCheck], *, old_start: str, new_start: str) -> Check:
    return Check(id=new_id(), folders=list(folders), old_start=old_start, new_start=new_start)


async def run_check(database: Database, library: LibraryStore, check: Check) -> None:
    """Every folder in turn; a cancel leaves the rest not checked."""
    try:
        for folder in check.folders:
            if check.stop.is_set():
                break
            await _check_folder(database, library, folder, check.stop)
    finally:
        for folder in check.folders:
            if folder.state != "done":
                folder.state = "canceled"


async def _check_folder(
    database: Database, library: LibraryStore, folder: FolderCheck, stop: threading.Event
) -> None:
    known = await known_files(database, library, folder.root_id)
    folder.known = len(known.sizes)
    folder.state = "listing"
    try:
        listed = await lanes.read_moving(
            folder.new_path / "walk",
            partial(_list_place, folder, stop),
            gap=lanes.FIRST_ANSWER_SECONDS,
        )
    except lanes.StoppedAnswering:
        listed = None
    if stop.is_set():
        return
    if listed is None:
        folder.unreadable = True
        folder.state = "done"
        return
    for rel_path, expected in known.sizes.items():
        found = listed.get(rel_path)
        if found is None:
            folder.missing += 1
            _list(folder.missing_files, rel_path, known)
        elif expected is not None and expected != found[0]:
            folder.other_size += 1
            _list(folder.other_size_files, rel_path, known)
        else:
            folder.same += 1
            folder.seen[rel_path] = found
    folder.unknown = sum(1 for rel_path in listed if rel_path not in known.sizes)
    folder.archives = known.archives & folder.seen.keys()
    folder.state = "opening"
    await _sample(folder, known, stop)
    if not stop.is_set():
        folder.state = "done"
    log.info(
        "library.relocation_checked",
        root_id=folder.root_id,
        known=folder.known,
        same=folder.same,
        missing=folder.missing,
        sampled=folder.sampled,
    )


def _list(files: list[CheckedFile], rel_path: str, known: Known) -> None:
    if len(files) < MOST_LISTED:
        files.append(CheckedFile(rel_path, tuple(known.assets.get(rel_path, ()))))


def _list_place(
    folder: FolderCheck, stop: threading.Event, moved: lanes.Moved | None = None
) -> dict[str, tuple[int, int]] | None:
    """Every file worth reading under the new place with its size and modified time, as a scan
    would see them; None when the place itself would not list. Blocking."""
    place = folder.new_path
    files: dict[str, tuple[int, int]] = {}
    looked = False
    with closing(_listings(place, lanes.reads_at_once(place), moved=moved)) as listings:
        for directory, listing in listings:
            if stop.is_set():
                return files
            here = "." if directory == place else directory.relative_to(place).as_posix()
            if listing.error is not None:
                continue
            looked = looked or here == "."
            folder.folders_listed += 1
            folder.folder_times["" if here == "." else here] = listing.seen_at
            for entry_path, stat in listing.files:
                rel_path = Path(entry_path).relative_to(place).as_posix()
                files[rel_path] = (stat.st_size, stat.st_mtime_ns)
                folder.files_found += 1
    return files if looked else None


async def _sample(folder: FolderCheck, known: Known, stop: threading.Event) -> None:
    """A few files opened at the new place and fingerprinted as the library fingerprints them."""
    candidates = sorted(rel_path for rel_path in folder.seen if rel_path in known.identities)
    chosen = random.sample(candidates, min(SAMPLE_SIZE, len(candidates)))
    for rel_path in chosen:
        if stop.is_set():
            return
        path = folder.new_path / rel_path
        size = folder.seen[rel_path][0]
        try:
            identity = await lanes.read(path, partial(_identity_settled, path, size))
        except (OSError, FileStillChanging):
            # Gone or being written to since the listing: not evidence either way.
            continue
        except lanes.StoppedAnswering:
            folder.unreadable = True
            return
        folder.sampled += 1
        if identity != known.identities[rel_path]:
            folder.sample_differs += 1


__all__ = ["Check", "CheckedFile", "FolderCheck", "new_check", "run_check"]
