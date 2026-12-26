# SPDX-License-Identifier: AGPL-3.0-or-later
"""The people and the Sites being deleted, finished by a task: one with too many files for its
press, and one a stop cut short.

The press has marked each, freed its name and recorded it (`deleting`); the task reads what is left
from the marks, never from its payload, and finishes each through the one delete. A delete cannot be
taken back, so a pause or a cancel does not stop it part way; Sift stopping hands it back.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import Final

from sift.kernel.access import Repository, merging
from sift.kernel.access.job_lines import MOST_KEPT, Kept, Run, kept, plain
from sift.kernel.db import Database
from sift.kernel.jobs import STOP_TO_HAND_BACK, JobContext, JobQueue, register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.log import get_logger
from sift.kernel.seams import ReindexSeam
from sift.slices.people import deleting
from sift.slices.people.merge_paged import PERSON, SITE

log = get_logger(__name__)

#: The two tasks, by the names the queue knows them by.
DELETE_PEOPLE: Final = "delete_people"
DELETE_SITES: Final = "delete_sites"
_TYPES: Final = {PERSON: DELETE_PEOPLE, SITE: DELETE_SITES}
_ONE_AND_MORE: Final = {PERSON: ("person", "people"), SITE: ("Site", "Sites")}


async def start(queue: JobQueue, kind: str, *, by: str | None) -> None:
    """Hand the deletes begun to their task; one waiting already takes them."""
    await queue.enqueue(_TYPES[kind], {}, requested_by=by, dedupe=True)


async def resume(queue: JobQueue, database: Database) -> int:
    """At start: hand each kind with a delete a stop left part way to its task; how many tasks.
    Writes nothing where none is."""
    started = 0
    for kind, job_type in _TYPES.items():
        if await merging.deleting(database, kind) and not await queue.is_live(job_type, {}):
            await start(queue, kind, by=None)
            started += 1
    if started:
        log.info("people.deletes_resumed", tasks=started)
    return started


def note_of(kind: str, finished: Sequence[str]) -> list[Run]:
    """What the task says it did: the one that went by its name, several counted."""
    if not finished:
        return ["This task is up to date."]
    single, many = _ONE_AND_MORE[kind]
    one = len(finished) == 1
    what: Run = Kept(kind, finished[0], f"1 {single}") if one else f"{len(finished):,} {many}"
    return ["Finished deleting ", what, "."]


async def carry_out(
    context: JobContext,
    kind: str,
    *,
    database: Database,
    access: Repository,
    reindexer: ReindexSeam,
    released: Callable[[], Awaitable[None]],
) -> None:
    """Finish every delete of this kind that is begun, one begun meanwhile too."""
    finished: list[str] = []
    total = done = 0

    async def moved(rows: int) -> None:
        nonlocal done
        done += rows
        # Short of the end until the last write has removed the last one going.
        await context.report_progress(min(0.99, done / max(total, 1)))
        if context.stopping() == STOP_TO_HAND_BACK:
            await context.carry_forward(context.payload)

    while going := await merging.deleting(database, kind):
        total += sum([await deleting.rows_of(database, kind, one.id) for one in going])
        for one in going:
            # Before the first file comes off: the words of each leave the name out already.
            files = await deleting.files_of(database, kind, one.id)
            await reindexer.queue_many(files)
            let_go = await deleting.carry_out(database, access, kind, one.id, moved=moved)
            # Filed since, by something that still had its id.
            await reindexer.queue_many(sorted(let_go.files.difference(files)))
            finished.append(one.id)
        if kind == PERSON:
            await released()
    note = note_of(kind, finished)
    which = (kind, finished[:MOST_KEPT] if len(finished) > 1 else ())
    await context.keep(kept(note=note, which=which, total=len(finished)))
    await context.set_note(plain(note))
    log.info("people.deletes_finished", kind=kind, things=len(finished))


def register(
    *,
    database: Database,
    access: Repository,
    reindexer: ReindexSeam,
    released: Callable[[], Awaitable[None]],
) -> None:
    """Claim the two tasks. Called once, at boot. `released` puts the faces that named somebody
    deleted back among those waiting for a name."""

    async def carry(context: JobContext, kind: str) -> None:
        await carry_out(
            context, kind, database=database, access=access, reindexer=reindexer, released=released
        )

    async def people(context: JobContext) -> None:
        await carry(context, PERSON)

    async def sites(context: JobContext) -> None:
        await carry(context, SITE)

    # One of each at a time: a second run has nothing the first would not take.
    register_handler(DELETE_PEOPLE, people, name="Deleting people", family=Family.OTHER, alone=True)
    register_handler(DELETE_SITES, sites, name="Deleting Sites", family=Family.OTHER, alone=True)
