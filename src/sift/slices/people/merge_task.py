# SPDX-License-Identifier: AGPL-3.0-or-later
"""A large merge of people or of Sites, carried out as a task.

The press has marked the ones going and recorded the merge (`merge_paged`); the task moves their
rows a paced page at a time and removes them. It reads what is left from the marks, never from its
payload, so a run after a stop, a restart or a cancel takes up where the last one ended. A merge
cannot be taken back, so it is not stopped part way by a pause; Sift stopping hands it back.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Final

from sift.kernel.access import Repository, merging
from sift.kernel.db import Database
from sift.kernel.jobs import STOP_TO_HAND_BACK, JobContext, JobQueue, register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.log import get_logger
from sift.kernel.seams import ReindexSeam
from sift.slices.people import merge_paged
from sift.slices.people.merge_paged import PERSON, SITE
from sift.slices.people.service import PeopleService

log = get_logger(__name__)

#: The two tasks, by the names the queue knows them by.
MERGE_PEOPLE: Final = "merge_people"
MERGE_SITES: Final = "merge_sites"
_TYPES: Final = {PERSON: MERGE_PEOPLE, SITE: MERGE_SITES}

_NAME: Final = {
    PERSON: "SELECT name FROM people WHERE id = ?",
    SITE: "SELECT name FROM sites WHERE id = ?",
}


async def start(queue: JobQueue, kind: str, keeping: str, *, actor_id: str | None) -> str:
    """Hand the merges into `keeping` to their task; the id of the task."""
    return await queue.enqueue(
        _TYPES[kind], {"keeping": keeping}, requested_by=actor_id, dedupe=True
    )


async def resume(queue: JobQueue, database: Database) -> int:
    """Hand every merge under way that no task holds to one: at start, and when a press finds
    one. Writes nothing where none is under way. Returns how many it started."""
    started = 0
    for kind, job_type in _TYPES.items():
        for keeping in await merging.survivors(database, kind):
            if not await queue.is_live(job_type, {"keeping": keeping}):
                await start(queue, kind, keeping, actor_id=None)
                started += 1
    if started:
        log.info("people.merges_resumed", merges=started)
    return started


def note_of(kind: str, merged: int, into: str | None) -> str:
    """What a merge did, in a sentence."""
    if merged == 0 or into is None:
        return "Nothing to merge."
    if kind == PERSON:
        what = "person" if merged == 1 else "people"
    else:
        what = "Site" if merged == 1 else "Sites"
    return f"Merged {merged:,} {what} into {into}."


async def carry_out(
    context: JobContext,
    kind: str,
    *,
    database: Database,
    access: Repository,
    service: PeopleService,
    reindexer: ReindexSeam,
    recognized: Callable[[str], Awaitable[None]],
) -> None:
    """Carry out every merge into the task's survivor that is under way."""
    keeping = context.require_str("keeping", "This task needs the person or Site that's kept.")
    going = await merging.into(database, kind, keeping)
    left = sum([await merge_paged.bar_of(database, kind, one.id) for one in going])
    # More can be left than was marked: files filed since, or a mark that counted fewer kinds.
    total = max(left, sum(one.rows for one in going))
    done = max(0, total - left)

    async def moved(rows: int) -> None:
        nonlocal done
        done += rows
        # Short of the end until the last write has removed the ones going.
        await context.report_progress(min(0.99, done / max(total, 1)))
        if context.stopping() == STOP_TO_HAND_BACK:
            await context.carry_forward(context.payload)

    merged = await merge_paged.carry_out(database, access, kind, keeping, moved=moved)
    row = await database.fetch_one(_NAME[kind], (keeping,))
    if merged and row is not None:
        # The survivor's files are exactly the files whose indexed names changed.
        files = (
            await service.assets_of_person(keeping)
            if kind == PERSON
            else await service.assets_of_site(keeping)
        )
        await reindexer.queue_many(files)
        if kind == PERSON:
            await recognized(keeping)
    await context.set_note(note_of(kind, merged, None if row is None else str(row["name"])))


def register(
    *,
    database: Database,
    access: Repository,
    service: PeopleService,
    reindexer: ReindexSeam,
    recognized: Callable[[str], Awaitable[None]],
) -> None:
    """Claim the two merge tasks. Called once, at boot. `recognized` is told who people were merged
    into, once they have been."""

    async def carry(context: JobContext, kind: str) -> None:
        await carry_out(
            context,
            kind,
            database=database,
            access=access,
            service=service,
            reindexer=reindexer,
            recognized=recognized,
        )

    async def people(context: JobContext) -> None:
        await carry(context, PERSON)

    async def sites(context: JobContext) -> None:
        await carry(context, SITE)

    register_handler(MERGE_PEOPLE, people, name="Merging people", family=Family.OTHER)
    register_handler(MERGE_SITES, sites, name="Merging Sites", family=Family.OTHER)
