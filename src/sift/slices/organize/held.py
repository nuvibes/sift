# SPDX-License-Identifier: AGPL-3.0-or-later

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

TASK_WAIT_SECONDS: Final = 30.0

MOST_ASKED: Final = 4

OPEN_IN_SIFT: Final = (
    "Sift is using the file for a task or a player. Try again in a moment.",
    "Sift is using the files for a task or a player. Try again in a moment.",
)
OPEN_ELSEWHERE: Final = (
    "Another app is using the file. Close it in that app, then try again.",
    "Another app is using the files. Close them in that app, then try again.",
)
OPEN: Final = (
    "An app is using the file. Close it if you have it open, then try again in a moment.",
    "An app is using the files. Close the files if you have them open, then try again in a moment.",
)


class _Patience:
    def __init__(self, seconds: float) -> None:
        self.left = seconds
        self.asks = MOST_ASKED


_PATIENCE: ContextVar[_Patience | None] = ContextVar("held_patience", default=None)


@contextlib.contextmanager
def waiting_for_held(seconds: float = HELD_WAIT_SECONDS) -> Iterator[None]:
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
    from sift.kernel import file_holders

    found = await file_holders.who_holds(source)
    log.info("organize.held_open", holders=file_holders.described(found))
    if not found:
        return OPEN
    return OPEN_IN_SIFT if all(one.ours for one in found) else OPEN_ELSEWHERE
