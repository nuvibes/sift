# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Final

from sift.kernel.access.job_lines import MOST_KEPT, Kept, Run, kept, plain
from sift.kernel.db import Connection, Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.jobs import STOP_TO_HAND_BACK, JobContext, JobQueue, register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.ledger import Actor
from sift.kernel.log import get_logger
from sift.kernel.wiring import Part
from sift.slices.photo_sets.service import ADD_FIRST_PAGE, ADD_MOST_PAGE, PhotoSetService

log = get_logger(__name__)

FILL: Final = "photo_sets_fill"

_RECORD = """
INSERT INTO photo_set_filling
       (photo_set_id, total, done, act_id, user_id, created_at, receipt_id)
VALUES (?, ?, ?, ?, ?, ?, ?)
"""
_RECORD_CHOSEN = "INSERT INTO photo_set_chosen (photo_set_id, asset_ids) VALUES (?, ?)"
_NEXT = (
    "SELECT f.photo_set_id AS photo_set_id, c.asset_ids AS asset_ids FROM photo_set_filling f"
    " JOIN photo_set_chosen c ON c.photo_set_id = f.photo_set_id WHERE f.done < f.total"
    " ORDER BY f.photo_set_id LIMIT 1"
)
_STATE = (
    "SELECT f.done AS done, f.total AS total, f.act_id AS act_id, f.user_id AS user_id,"
    " f.receipt_id AS receipt_id, ps.name AS name FROM photo_set_filling f JOIN photo_sets ps ON ps.id = f.photo_set_id"
    " WHERE f.photo_set_id = ? AND f.done < f.total"
)
_MOVED_ON = "UPDATE photo_set_filling SET done = ?, act_id = ? WHERE photo_set_id = ?"
_LET_GO = "DELETE FROM photo_set_chosen WHERE photo_set_id = ?"
_LEFT = (
    "SELECT COUNT(*) AS sets, COALESCE(SUM(total), 0) AS total, COALESCE(SUM(done), 0) AS done"
    " FROM photo_set_filling WHERE done < total"
)
_ASKED = "SELECT DISTINCT user_id FROM photo_set_filling WHERE done < total LIMIT 2"
_OF = (
    "SELECT photo_set_id, done, total FROM photo_set_filling WHERE done < total"
    " AND photo_set_id IN (SELECT value FROM json_each(?))"
)
_ACT_OF = "SELECT act_id FROM photo_set_filling WHERE photo_set_id = ?"


@dataclass(frozen=True, slots=True)
class Left:
    sets: int
    total: int
    done: int


OnPage = Callable[[int], Awaitable[None]]


class Filling:
    def __init__(self, *, database: Database, service: PhotoSetService) -> None:
        self._db = database
        self._service = service

    async def record(
        self,
        connection: Connection,
        photo_set_id: str,
        chosen: Sequence[str],
        *,
        done: int,
        act_id: str | None,
        user_id: str,
        receipt_id: str | None = None,
    ) -> None:
        await connection.execute(
            _RECORD,
            (photo_set_id, len(chosen), done, act_id, user_id, int(time.time()), receipt_id),
        )
        if done < len(chosen):
            await connection.execute(_RECORD_CHOSEN, (photo_set_id, json.dumps(list(chosen))))

    async def left(self) -> Left:
        (row,) = await self._db.fetch_all(_LEFT, ())
        return Left(int(row["sets"]), int(row["total"]), int(row["done"]))

    async def of(self, photo_set_ids: Sequence[str]) -> dict[str, tuple[int, int]]:
        if not photo_set_ids:
            return {}
        rows = await self._db.fetch_all(_OF, (json.dumps(list(photo_set_ids)),))
        return {str(row["photo_set_id"]): (int(row["done"]), int(row["total"])) for row in rows}

    async def act_of(self, photo_set_id: str) -> str | None:
        row = await self._db.fetch_one(_ACT_OF, (photo_set_id,))
        return None if row is None or row["act_id"] is None else str(row["act_id"])

    async def start(self, queue: JobQueue, *, by: str | None) -> None:
        await queue.enqueue(FILL, {}, requested_by=by, dedupe=True)

    async def resume(self, queue: JobQueue) -> bool:
        asked = await self._db.fetch_all(_ASKED, ())
        if not asked or await queue.is_live(FILL, {}):
            return False
        by = asked[0]["user_id"] if len(asked) == 1 else None
        await self.start(queue, by=None if by is None else str(by))
        log.info("photo_sets.filling_resumed")
        return True

    async def fill_all(self, on_page: OnPage) -> tuple[list[str], int]:
        sets: list[str] = []
        pictures = 0
        while True:
            row = await self._db.fetch_one(_NEXT, ())
            if row is None:
                return sets, pictures
            photo_set_id = str(row["photo_set_id"])
            pictures += await self._fill_one(photo_set_id, json.loads(row["asset_ids"]), on_page)
            sets.append(photo_set_id)

    async def _fill_one(self, photo_set_id: str, chosen: list[str], on_page: OnPage) -> int:
        pacer = PagePacer(ADD_FIRST_PAGE, most=ADD_MOST_PAGE)
        took = 0
        while True:
            page, held_ms, finished = await self._page(photo_set_id, chosen, pacer.size)
            took += page
            if page:
                await on_page(page)
            if finished:
                return took
            pacer.held(held_ms)
            await asyncio.sleep(pacer.pause)

    async def _page(
        self, photo_set_id: str, chosen: list[str], size: int
    ) -> tuple[int, float, bool]:
        async with self._db.write() as connection:
            began = time.monotonic()
            found = list(await connection.execute_fetchall(_STATE, (photo_set_id,)))
            if not found:
                return 0, 0.0, True
            state = found[0]
            done = int(state["done"])
            page = chosen[done : done + size]
            acts = {} if state["act_id"] is None else {photo_set_id: str(state["act_id"])}
            await self._service.add_on(
                connection,
                photo_set_id,
                page,
                now=int(time.time()),
                actor=Actor.user(str(state["user_id"])),
                named=str(state["name"]),
                acts=acts,
                under=None if state["receipt_id"] is None else str(state["receipt_id"]),
            )
            moved = done + len(page)
            finished = moved >= int(state["total"])
            await connection.execute(_MOVED_ON, (moved, acts.get(photo_set_id), photo_set_id))
            if finished:
                await connection.execute(_LET_GO, (photo_set_id,))
        return len(page), (time.monotonic() - began) * 1000, finished


def note_of(sets: Sequence[str], pictures: int) -> list[Run]:
    if not sets:
        return ["This task is up to date."]
    said = "1 picture" if pictures == 1 else f"{pictures:,} pictures"
    one = len(sets) == 1
    into: Run = Kept("photo_set", sets[0], "1 Photo Set") if one else f"{len(sets):,} Photo Sets"
    return [f"Added {said} to ", into, "."]


async def fill(context: JobContext, filling: Filling) -> None:
    left = await filling.left()
    total, done = left.total, left.done
    await context.set_units(total)

    async def on_page(pictures: int) -> None:
        nonlocal done
        done += pictures
        await context.report_progress(min(0.99, done / max(total, 1)))
        if context.stopping() == STOP_TO_HAND_BACK:
            await context.carry_forward(context.payload)

    sets, pictures = await filling.fill_all(on_page)
    note = note_of(sets, pictures)
    which = ("photo_set", sets[:MOST_KEPT] if len(sets) > 1 else ())
    await context.keep(kept(note=note, which=which, total=len(sets)))
    await context.set_note(plain(note))
    log.info("photo_sets.filled", sets=len(sets), pictures=pictures)


def register(filling: Filling) -> None:

    async def handle(context: JobContext) -> None:
        await fill(context, filling)

    register_handler(FILL, handle, name="Creating Photo Sets", family=Family.OTHER, alone=True)


FILLING: Part[Filling] = Part("photo_sets_filling")
