# SPDX-License-Identifier: AGPL-3.0-or-later
"""A delete of everything a wall matches: the same task as a large delete, handed the selection Sift
keeps in place of its files, which its payload is no place for."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from typing import Final

from sift.kernel.access import Viewer
from sift.kernel.access.constraints import FILES_LEAVING_TASK
from sift.kernel.jobs import JobQueue
from sift.kernel.selections import Kept, SelectionAsked, Selections, WithTask
from sift.slices.delete.service import Deleter, Mode
from sift.slices.delete.unwritable import Reach

#: What reads a kept selection for the task. Asked for as it runs: selections are built after it.
Whole = Callable[[], Selections]

#: The row's title until the task has read whose Hidden the files are in.
NAME: Final = "Deleting files"

#: The files one read asks whose Hidden they are in.
HELD_A_READ: Final = 5_000


async def start(
    queue: JobQueue,
    selections: Selections,
    selection: SelectionAsked,
    *,
    mode: Mode,
    actor: Viewer,
) -> str:
    """Hand a whole selection to the delete task; the id of the task."""

    async def queued(_kept: Kept, with_task: WithTask) -> str:
        return await queue.enqueue(
            FILES_LEAVING_TASK,
            {
                "actor_id": actor.id,
                "mode": mode,
                "selection": selection.model_dump(),
                "title": NAME,
            },
            requested_by=actor.id,
            with_row=with_task,
        )

    return await selections.hand_over(actor, selection, queued)


async def files_of(
    selections: Selections, selection: SelectionAsked, *, actor_id: str, job_id: str
) -> list[str]:
    """Every file the task is to delete, once the selection is this task's and listed."""
    kept = await selections.take_up(selection, user_id=actor_id, job_id=job_id)
    files: list[str] = []
    for page in range(kept.pages):
        files += await selections.ids_on(selection, page) or []
    return files


async def held_in(deleter: Deleter, files: Sequence[str]) -> dict[str, int]:
    """How many of these files each person's Hidden holds, a page a read."""
    held: Counter[str] = Counter()
    for at in range(0, len(files), HELD_A_READ):
        held.update(await deleter.held_among(files[at : at + HELD_A_READ]))
    return dict(held)


async def reach_of_all(
    deleter: Deleter, selections: Selections, selection: SelectionAsked, *, actor: Viewer
) -> Reach:
    """`Deleter.reach` over a whole selection, a page at a time."""
    await selections.of(actor, selection.id)
    kept = await selections.list_files(selection.id)
    found = Reach(0, 0, "", 0)
    for page in range(kept.pages):
        here = await deleter.reach(await selections.ids_on(selection, page) or [], actor=actor)
        found = Reach(
            found.inside_archives + here.inside_archives,
            found.unwritable + here.unwritable,
            found.refusal or here.refusal,
            found.extra_copies + here.extra_copies,
        )
    return found
