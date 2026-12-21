# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Photo Set whose delete a stop cut short, finished at the next start.

A delete lets the set's pictures go a page per write before the set itself goes; its first write
keeps who asked (`schema._CREATE_DELETING`), and the set's last write drops that row with it. A row
still there at a start is a delete left part way: the task finishes it through the one delete, so it
writes the line it owed, once."""

from __future__ import annotations

from typing import Final

from sift.kernel.jobs import JobContext, JobQueue, register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.ledger import Actor
from sift.kernel.log import get_logger
from sift.slices.photo_sets.service import PhotoSetService

log = get_logger(__name__)

#: The task, by the name the queue knows it by.
FINISH_DELETING: Final = "photo_sets_finish_deleting"


async def finish_deleting(service: PhotoSetService) -> int:
    """Finish every delete a stop left part way, as first asked; how many sets went."""
    finished = 0
    for row in await service.deleting_left():
        under_floor = row["under_floor"]
        await service.delete(
            str(row["photo_set_id"]),
            actor=Actor(str(row["actor_kind"]), row["actor_id"]),
            under_floor=None if under_floor is None else int(under_floor),
            recorded=bool(row["recorded"]),
        )
        finished += 1
    return finished


async def resume(service: PhotoSetService, queue: JobQueue) -> bool:
    """At start: hand a delete a stop left part way to the task. Writes nothing where none is."""
    if not await service.deleting_left() or await queue.is_live(FINISH_DELETING, {}):
        return False
    await queue.enqueue(FINISH_DELETING, {}, requested_by=None, dedupe=True)
    log.info("photo_sets.deleting_resumed")
    return True


def register(service: PhotoSetService) -> None:
    """Claim the task. Called once, at boot, with the slice's other tasks."""

    async def handle(context: JobContext) -> None:
        finished = await finish_deleting(service)
        sets = "1 Photo Set" if finished == 1 else f"{finished:,} Photo Sets"
        await context.set_note(
            "This task is up to date." if finished == 0 else f"Finished deleting {sets}."
        )
        log.info("photo_sets.deleting_finished", sets=finished)

    # One at a time: a second delete of the same set is a fault, not a no-op.
    register_handler(
        FINISH_DELETING, handle, name="Deleting Photo Sets", family=Family.OTHER, alone=True
    )
