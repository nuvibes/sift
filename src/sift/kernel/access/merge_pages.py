# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce_taken, telling
from sift.kernel.db import Database, in_clause
from sift.kernel.db_writer import PagePacer, timed_writes

Moved = Callable[[int], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class Paged:
    count: str
    page: str
    move: str
    sweep: str | None = None
    takes: bool = False
    before: str | None = None


async def page_of(database: Database, paged: Paged, *, losing: str, keeping: str, size: int) -> int:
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
    while True:
        with timed_writes() as held:
            took = await page(pacer.size)
        if not took:
            return
        pacer.held(held.ms)
        await moved(took)
        if pacer.pause > 0:
            await asyncio.sleep(pacer.pause)
