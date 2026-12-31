# SPDX-License-Identifier: AGPL-3.0-or-later
"""The one place that decides whether a write into somebody's library is allowed.

A second copy of the check is refused by `tests/gates/test_one_write_door.py`."""

from __future__ import annotations

import asyncio
import errno
import os
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from sift.kernel import lanes
from sift.kernel.access import ObjectType, Repository
from sift.kernel.content.library import (
    LIBRARY_COST,
    LibraryError,
    LibraryStore,
    Root,
    check_folder_writable,
)
from sift.kernel.filenames import InvalidFilename, check_folder_name
from sift.kernel.log import get_logger
from sift.kernel.long_paths import refused_for_length, system_path, too_long
from sift.kernel.paths import Making, may_delete
from sift.kernel.storage_waits import NOT_ANSWERING, or_undone

log = get_logger(__name__)


class LibraryWriteRefused(Exception):
    """A write into a library folder will not be carried out; the message is for the person.
    `counted` is the same reason naming no file, for a run that counts the files it left by it, and
    `names` the file, where such a run is to name one of them."""

    for_a_person = True

    def __init__(
        self, message: str = "", *, counted: str | None = None, names: str | None = None
    ) -> None:
        super().__init__(message)
        self.counted = counted or message
        self.names = names


#: Why the system refused a change to a file or a folder, by the kind of failure it is. Its own
#: words are for the log: they name the wrong thing as often as the right one.
_REFUSED_BECAUSE = {
    "missing": " because the file or the folder couldn't be found",
    "refused-write": (
        " because Sift isn't allowed to change the folder, or another program is using the file"
    ),
    "disk-full": " because the disk is full",
}


def because(failure: OSError) -> str:
    """The end of a sentence that says why the system refused, or nothing where that is not known."""
    from sift.kernel.jobs.failure_words import kind_of

    number = failure.errno
    code = getattr(failure, "winerror", None)
    log.info("library.change_refused", error=type(failure).__name__, errno=number, winerror=code)
    if refused_for_length(failure):
        return " because its full path is too long for Windows to open"
    kind = kind_of(f"{type(failure).__name__}: [errno {number}] [winerror {code}]")
    return "" if kind is None else _REFUSED_BECAUSE.get(kind.name, "")


@dataclass(frozen=True, slots=True)
class Staged:
    """A name claimed in a library folder, and a scratch path beside it to build the file at.

    Same folder, so finishing is an atomic rename; no media extension, so the scan skips it."""

    asset_id: str
    location_id: str
    root_id: str
    folder_id: str | None
    rel_path: str
    filename: str
    working: Path


@dataclass(frozen=True, slots=True)
class Placed:
    """Where a produced file ended up, once it was really there."""

    root_id: str
    folder_id: str | None
    rel_path: str
    filename: str
    path: Path


@dataclass(frozen=True, slots=True)
class Room:
    """What can be done about a full disk: files on their way off it, or why they wait."""

    said: str
    #: Files are being moved off the disk, so whatever needs the room can wait and look again.
    coming: bool


async def forget_folder(library: LibraryStore, access: Repository, folder_id: str) -> bool:
    """Forget a folder and its subtree; grants go first, as a leftover could name a reused id."""
    folder = await library.get_folder(folder_id)
    if folder is None:
        # Already gone by cascade from an ancestor.
        return False
    under = await library.folders_under(folder)
    # First: a hide or a restrict that reached a file through one of these stays with the file.
    await access.keep_what_folders_held([folder.id, *(inside.id for inside in under)])
    for inside in under:
        await access.forget_object(ObjectType.FOLDER, inside.id)
    await access.forget_object(ObjectType.FOLDER, folder.id)
    return await library.remove_folder(folder.id)


async def require_root(library: LibraryStore, root_id: str) -> Root:
    """The root a file belongs to, refused as a sentence when it has left the library."""
    root = await library.get_root(root_id)
    if root is None:
        raise LibraryWriteRefused("The folder this file was in is no longer part of your library.")
    return root


#: What a folder that refuses writing costs a delete, for `check_folder_writable`'s sentence.
DELETE_COST = "Sift can't delete anything in the folder"


async def check_folder_may_change(
    directory: Path, *, so: str = LIBRARY_COST, making: Making = "file"
) -> None:
    """Refuse in a sentence unless Sift may write into this folder (never its parent) now. A folder
    that doesn't answer is `lanes.StoppedAnswering`, which a task waits out."""
    asked = partial(check_folder_writable, directory, so=so, making=making)
    try:
        await lanes.ask(directory / "any", asked)
    except LibraryError as refusal:
        raise LibraryWriteRefused(str(refusal)) from refusal


async def check_may_change(
    directory: Path, *, so: str = LIBRARY_COST, making: Making = "file"
) -> None:
    """The way in for a press, which is refused where the folder doesn't answer."""
    await _refused_if_silent(check_folder_may_change(directory, so=so, making=making))


async def ask_or_refuse[T](folder: Path, question: Callable[[], T]) -> T:
    """One blocking question about a library folder on the way to a change in it, refused where the
    folder doesn't answer."""
    return await _refused_if_silent(lanes.ask(folder / "any", question))


async def _refused_if_silent[T](asked: Awaitable[T]) -> T:
    try:
        return await asked
    except lanes.StoppedAnswering as stopped:
        raise LibraryWriteRefused(NOT_ANSWERING) from stopped


FOLDER_TOO_LONG = (
    "That folder's full path would be too long for Windows to open, so choose a shorter name."
)


#: How many files of one folder are asked about in one go to its disk.
ASKED_TOGETHER = 200


async def deletes_anyway(target: Path) -> bool:
    """Whether this file or folder can be deleted though `check_may_change` refuses its folder: the
    disk can keep new files out and still allow the ones there to go. One that is silent does not."""
    try:
        return await ask_or_refuse(target.parent, partial(may_delete, target))
    except LibraryWriteRefused:
        return False


def _kept_of(targets: Sequence[Path]) -> set[Path]:
    return {one for one in targets if not may_delete(one)}


async def those_kept(folder: Path, targets: Sequence[Path], *, seconds: float) -> set[Path]:
    """Which of these files in a folder `check_may_change` refuses stay, each asked about for itself
    for `seconds` in all; one not asked about by then is not among them. A silent one stays."""
    until = time.monotonic() + seconds
    kept: set[Path] = set()
    for start in range(0, len(targets), ASKED_TOGETHER):
        if time.monotonic() >= until:
            break
        some = targets[start : start + ASKED_TOGETHER]
        try:
            kept |= await ask_or_refuse(folder, partial(_kept_of, some))
        except LibraryWriteRefused:
            return kept.union(targets[start:])
    return kept


async def create_directory(directory: Path, name: str) -> Path:
    """Make one folder inside a library, or refuse in a sentence somebody can act on."""
    await check_may_change(directory, making="folder")
    try:
        wanted = check_folder_name(name)
    except InvalidFilename as refusal:
        raise LibraryWriteRefused(str(refusal)) from refusal

    made = directory / wanted
    if too_long(made):
        raise LibraryWriteRefused(FOLDER_TOO_LONG)
    # `mkdir` alone is race-safe; this check only gives a better sentence than the system's.
    if await _is_there(made):
        raise LibraryWriteRefused(
            f'A file or folder named "{wanted}" is already in that folder, so choose a different '
            "name."
        )
    try:
        await _refused_if_silent(
            or_undone(
                made, partial(os.mkdir, system_path(made)), partial(os.rmdir, system_path(made))
            )
        )
    except OSError as failure:
        raise LibraryWriteRefused(
            f'Sift couldn\'t create a folder called "{wanted}" there{because(failure)}.'
        ) from failure
    return made


async def _is_there(path: Path) -> bool:
    return await _refused_if_silent(lanes.ask(path, partial(os.path.exists, system_path(path))))


#: Windows' sharing and lock violations: a program has the file open.
_HELD_OPEN = frozenset({32, 33})
#: And its access refusal, which is also what it says of a folder with an open file in it.
_ACCESS_DENIED = 5
#: How long a move waits for the files in the folder to be closed, and how often whatever waits for
#: one tries again. Sift's own tasks open every file they read, so a folder just imported is held
#: file by file.
HELD_WAIT_SECONDS = 5.0
HELD_TRY_SECONDS = 0.1


def held_open(error: OSError) -> bool:
    """Whether the disk refused because a program has the file open."""
    return getattr(error, "winerror", None) in _HELD_OPEN or error.errno in (
        errno.EBUSY,
        errno.ETXTBSY,
    )


async def until_free(
    attempt: Callable[[], Awaitable[bool]],
    *,
    seconds: float,
    going_on: Callable[[], bool] = lambda: True,
) -> bool:
    """Try something a program's open file stands in the way of until `attempt` says it is done, for
    `seconds` over all its tries and while `going_on`. Whether it was done."""
    until = time.monotonic() + seconds
    while not await attempt():
        if time.monotonic() >= until or not going_on():
            return False
        await asyncio.sleep(HELD_TRY_SECONDS)
        if not going_on():
            return False
    return True


async def _rename_once_free(source: Path, destination: Path, let_go: Callable[[], None]) -> None:
    """Rename a folder, trying again for a moment while something in it is open."""
    refused: list[OSError] = []
    # Not `os.replace`: on Windows it replaces a file with a directory without complaint.
    rename = partial(os.rename, system_path(source), system_path(destination))
    back = partial(os.rename, system_path(destination), system_path(source))

    async def renamed() -> bool:
        try:
            await _refused_if_silent(or_undone(destination, rename, back))
        except OSError as failure:
            if not held_open(failure) and getattr(failure, "winerror", None) != _ACCESS_DENIED:
                raise
            refused.append(failure)
            let_go()
            return False
        return True

    if not await until_free(renamed, seconds=HELD_WAIT_SECONDS):
        raise refused[-1]


def _nobody() -> None:
    return None


async def move_directory(
    source: Path, destination: Path, let_go: Callable[[], None] = _nobody
) -> None:
    """Rename or move a folder inside a library, refusing a move into itself. `let_go` is asked each
    time a file in it is open: Sift's own tasks on it stop there (`being_moved`)."""
    await check_may_change(source.parent)
    await check_may_change(destination.parent)

    if source == destination:
        return
    if source in destination.parents:
        raise LibraryWriteRefused("You can't move a folder inside itself.")
    if await _is_there(destination):
        raise LibraryWriteRefused(
            f'A file or folder named "{destination.name}" is already in that folder, so rename '
            "one of the two or choose another folder."
        )
    try:
        await _rename_once_free(source, destination, let_go)
    except OSError as failure:
        raise LibraryWriteRefused(
            f"Sift couldn't move that folder{because(failure)}. Check that nothing in it is open "
            "in another program, and try again."
        ) from failure
