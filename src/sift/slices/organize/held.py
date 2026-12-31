# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file a program has open, on its way to another folder: waited for a moment, then said as what
it is. Sift's own tasks open every file they read, so a file just imported is held now and then."""

from __future__ import annotations

import contextlib
import time
from collections.abc import Callable, Iterator
from contextvars import ContextVar
from pathlib import Path
from typing import Final

from sift.kernel.library_write import HELD_WAIT_SECONDS, LibraryWriteRefused, until_free
from sift.kernel.log import get_logger
from sift.slices.organize.asking import Rename, rename

log = get_logger(__name__)

#: How long a task waits, over all of its files; one of them has `HELD_WAIT_SECONDS` of it at most.
TASK_WAIT_SECONDS: Final = 30.0

#: How many files of one act are asked after: each question costs a fifth of a second.
MOST_ASKED: Final = 4

#: Why a file stayed, for one and for several, by who has it open.
OPEN_IN_SIFT: Final = (
    "Sift has the file open, for a task or a player. Try again in a moment.",
    "Sift has the files open, for a task or a player. Try again in a moment.",
)
OPEN_ELSEWHERE: Final = (
    "Another program has the file open. Close the file in that program, then try again.",
    "Another program has the files open. Close the files in that program, then try again.",
)
#: Where nobody can say which program it is.
OPEN: Final = (
    "A program has the file open. Close the file if you have it open, then try again in a moment.",
    "A program has the files open. Close the files if you have them open, then try again in a "
    "moment.",
)


class _Patience:
    """What is left of one act's wait, over all of its files, and of its questions."""

    def __init__(self, seconds: float) -> None:
        self.left = seconds
        self.asks = MOST_ASKED


_PATIENCE: ContextVar[_Patience | None] = ContextVar("held_patience", default=None)


@contextlib.contextmanager
def waiting_for_held(seconds: float = HELD_WAIT_SECONDS) -> Iterator[None]:
    """The moves and renames made inside wait for files a program has open, `seconds` in all."""
    token = _PATIENCE.set(_Patience(seconds))
    try:
        yield
    finally:
        _PATIENCE.reset(token)


async def once_free[Refused: LibraryWriteRefused](
    move: Rename,
    source: Path,
    destination: Path,
    refused: type[Refused],
    let_go: Callable[[], None],
) -> None:
    """Move a file within its disk, trying again while it is held and the act has patience left.
    `move` raises `refused` where a program has the file open, whereupon `let_go` stops Sift's own
    tasks on it (`being_moved`); it is raised again saying whose."""
    patience = _PATIENCE.get()
    kept: list[Refused] = []

    async def moved() -> bool:
        try:
            await rename(move, source, destination)
        except refused as held:
            kept.append(held)
            let_go()
            return False
        return True

    began = time.monotonic()
    wait = 0.0 if patience is None else min(HELD_WAIT_SECONDS, patience.left)
    done = await until_free(moved, seconds=wait)
    if kept and patience is not None:
        patience.left = max(0.0, patience.left - (time.monotonic() - began))
    if not done:
        said, counted = OPEN if patience is None else await _whose(source, patience)
        raise refused(said, counted=counted) from kept[-1]


async def _whose(source: Path, patience: _Patience) -> tuple[str, str]:
    if patience.asks <= 0:
        return OPEN
    patience.asks -= 1
    # Loaded here: only a file that stayed pays for it.
    from sift.kernel import file_holders

    found = await file_holders.who_holds(source)
    log.info("organize.held_open", holders=file_holders.described(found))
    if not found:
        return OPEN
    return OPEN_IN_SIFT if all(one.ours for one in found) else OPEN_ELSEWHERE
