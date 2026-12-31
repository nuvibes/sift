# SPDX-License-Identifier: AGPL-3.0-or-later
"""How a delete takes files off the disk: several at a time, each one's outcome said back."""

from __future__ import annotations

import asyncio
import contextlib
import errno
import os
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Final, Literal, Protocol

from sift.kernel.content import Location
from sift.kernel.content.still_there import gone
from sift.kernel.lanes import StoppedAnswering, ask, storage_for
from sift.kernel.library_write import held_open as held_open
from sift.kernel.library_write import until_free
from sift.kernel.log import get_logger
from sift.kernel.long_paths import system_path
from sift.kernel.storage_waits import or_undone

log = get_logger(__name__)


#: How many files are unlinked at the same time: a share answers each in its own round trip.
DELETES_ON_A_SHARE: Final = 8
DELETES_ON_A_LOCAL_DISK: Final = 4


#: How many files a delete reads, unlinks and settles together: four rounds of a share's unlinks.
PAGE_FILES: Final = 32

#: How long a delete handed to a task waits for the files a program has open, over all of them: a
#: folder just imported is read file by file, each for a moment.
HELD_WAIT_SECONDS: Final = 30.0
#: The same for a delete whose press waits for its answer.
PRESS_WAIT_SECONDS: Final = 5.0

#: Its writes are sized by what the last one held the writer for, between these many files.
PAGE_FIRST: Final = 4
PAGE_MOST: Final = 200

#: What one of those writes aims to hold the writer for: files differ in what hangs off them, so
#: low enough that most pages of heavy ones end within 100 ms.
WRITE_TARGET_MS: Final = 60.0


def deletes_at_once(path: Path) -> int:
    """How many files of `path`'s storage are unlinked together."""
    return DELETES_ON_A_SHARE if storage_for(path).remote else DELETES_ON_A_LOCAL_DISK


class DriveSilent(OSError):
    """The drive did not say in time whether the file went; it may still go once the drive answers."""

    def __init__(self, stopped: StoppedAnswering) -> None:
        super().__init__(errno.ETIMEDOUT, "the drive stopped responding")
        self.stopped = stopped


def silent_among(errors: Iterable[OSError]) -> StoppedAnswering | None:
    """The drive that kept one of these files by not answering, if one did."""
    return next((one.stopped for one in errors if isinstance(one, DriveSilent)), None)


class ConfirmedGone(FileNotFoundError):
    """The disk was asked a second time, and has nothing at this path."""


def or_confirmed(remove: Callable[[Path], None], path: Path) -> None:
    """`remove` one path. A "not there" is believed only once a second look, by the path as Windows
    takes it whole, says the same: else it is raised as the disk said it, and the entry stays."""
    try:
        remove(path)
    except FileNotFoundError as error:
        if gone(path, Path(path.anchor)):
            raise ConfirmedGone(error.errno, error.strerror, str(path)) from error
        raise


async def _off(unlink: Callable[[Path], None], path: Path) -> None:
    """Unlink one copy, given up on where its drive does not answer."""
    try:
        await ask(path, partial(or_confirmed, unlink, path))
    except StoppedAnswering as stopped:
        raise DriveSilent(stopped) from stopped


#: What the disk said of one copy: it went, it was not there, or it stayed with this error.
Unlinked = tuple[Location, Literal["went", "missing", "kept"], OSError | None]


async def unlink_together(
    resolved: Sequence[tuple[Location, Path]],
    at_once: int,
    unlink: Callable[[Path], None],
    *,
    again: bool = False,
) -> list[Unlinked]:
    """Unlink these copies through `unlink`, `at_once` at a time; what the disk did with each. One
    tried `again` and still held open is not logged, nor asked after, a second time."""
    room = asyncio.Semaphore(max(1, at_once))

    async def one(location: Location, path: Path) -> Unlinked:
        async with room:
            try:
                await _off(unlink, path)
            except ConfirmedGone:
                return location, "missing", None
            except OSError as error:
                return location, "kept", error
            return location, "went", None

    said = list(await asyncio.gather(*(one(location, path) for location, path in resolved)))
    asked = 0
    for (location, what, error), (_, path) in zip(said, resolved, strict=True):
        if what == "kept" and error is not None and not (again and held_open(error)):
            asked += held_open(error)
            await say_kept(location.asset_id, path, error, ask=asked <= HOLDERS_ASKED)
    return said


async def answers_there(folder: Path) -> bool:
    """Whether this folder is there and its drive says so."""
    try:
        return await ask(folder / "any", partial(os.path.isdir, system_path(folder)))
    except StoppedAnswering:
        return False


def took_away(remove: Callable[[Path], None], path: Path) -> bool:
    """Whether `remove` took this path, or found it gone already; never raises."""
    try:
        or_confirmed(remove, path)
    except ConfirmedGone:
        return True
    except OSError:
        return False
    return True


async def directory_off(directory: Path, remove: Callable[[Path], bool]) -> bool:
    """Whether this empty directory went. One that goes after its drive was given up on is put back:
    it is still listed, and its next delete looks for it."""
    went: list[bool] = []

    def put_back() -> None:
        if went[0]:
            with contextlib.suppress(OSError):
                os.mkdir(system_path(directory))

    await or_undone(directory, lambda: went.append(remove(directory)), put_back)
    return went[0]


#: How many held files of one page are asked after: each question costs a fifth of a second.
HOLDERS_ASKED: Final = 4


async def say_kept(asset_id: str, path: Path, error: OSError, *, ask: bool = True) -> None:
    """Log a file the disk kept, with a held one's holders, kept on the error for `held_by_sift`."""
    if not held_open(error):
        log.warning("delete.kept_on_disk", asset_id=asset_id, errno=error.errno)
        return
    # Loaded here: only a refused delete pays for it.
    from sift.kernel import file_holders

    found = await file_holders.who_holds(path) if ask else None
    if found:
        error.__dict__[_BY_SIFT] = all(one.ours for one in found)
    holders = file_holders.described(found) if ask else "not asked"
    log.warning("delete.kept_on_disk", asset_id=asset_id, errno=error.errno, holders=holders)


#: What `say_kept` heard of a held file's holders, on its error: whether each was Sift's own.
_BY_SIFT: Final = "held_by_sift"


def held_by_sift(errors: Sequence[OSError]) -> bool:
    """Whether Sift is what holds these files: every holder that is known is this Sift or a tool it
    started. False where none is known."""
    known = [heard for one in errors if (heard := heard_by_sift(one)) is not None]
    return bool(known) and all(known)


def heard_by_sift(error: OSError) -> bool | None:
    """Whether Sift is what holds this one file, or None where its holders are not known."""
    heard = error.__dict__.get(_BY_SIFT)
    return None if heard is None else bool(heard)


class Tasks(Protocol):
    """The queue, as far as a delete stops the tasks that hold its files open."""

    async def call_off_readers(self, asset_ids: Sequence[str]) -> dict[str, list[str]]: ...

    async def retry(self, job_id: str) -> bool: ...


@dataclass(frozen=True, slots=True)
class HeldWait:
    """The one wait of a delete for the files a program has open: how long, whether it is to go on,
    and who is told how many it waits for, with whether Sift holds them, as that changes. Sift's
    own `tasks` on them, which the deleter fills in, are stopped first: a file's next task began as
    the one before it ended, and a delete found the file open for all of its wait."""

    going_on: Callable[[], bool]
    waiting: Callable[[Sequence[str], bool], Awaitable[None]]
    tasks: Tasks | None = None
    seconds: float = field(default_factory=lambda: HELD_WAIT_SECONDS)
    stopped: dict[str, list[str]] = field(default_factory=dict)

    async def let_go(self, asset_ids: Sequence[str]) -> None:
        """Stop what Sift is doing with these files."""
        if self.tasks is None:
            return
        for asset_id, jobs in (await self.tasks.call_off_readers(asset_ids)).items():
            self.stopped.setdefault(asset_id, []).extend(jobs)

    async def give_back(self, stayed: Iterable[str]) -> None:
        """Queue again what was stopped for the files that stayed."""
        if self.tasks is None:
            return
        for asset_id in stayed:
            for job_id in self.stopped.pop(asset_id, ()):
                await self.tasks.retry(job_id)

    async def say(self, held: Mapping[str, OSError]) -> None:
        """The files still waited for, by id, each with what the disk said."""
        if held:
            await self.waiting(list(held), held_by_sift(list(held.values())))


async def _nobody(_held: Sequence[str], _by_sift: bool) -> None:
    return None


def while_pressed() -> HeldWait:
    """The wait of a delete whose press is waiting, which shows no count."""
    return HeldWait(lambda: True, _nobody, seconds=PRESS_WAIT_SECONDS)


class ChangedMeanwhile(Exception):
    """The file was written to while its delete waited for it."""


async def unlink_once_free(
    location: Location,
    path: Path,
    unlink: Callable[[Path], None],
    wait: HeldWait,
    *,
    seconds: float,
) -> None:
    """Unlink one copy, trying again for `seconds` while a program has it open; what the disk last
    said is raised."""
    refused: list[OSError] = []
    asset_id = location.asset_id

    async def tried() -> bool:
        if refused:
            await wait.let_go([asset_id])
            if await changed_since({asset_id: [(location, path)]}):
                raise ChangedMeanwhile
        try:
            await _off(unlink, path)
        except OSError as error:
            if not held_open(error):
                raise
            refused.append(error)
            return False
        return True

    went = False
    try:
        went = await until_free(tried, seconds=seconds)
    finally:
        if not went:
            await wait.give_back([asset_id])
    if not went:
        raise refused[-1]


#: A location keeps its age in whole seconds; the scan compares nanoseconds.
NANOSECONDS: Final = 1_000_000_000


async def changed_since(page: Mapping[str, Sequence[tuple[Location, Path]]]) -> list[str]:
    """`not_as_recorded`, of a drive that may not answer: the delete itself then says so."""
    path = next((at for pairs in page.values() for _one, at in pairs), None)
    if path is None:
        return []
    try:
        return await ask(path, partial(not_as_recorded, page))
    except StoppedAnswering:
        return []


def not_as_recorded(page: Mapping[str, Sequence[tuple[Location, Path]]]) -> list[str]:
    """The files of these with a copy whose size or age is not what Sift recorded: another file
    is at that place now, or the file has been written to since."""
    return [
        asset_id for asset_id, pairs in page.items() if any(_changed(one, at) for one, at in pairs)
    ]


def _changed(location: Location, path: Path) -> bool:
    try:
        now = os.stat(system_path(path))
    except OSError:
        # Not there, or not to be asked: the delete itself says which.
        return False
    return (location.size_bytes is not None and now.st_size != location.size_bytes) or (
        location.mtime is not None
        # Kept in whole seconds, cut from either number by who wrote it.
        and location.mtime not in (now.st_mtime_ns // NANOSECONDS, int(now.st_mtime))
    )
