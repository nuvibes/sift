# SPDX-License-Identifier: AGPL-3.0-or-later
"""A folder's files going from the disk: a page at a time, then those a program had open again."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from sift.kernel.jobs.file_gone import being_deleted
from sift.kernel.library_write import until_free
from sift.slices.delete.copies import Placed
from sift.slices.delete.outcome import FolderCleared
from sift.slices.delete.unlinking import (
    PAGE_FILES,
    HeldWait,
    changed_since,
    held_open,
    silent_among,
)

#: Told how many of a folder's files were reached and which of the last page went, and answers
#: whether to go on.
FolderProgress = Callable[[int, list[str]], Awaitable[bool]]


class TakePage(Protocol):
    """Takes a page off the disk: how many files ended, and what kept each file that stayed."""

    def __call__(
        self, page: Mapping[str, Placed], *, again: bool
    ) -> Awaitable[tuple[int, dict[str, OSError]]]: ...


@dataclass
class Clearing:
    """One run at a folder's files, and what it has come to."""

    copies: Mapping[str, Placed]
    added: Mapping[str, int]
    take: TakePage
    #: Whether a file that is not the one Sift recorded stays.
    recorded: bool
    starting: Callable[[list[str]], Awaitable[None]] | None = None
    progress: FolderProgress | None = None
    ended: int = 0
    kept: dict[str, OSError] = field(default_factory=dict)
    changed: dict[str, int] = field(default_factory=dict)
    went: list[str] = field(default_factory=list)

    async def pages(self) -> tuple[str, ...]:
        """Every file once. The files not reached, where the delete was stopped between pages."""
        files = sorted(self.copies)
        for start in range(0, len(files), PAGE_FILES):
            asked = files[start : start + PAGE_FILES]
            reached = start + len(asked)
            page = await self._as_recorded(asked)
            if page and self.starting is not None:
                await self.starting(list(page))
            gone = await self._off(page)
            if self.progress is not None and not await self.progress(reached, gone):
                return tuple(files[reached:])
        return ()

    async def wait(self, wait: HeldWait) -> tuple[str, ...]:
        """The files a program had open, tried again until each has gone or the wait is over. Those
        still held where the delete was stopped are given back, as not reached; where the time was
        up they stay in `kept`."""
        if not self._held():
            return ()

        async def tried() -> bool:
            return await self._try_again(wait)

        await self._tell_waiting(wait)
        await until_free(tried, seconds=wait.seconds, going_on=wait.going_on)
        held = self._held()
        await wait.give_back(held)
        if not held or wait.going_on():
            return ()
        for one in held:
            del self.kept[one]
        return tuple(held)

    def cleared(
        self, *, directories: int = 0, left_behind: bool = True, left: tuple[str, ...] = ()
    ) -> FolderCleared:
        return FolderCleared(
            files=sum(len(self.copies[one]) for one in self.went),
            assets=len(self.went),
            directories=directories,
            left_behind=left_behind,
            left=left,
            kept=self.kept,
            added=self.added,
            changed=self.changed,
        )

    def _held(self) -> list[str]:
        return [one for one in sorted(self.kept) if held_open(self.kept[one])]

    async def _tell_waiting(self, wait: HeldWait) -> None:
        held = self._held()
        if self.starting is not None:
            await self.starting(held)
        await wait.say({one: self.kept[one] for one in held})

    async def _try_again(self, wait: HeldWait) -> bool:
        files = self._held()
        gone: list[str] = []
        for start in range(0, len(files), PAGE_FILES):
            if start and not wait.going_on():
                break
            await wait.let_go(files[start : start + PAGE_FILES])
            page = await self._as_recorded(files[start : start + PAGE_FILES])
            gone += await self._off(page, again=True)
        if gone and self.progress is not None:
            await self.progress(len(self.went), gone)
        held = self._held()
        if held and len(held) < len(files):
            await self._tell_waiting(wait)
        return not held

    async def _as_recorded(self, asked: Sequence[str]) -> dict[str, Placed]:
        """These files without any that has changed since Sift recorded it, which stays."""
        page = {one: self.copies[one] for one in asked}
        if self.recorded:
            for one in await changed_since(page):
                self.changed[one] = len(page.pop(one))
                self.kept.pop(one, None)
        return page

    async def _off(self, page: Mapping[str, Placed], *, again: bool = False) -> list[str]:
        """The files of a page that went; what kept the rest is in `kept`."""
        if not page:
            return []
        with being_deleted(page):
            count, stayed = await self.take(page, again=again)
        silent = silent_among(stayed.values())
        if silent is not None and self.starting is not None:
            # A task waits for the drive, and its next run finds which of the page went.
            raise silent
        self.ended += count
        # The first refusal is the one whose holder was asked after.
        self.kept.update(
            {one: why for one, why in stayed.items() if not (again and held_open(why))}
        )
        gone = [one for one in page if one not in stayed]
        for one in gone:
            self.kept.pop(one, None)
        self.went.extend(gone)
        return gone
