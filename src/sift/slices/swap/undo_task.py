# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable
from typing import Final

from sift.kernel.access import Repository, Viewer
from sift.kernel.content import LibraryStore
from sift.kernel.jobs import STOP_TO_HAND_BACK, JobContext, JobQueue, register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.log import get_logger
from sift.slices.swap import receipt, undo_plan
from sift.slices.swap.session import SwapSessions

log = get_logger(__name__)

UNDO_SWAP: Final = "undo_swap"

Parts = Callable[[], tuple[LibraryStore, Repository, receipt.Remover]]


async def start(queue: JobQueue, session_id: str, *, actor_id: str | None) -> str:
    return await queue.enqueue(
        UNDO_SWAP, {"session": session_id}, requested_by=actor_id, dedupe=True
    )


async def resume(queue: JobQueue, sessions: SwapSessions) -> int:
    started = 0
    for session_id in await undo_plan.under_way(sessions.store.database):
        if not await queue.is_live(UNDO_SWAP, {"session": session_id}):
            await start(queue, session_id, actor_id=None)
            started += 1
    if started:
        log.info("swap.undos_resumed", undos=started)
    return started


def note_of(files: int) -> str:
    return f"Undone: {files:,} {'file' if files == 1 else 'files'} removed from the library."


async def acting_admin(access: Repository, asked_by: str) -> Viewer | None:
    actor = await access.load_viewer(asked_by, show_hidden=True)
    if actor is not None and actor.is_admin:
        return actor
    another = await access.an_admin()
    return None if another is None else await access.load_viewer(another, show_hidden=True)


async def run(context: JobContext, *, sessions: SwapSessions, parts: Parts) -> None:
    session_id = context.require_str("session", "This task needs the Swap it undoes.")
    database = sessions.store.database
    mark = await undo_plan.mark_of(database, session_id)
    row = await sessions.row(session_id)
    if mark is None or row is None:
        await context.set_note("Nothing to undo.")
        return
    library, access, remover = parts()
    actor = await acting_admin(access, mark.actor_id)
    if actor is None:
        await context.set_note("Waiting for an admin.")
        return

    async def between() -> None:
        if context.stopping() == STOP_TO_HAND_BACK:
            await context.carry_forward(context.payload)

    undone = await receipt.undo(
        row,
        database=database,
        library=library,
        access=access,
        remover=remover,
        actor=actor,
        release=sessions.release_files,
        restore=sessions.restore_files,
        between=between,
    )
    await sessions.clear_staged(session_id)
    went = await undo_plan.mark_of(database, session_id) or mark
    kept = await receipt.read(database, session_id)
    whole = receipt.Undone(
        files=went.files,
        people=went.people,
        sites=went.sites,
        left=undone.left,
        in_use=went.in_use,
        changed=went.changed,
    )
    said = receipt.undone_of(row, None if kept is None else kept.undo, whole, sessions.now())
    await receipt.finish(database, session_id, said)
    await context.set_note(note_of(said.files))


def register(*, sessions: SwapSessions, parts: Parts) -> None:

    async def handle(context: JobContext) -> None:
        await run(context, sessions=sessions, parts=parts)

    register_handler(UNDO_SWAP, handle, name="Undoing a Swap", family=Family.OTHER)
