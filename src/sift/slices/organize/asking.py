# SPDX-License-Identifier: AGPL-3.0-or-later
"""What organizing asks a library folder outside a copy, each question given up as a read is.

One given up raises `lanes.StoppedAnswering`: a task goes back in the line until the storage answers,
and a request is refused with `NOT_ANSWERING`."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from functools import partial
from pathlib import Path

from sift.kernel import lanes
from sift.kernel.log import get_logger
from sift.kernel.storage_waits import Waited, heard

log = get_logger(__name__)


async def ask[T](folder: Path, question: Callable[[], T]) -> T:
    """One blocking question of the storage holding `folder`, on a thread."""
    return await lanes.ask(folder / "any", question)


async def answered[T](folder: Path, start: Callable[[], Awaitable[T]]) -> T:
    """`ask`, for a question that is a coroutine with a thread of its own inside."""
    return await lanes.answer(folder / "any", start)


Rename = Callable[[Path, Path], None]


async def rename(
    move: Rename, source: Path, destination: Path, *, undo: Callable[[], None] | None = None
) -> None:
    """`move` within one disk. One that finishes after it was given up on is undone (moved back,
    or by `undo`), since whoever asked was told nothing changed."""
    back = undo or partial(move, destination, source)
    await heard(destination, partial(_moved_in_time, partial(move, source, destination), back))


def _moved_in_time(move: Callable[[], None], undo: Callable[[], None], waited: Waited) -> None:
    with waited:
        move()
    if waited.abandoned:
        undo()
        log.info("organize.late_rename_undone")


async def clear(scratch: Path, remove: Callable[[Path], None]) -> None:
    """Remove a scratch file, however late its storage answers: waited for as a question is, asked
    even of one that is stuck, and never a failure."""
    removing = asyncio.ensure_future(asyncio.to_thread(remove, scratch))
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(asyncio.shield(removing), lanes.FIRST_ANSWER_SECONDS)
