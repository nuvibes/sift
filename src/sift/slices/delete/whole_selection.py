# SPDX-License-Identifier: AGPL-3.0-or-later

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

Whole = Callable[[], Selections]

NAME: Final = "Deleting files"

HELD_A_READ: Final = 5_000


async def start(
    queue: JobQueue,
    selections: Selections,
    selection: SelectionAsked,
    *,
    mode: Mode,
    actor: Viewer,
) -> str:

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


async def held_in(deleter: Deleter, files: Sequence[str]) -> dict[str, int]:
    held: Counter[str] = Counter()
    for at in range(0, len(files), HELD_A_READ):
        held.update(await deleter.held_among(files[at : at + HELD_A_READ]))
    return dict(held)


async def reach_of_all(
    deleter: Deleter, selections: Selections, selection: SelectionAsked, *, actor: Viewer
) -> Reach:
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
