# SPDX-License-Identifier: AGPL-3.0-or-later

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

SAMPLE_SIZE = 24

MOST_LISTED = 100

FOUND_AT_LEAST = 0.5

FolderState = Literal["waiting", "listing", "opening", "done", "canceled"]
Verdict = Literal["go", "some_missing", "refused"]

_KNOWN_ARCHIVES = "SELECT rel_path, size_bytes FROM scan_archives WHERE root_id = ?"
_KNOWN_REFUSED = (
    "SELECT rel_path, size_bytes FROM scan_rejections WHERE root_id = ? AND on_disk = 1"
)


@dataclass(slots=True)
class Known:
    sizes: dict[str, int | None] = field(default_factory=dict)
    archives: set[str] = field(default_factory=set)
    identities: dict[str, str] = field(default_factory=dict)
    assets: dict[str, list[str]] = field(default_factory=dict)


async def known_files(database: Database, library: LibraryStore, root_id: str) -> Known:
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
    rel_path: str
    assets: tuple[str, ...]


@dataclass(slots=True)
class FolderCheck:
    root_id: str
    name: str
    old_path: Path
    new_path: Path
    state: FolderState = "waiting"
    folders_listed: int = 0
    files_found: int = 0
    known: int = 0
    same: int = 0
    missing: int = 0
    other_size: int = 0
    unknown: int = 0
    sampled: int = 0
    sample_differs: int = 0
    unreadable: bool = False
    seen: dict[str, tuple[int, int]] = field(default_factory=dict)
    archives: set[str] = field(default_factory=set)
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
        return text_of(self.line())

    def line(self, missing: Piece | None = None, other_size: Piece | None = None) -> Line:
        if self.state != "done" or self.verdict == "refused":
            return say_line(self._unfinished_or_refused())
        parts: list[Part] = [
            _all_there(self.known)
            if not (self.missing or self.other_size)
            else f"{self.same:,} of {_files(self.known)} are in the new location."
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
                f"  {'have' if self.other_size > 1 else 'has'} a different size in the new"
                f" location, so Sift scans {'the files' if self.other_size > 1 else 'the file'}"
                " again.",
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
                "Sift couldn't open the new location, so the folder's location didn't change."
                " Check the path and the permissions."
            )
        if self.sample_differs:
            return (
                f"{_files(self.sample_differs)} in the new location "
                f"{"don't" if self.sample_differs > 1 else "doesn't"} match the folder's files, so"
                " the folder's location didn't change."
            )
        if self.same == 0:
            found = "none of the folder's files"
        else:
            found = f"only {self.same:,} of the folder's {self.known:,} files"
        return (
            f"Sift only found {found} in the new location, so the folder's location"
            " didn't change. Check the path and that you finished copying."
        )


def _all_there(known: int) -> str:
    if known == 0:
        return "Sift doesn't have any files from the folder."
    if known == 1:
        return "The folder's only file is in the new location."
    return f"All {_files(known)} are in the new location."


def _files(count: int) -> str:
    return f"{count:,} file" if count == 1 else f"{count:,} files"


@dataclass(slots=True)
class Check:
    id: str
    folders: list[FolderCheck]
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
            continue
        except lanes.StoppedAnswering:
            folder.unreadable = True
            return
        folder.sampled += 1
        if identity != known.identities[rel_path]:
            folder.sample_differs += 1


__all__ = ["Check", "CheckedFile", "FolderCheck", "new_check", "run_check"]
