# SPDX-License-Identifier: AGPL-3.0-or-later
"""How a delete takes files off the disk: several at a time, each one's outcome said back."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, Literal, Protocol

from sift.kernel.content import Location
from sift.kernel.lanes import storage_for
from sift.kernel.library_write import held_open as held_open
from sift.kernel.log import get_logger

log = get_logger(__name__)


#: How many files are unlinked at the same time: a share answers each in its own round trip.
DELETES_ON_A_SHARE: Final = 8
DELETES_ON_A_LOCAL_DISK: Final = 4


#: How many files a delete reads, unlinks and settles together: four rounds of a share's unlinks.
PAGE_FILES: Final = 32

#: How long a delete handed to a task waits for the files a program has open, over all of them: a
#: folder just imported is read file by file, each for a moment.
HELD_WAIT_SECONDS: Final = 30.0

#: Its writes are sized by what the last one held the writer for, between these many files.
PAGE_FIRST: Final = 4
PAGE_MOST: Final = 200

#: What one of those writes aims to hold the writer for: files differ in what hangs off them, so
#: low enough that most pages of heavy ones end within 100 ms.
WRITE_TARGET_MS: Final = 60.0


def deletes_at_once(path: Path) -> int:
    """How many files of `path`'s storage are unlinked together."""
    return DELETES_ON_A_SHARE if storage_for(path).remote else DELETES_ON_A_LOCAL_DISK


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
                await asyncio.to_thread(unlink, path)
            except FileNotFoundError:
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
    own `tasks` on them are stopped first: a file's next task began as the one before it ended, and
    a delete found the file open for all of its wait."""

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


#: A location keeps its age in whole seconds; the scan compares nanoseconds.
NANOSECONDS: Final = 1_000_000_000


def not_as_recorded(page: Mapping[str, Sequence[tuple[Location, Path]]]) -> list[str]:
    """The files of these with a copy whose size or age is not what Sift recorded: another file
    is at that place now, or the file has been written to since."""
    return [
        asset_id for asset_id, pairs in page.items() if any(_changed(one, at) for one, at in pairs)
    ]


def _changed(location: Location, path: Path) -> bool:
    try:
        now = path.stat()
    except OSError:
        # Not there, or not to be asked: the delete itself says which.
        return False
    return (location.size_bytes is not None and now.st_size != location.size_bytes) or (
        location.mtime is not None
        # Kept in whole seconds, cut from either number by who wrote it.
        and location.mtime not in (now.st_mtime_ns // NANOSECONDS, int(now.st_mtime))
    )
