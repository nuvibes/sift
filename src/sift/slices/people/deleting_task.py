# SPDX-License-Identifier: AGPL-3.0-or-later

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

DELETE_PEOPLE: Final = "delete_people"
DELETE_SITES: Final = "delete_sites"
_TYPES: Final = {PERSON: DELETE_PEOPLE, SITE: DELETE_SITES}
_ONE_AND_MORE: Final = {PERSON: ("Person", "People"), SITE: ("Site", "Sites")}


async def start(queue: JobQueue, kind: str, *, by: str | None) -> None:
    await queue.enqueue(_TYPES[kind], {}, requested_by=by, dedupe=True)


async def resume(queue: JobQueue, database: Database) -> int:
    started = 0
    for kind, job_type in _TYPES.items():
        if await merging.deleting(database, kind) and not await queue.is_live(job_type, {}):
            await start(queue, kind, by=None)
            started += 1
    if started:
        log.info("people.deletes_resumed", tasks=started)
    return started


def note_of(kind: str, finished: Sequence[str]) -> list[Run]:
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
    finished: list[str] = []
    total = done = 0

    async def moved(rows: int) -> None:
        nonlocal done
        done += rows
        await context.report_progress(min(0.99, done / max(total, 1)))
        if context.stopping() == STOP_TO_HAND_BACK:
            await context.carry_forward(context.payload)

    while going := await merging.deleting(database, kind):
        total += sum([await deleting.rows_of(database, kind, one.id) for one in going])
        for one in going:
            files = await deleting.files_of(database, kind, one.id)
            await reindexer.queue_many(files)
            let_go = await deleting.carry_out(database, access, kind, one.id, moved=moved)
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

    async def carry(context: JobContext, kind: str) -> None:
        await carry_out(
            context, kind, database=database, access=access, reindexer=reindexer, released=released
        )

    async def people(context: JobContext) -> None:
        await carry(context, PERSON)

    async def sites(context: JobContext) -> None:
        await carry(context, SITE)

    register_handler(DELETE_PEOPLE, people, name="Deleting People", family=Family.OTHER, alone=True)
    register_handler(DELETE_SITES, sites, name="Deleting Sites", family=Family.OTHER, alone=True)
