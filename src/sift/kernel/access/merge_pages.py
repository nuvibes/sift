# SPDX-License-Identifier: AGPL-3.0-or-later
"""The rows of something being merged away, moved to the survivor a paced page per write.

What a merge moves differs by kind; how it moves them does not. Each page is one write that moves
only rows still there, so a stop between two pages loses nothing and a later run takes up the rest.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce_taken, telling
from sift.kernel.db import Database, in_clause
from sift.kernel.db_writer import PagePacer

#: Told how many rows a page moved; raises to stop between two pages.
Moved = Callable[[int], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class Paged:
    """One table moved a page of rows at a time. `page` selects the next keys of the one going
    (bound to it and a size); the other statements are bound to the keys as `page_of` binds them."""

    count: str
    page: str
    move: str
    sweep: str | None = None
    #: Whether its rows are what a share is read through: whoever loses files by them is told.
    takes: bool = False
    #: What the survivor's rows take from the page's, run before it moves.
    before: str | None = None


async def page_of(database: Database, paged: Paged, *, losing: str, keeping: str, size: int) -> int:
    """Move the next rows of one table in one write; how many it took."""
    async with telling(database, EVERY_ADMIN, About.LIBRARY) as connection:
        rows = await connection.execute_fetchall(paged.page, (losing, size))
        keys = [row[0] for row in rows]
        if not keys:
            return 0
        if paged.before is not None:
            sql, values = in_clause(paged.before, keys)
            await connection.execute(sql, [keeping, losing, *values])
        sql, values = in_clause(paged.move, keys)
        await connection.execute(sql, [keeping, losing, *values])
        if paged.sweep is not None:
            sql, values = in_clause(paged.sweep, keys)
            await connection.execute(sql, [losing, *values])
        if paged.takes:
            announce_taken(EVERY_ADMIN)
    return len(keys)


async def paced(pacer: PagePacer, page: Callable[[int], Awaitable[int]], moved: Moved) -> None:
    """Run `page` until it moves nothing, each call one write sized by what the last one held the
    writer for, with the writer free between them."""
    while True:
        began = time.monotonic()
        took = await page(pacer.size)
        if not took:
            return
        pacer.held((time.monotonic() - began) * 1000)
        await moved(took)
        if pacer.pause > 0:
            await asyncio.sleep(pacer.pause)
