# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from functools import partial
from pathlib import Path

from sift.kernel import lanes
from sift.kernel.storage_waits import or_undone


async def ask[T](folder: Path, question: Callable[[], T]) -> T:
    return await lanes.ask(folder / "any", question)


async def answered[T](folder: Path, start: Callable[[], Awaitable[T]]) -> T:
    return await lanes.answer(folder / "any", start)


Rename = Callable[[Path, Path], None]


async def rename(
    move: Rename, source: Path, destination: Path, *, undo: Callable[[], None] | None = None
) -> None:
    back = undo or partial(move, destination, source)
    await or_undone(destination, partial(move, source, destination), back)


async def clear(scratch: Path, remove: Callable[[Path], None]) -> None:
    removing = asyncio.ensure_future(asyncio.to_thread(remove, scratch))
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(asyncio.shield(removing), lanes.FIRST_ANSWER_SECONDS)
