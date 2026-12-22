# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Photo Sets being deleted, finished by a task: an Undo's too many for its press, and a delete
a stop cut short.

A delete lets the set's pictures go a page per write before the set itself goes; its first write
keeps who asked (`schema._CREATE_DELETING`), and the set's last write drops that row with it. The
task reads what is left from those rows, never from its payload, and finishes each through the one
delete, so a set deleted writes the line it owed, once."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Final

from sift.kernel.jobs import STOP_TO_HAND_BACK, JobContext, JobQueue, register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.ledger import Actor
from sift.kernel.log import get_logger
from sift.slices.photo_sets.service import PhotoSetService

log = get_logger(__name__)

#: The task, by the name the queue knows it by.
FINISH_DELETING: Final = "photo_sets_finish_deleting"


async def finish_deleting(
    service: PhotoSetService, after_each: Callable[[], Awaitable[None]]
) -> int:
    """Finish every delete begun, as first asked, one begun meanwhile too; how many sets went."""
    finished = 0
    while left := await service.deleting_left():
        for row in left:
            under_floor = row["under_floor"]
            await service.delete(
                str(row["photo_set_id"]),
                actor=Actor(str(row["actor_kind"]), row["actor_id"]),
                under_floor=None if under_floor is None else int(under_floor),
                recorded=bool(row["recorded"]),
            )
            finished += 1
            await after_each()
    return finished


async def start(queue: JobQueue, *, by: str | None) -> None:
    """Hand the deletes begun to the task; one waiting already takes them."""
    await queue.enqueue(FINISH_DELETING, {}, requested_by=by, dedupe=True)


async def resume(service: PhotoSetService, queue: JobQueue) -> bool:
    """At start: hand a delete a stop left part way to the task. Writes nothing where none is."""
    if not await service.deleting_left() or await queue.is_live(FINISH_DELETING, {}):
        return False
    await start(queue, by=None)
    log.info("photo_sets.deleting_resumed")
    return True


async def run(context: JobContext, service: PhotoSetService) -> None:
    """Finish every delete begun. A stop hands the rest back; a cancel or pause does not stop it
    part way, as those sets are off the walls already."""
    total = await service.pictures_left_to_let_go()
    await context.set_units(total)

    async def after_each() -> None:
        left = await service.pictures_left_to_let_go()
        await context.report_progress(min(0.99, max(0.0, 1 - left / max(total, 1))))
        if context.stopping() == STOP_TO_HAND_BACK:
            await context.carry_forward(context.payload)

    finished = await finish_deleting(service, after_each)
    sets = "1 Photo Set" if finished == 1 else f"{finished:,} Photo Sets"
    await context.set_note(
        "This task is up to date." if finished == 0 else f"Finished deleting {sets}."
    )
    log.info("photo_sets.deleting_finished", sets=finished)


def register(service: PhotoSetService) -> None:
    """Claim the task. Called once, at boot, with the slice's other tasks."""

    async def handle(context: JobContext) -> None:
        await run(context, service)

    # One at a time: a second run has nothing the first would not take.
    register_handler(
        FINISH_DELETING, handle, name="Deleting Photo Sets", family=Family.OTHER, alone=True
    )
