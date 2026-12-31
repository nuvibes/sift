# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Photo Sets being deleted, finished by a task: an Undo's too many for its press, and a delete
a stop cut short.

A delete lets the set's pictures go a page per write before the set itself goes; its first write
keeps who asked (`kernel/access/photo_sets_deleting`), and the set's last write drops that row with
it. The task reads what is left from those rows, never from its payload, and finishes each through
the one delete, so a set deleted writes the line it owed, once."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import Final

from sift.kernel.access.job_lines import MOST_KEPT, Kept, Run, kept, plain
from sift.kernel.jobs import STOP_TO_HAND_BACK, JobContext, JobQueue, register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.ledger import Actor
from sift.kernel.log import get_logger
from sift.slices.photo_sets.service import PhotoSetService
from sift.slices.photo_sets.service_deleting import delete_pacer

log = get_logger(__name__)

#: The task, by the name the queue knows it by.
FINISH_DELETING: Final = "photo_sets_finish_deleting"


async def finish_deleting(
    service: PhotoSetService, after_each: Callable[[], Awaitable[None]]
) -> list[str]:
    """Finish every delete begun, as first asked, one begun meanwhile too; the sets that went."""
    finished: list[str] = []
    pacer = delete_pacer()
    while left := await service.deleting_left():
        for row in left:
            under_floor = row["under_floor"]
            photo_set_id = str(row["photo_set_id"])
            await service.delete(
                photo_set_id,
                actor=Actor(str(row["actor_kind"]), row["actor_id"]),
                under_floor=None if under_floor is None else int(under_floor),
                recorded=bool(row["recorded"]),
                pacer=pacer,
            )
            finished.append(photo_set_id)
            await after_each()
    return finished


def note_of(finished: Sequence[str]) -> list[Run]:
    """What the task says it did: the one set by name, several counted."""
    if not finished:
        return ["This task is up to date."]
    one = len(finished) == 1
    sets: Run = (
        Kept("photo_set", finished[0], "1 Photo Set") if one else f"{len(finished):,} Photo Sets"
    )
    return ["Finished deleting ", sets, "."]


async def start(queue: JobQueue, *, by: str | None) -> None:
    """Hand the deletes begun to the task; one waiting already takes them."""
    await queue.enqueue(FINISH_DELETING, {}, requested_by=by, dedupe=True)


async def resume(service: PhotoSetService, queue: JobQueue) -> bool:
    """At start: hand a delete a stop left part way to the task, as the one user's who asked for
    all that is left. Writes nothing where none is."""
    left = await service.deleting_left()
    if not left or await queue.is_live(FINISH_DELETING, {}):
        return False
    asked = {None if row["actor_id"] is None else str(row["actor_id"]) for row in left}
    await start(queue, by=asked.pop() if len(asked) == 1 else None)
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
    note = note_of(finished)
    # Gone from the library, each goes by the name its History line kept.
    which = ("photo_set", finished[:MOST_KEPT] if len(finished) > 1 else ())
    await context.keep(kept(note=note, which=which, total=len(finished)))
    await context.set_note(plain(note))
    log.info("photo_sets.deleting_finished", sets=len(finished))


def register(service: PhotoSetService) -> None:
    """Claim the task. Called once, at boot, with the slice's other tasks."""

    async def handle(context: JobContext) -> None:
        await run(context, service)

    # One at a time: a second run has nothing the first would not take.
    register_handler(
        FINISH_DELETING, handle, name="Deleting Photo Sets", family=Family.OTHER, alone=True
    )
