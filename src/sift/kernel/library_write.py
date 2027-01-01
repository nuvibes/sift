# SPDX-License-Identifier: AGPL-3.0-or-later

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
from sift.kernel.refused import Answered
from sift.kernel.storage_waits import NOT_ANSWERING, or_undone

log = get_logger(__name__)


class LibraryWriteRefused(Answered):
    status = 400

    for_a_person = True

    def __init__(
        self, message: str = "", *, counted: str | None = None, names: str | None = None
    ) -> None:
        super().__init__(message)
        self.counted = counted or message
        self.names = names


_REFUSED_BECAUSE = {
    "missing": " because Sift couldn't find the file or folder",
    "refused-write": (
        " because Sift doesn't have permission to change the folder, or another app is"
        " using the file"
    ),
    "disk-full": " because the disk is full",
}


def because(failure: OSError) -> str:
    from sift.kernel.jobs.failure_words import kind_of

    number = failure.errno
    code = getattr(failure, "winerror", None)
    log.info("library.change_refused", error=type(failure).__name__, errno=number, winerror=code)
    if refused_for_length(failure):
        return " because its full path is too long for Windows"
    kind = kind_of(f"{type(failure).__name__}: [errno {number}] [winerror {code}]")
    return "" if kind is None else _REFUSED_BECAUSE.get(kind.name, "")


@dataclass(frozen=True, slots=True)
class Staged:
    asset_id: str
    location_id: str
    root_id: str
    folder_id: str | None
    rel_path: str
    filename: str
    working: Path


@dataclass(frozen=True, slots=True)
class Placed:
    root_id: str
    folder_id: str | None
    rel_path: str
    filename: str
    path: Path


@dataclass(frozen=True, slots=True)
class Room:
    said: str
    coming: bool


async def forget_folder(library: LibraryStore, access: Repository, folder_id: str) -> bool:
    folder = await library.get_folder(folder_id)
    if folder is None:
        return False
    under = await library.folders_under(folder)
    await access.keep_what_folders_held([folder.id, *(inside.id for inside in under)])
    for inside in under:
        await access.forget_object(ObjectType.FOLDER, inside.id)
    await access.forget_object(ObjectType.FOLDER, folder.id)
    return await library.remove_folder(folder.id)


async def require_root(library: LibraryStore, root_id: str) -> Root:
    root = await library.get_root(root_id)
    if root is None:
        raise LibraryWriteRefused("The folder this file was in isn't in your library anymore.")
    return root


DELETE_COST = "Sift can't delete anything in the folder"


async def check_folder_may_change(
    directory: Path, *, so: str = LIBRARY_COST, making: Making = "file"
) -> None:
    asked = partial(check_folder_writable, directory, so=so, making=making)
    try:
        await lanes.ask(directory / "any", asked)
    except LibraryError as refusal:
        raise LibraryWriteRefused(str(refusal)) from refusal


async def check_may_change(
    directory: Path, *, so: str = LIBRARY_COST, making: Making = "file"
) -> None:
    await _refused_if_silent(check_folder_may_change(directory, so=so, making=making))


async def ask_or_refuse[T](folder: Path, question: Callable[[], T]) -> T:
    return await _refused_if_silent(lanes.ask(folder / "any", question))


async def _refused_if_silent[T](asked: Awaitable[T]) -> T:
    try:
        return await asked
    except lanes.StoppedAnswering as stopped:
        raise LibraryWriteRefused(NOT_ANSWERING) from stopped


FOLDER_TOO_LONG = "That folder's full path is too long for Windows. Choose a shorter name."


ASKED_TOGETHER = 200


async def deletes_anyway(target: Path) -> bool:
    try:
        return await ask_or_refuse(target.parent, partial(may_delete, target))
    except LibraryWriteRefused:
        return False


def _kept_of(targets: Sequence[Path]) -> set[Path]:
    return {one for one in targets if not may_delete(one)}


async def those_kept(folder: Path, targets: Sequence[Path], *, seconds: float) -> set[Path]:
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
    await check_may_change(directory, making="folder")
    try:
        wanted = check_folder_name(name)
    except InvalidFilename as refusal:
        raise LibraryWriteRefused(str(refusal)) from refusal

    made = directory / wanted
    if too_long(made):
        raise LibraryWriteRefused(FOLDER_TOO_LONG)
    if await _is_there(made):
        raise LibraryWriteRefused(
            f'A file or folder named "{wanted}" already exists in that folder. Choose a'
            " different name."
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


_HELD_OPEN = frozenset({32, 33})
# quirk: Windows says access denied, not in use, of a folder with an open file in it
_ACCESS_DENIED = 5
HELD_WAIT_SECONDS = 5.0
HELD_TRY_SECONDS = 0.1


def held_open(error: OSError) -> bool:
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
    until = time.monotonic() + seconds
    while not await attempt():
        if time.monotonic() >= until or not going_on():
            return False
        await asyncio.sleep(HELD_TRY_SECONDS)
        if not going_on():
            return False
    return True


async def _rename_once_free(source: Path, destination: Path, let_go: Callable[[], None]) -> None:
    refused: list[OSError] = []
    # quirk: os.replace on Windows replaces a file with a directory without complaint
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
    await check_may_change(source.parent)
    await check_may_change(destination.parent)

    if source == destination:
        return
    if source in destination.parents:
        raise LibraryWriteRefused("You can't move a folder into itself.")
    if await _is_there(destination):
        raise LibraryWriteRefused(
            f'A file or folder named "{destination.name}" already exists in that folder.'
            " Rename one of them or choose another folder."
        )
    try:
        await _rename_once_free(source, destination, let_go)
    except OSError as failure:
        raise LibraryWriteRefused(
            f"Sift couldn't move that folder {because(failure)}. Close any apps using its"
            " files, then try again."
        ) from failure
