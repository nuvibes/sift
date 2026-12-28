# SPDX-License-Identifier: AGPL-3.0-or-later
"""Deleting a large folder from the disk, as a task: the press is answered once the folder is
checked, and its files go here, a page at a time, where the Task Queue shows it.

A stop needs no list of what was in hand: the folder delete counts a file that is not there as
gone, so the next stretch forgets what the last one had unlinked, and goes on with the rest.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from typing import Final

from sift.kernel.access import Repository, Viewer
from sift.kernel.access.job_lines import SAID, Counted, Kept, Run, kept, plain
from sift.kernel.jobs import (
    STOP_TO_HAND_BACK,
    JobContext,
    JobFailedPermanently,
    JobQueue,
    register_handler,
)
from sift.kernel.jobs.families import Family
from sift.kernel.log import get_logger
from sift.kernel.seams import ForgetGoneSeam
from sift.slices.delete.service import Deleter, DeleteRefused, NotFound

log = get_logger(__name__)

DELETE_FOLDER: Final = "delete_folder"

_NAME: Final = "Deleting a folder"


async def start(
    queue: JobQueue,
    folder_id: str,
    *,
    files: Sequence[str],
    inside: Sequence[str],
    deleter: Deleter,
    actor: Viewer,
) -> str:
    """Hand a checked folder to the task; the task's id, or that of one already waiting for this
    folder. `inside` are the folders under it, for the saved filters that name them."""
    title: list[Run] = [
        "Delete ",
        Kept("folder", folder_id, "a folder"),
        Counted(
            len(files),
            " and the {n} file in it",
            " and the {n} files in it",
            await deleter.held_among(files),
        ),
    ]
    return await queue.enqueue(
        DELETE_FOLDER,
        {
            "actor_id": actor.id,
            # Checked again as the task starts, with Hidden as it stood at the press.
            "show_hidden": actor.show_hidden,
            "folder_id": folder_id,
            "inside": list(inside),
            "total": len(files),
            "title": plain(title),
            **kept(title=title),
        },
        requested_by=actor.id,
        dedupe=True,
    )


async def delete_folder(
    context: JobContext,
    *,
    deleter: Deleter,
    access: Repository,
    forgets: Callable[[], ForgetGoneSeam],
) -> None:
    """Carry out a folder delete handed to a task. Stopped by a pause or a cancel, it keeps what it
    did and says so; Sift stopping hands it back to go on with the files not yet reached."""
    actor_id = context.require_str("actor_id", "This task needs to know who asked.")
    folder_id = context.require_str("folder_id", "This task needs a folder.")
    actor = await access.load_viewer(
        actor_id, show_hidden=context.payload.get("show_hidden") is True
    )
    if actor is None or not actor.is_admin:
        await context.set_note(
            "The person who asked for this delete is no longer an admin, so Sift stopped the delete."
        )
        return
    # What the stretches before this one deleted, and how many of it each person's Hidden held.
    before, held_before = context.payload.get("deleted"), context.payload.get("held")
    done = before if isinstance(before, int) else 0
    total = context.payload.get("total")
    most = max(total if isinstance(total, int) else 0, 1)
    await context.set_units(most)

    async def progress(reached: int) -> bool:
        await context.report_progress(min(1.0, (done + reached) / most))
        return context.stopping() is None

    try:
        cleared = await deleter.remove_folder(folder_id, actor=actor, progress=progress)
    except NotFound:
        # Deleted meanwhile, or by the stretch before a stop.
        await context.set_note("The folder is no longer in Sift.")
        return
    except DeleteRefused as refused:
        raise JobFailedPermanently(str(refused)) from refused
    went = done + len(cleared.went)
    held = Counter(held_before if isinstance(held_before, dict) else {})
    held.update(await deleter.held_among(cleared.went))
    if cleared.left and context.stopping() == STOP_TO_HAND_BACK:
        await context.carry_forward({**context.payload, "deleted": went, "held": dict(held)})
    note: list[Run] = [
        Counted(went, "Deleted {n} file from disk.", "Deleted {n} files from disk.", held)
        if went
        else "Nothing was deleted."
    ]
    if cleared.left:
        note.append(
            Counted(
                len(cleared.left),
                " Stopped with {n} file still to do.",
                " Stopped with {n} files still to do.",
                await deleter.held_among(cleared.left),
            )
        )
        await _say(context, note)
        return
    inside = context.payload.get("inside")
    also = [str(one) for one in inside] if isinstance(inside, list) else []
    await forgets().forget_gone("folder", folder_id, name=None, by=actor, also=also)
    if cleared.left_behind:
        note.append(
            " The folder is still on your disk because it holds something Sift doesn't index."
        )
    await _say(context, note)


async def _say(context: JobContext, note: Sequence[Run]) -> None:
    """Write the note under the row, beside the title it already keeps."""
    said = context.payload.get(SAID)
    lines = {**(said if isinstance(said, dict) else {}), **kept(note=note).get(SAID, {})}
    await context.keep({SAID: lines})
    await context.set_note(plain(note))


def register(
    *, deleter: Deleter, access: Repository, forgets: Callable[[], ForgetGoneSeam]
) -> None:
    """Claim the folder delete. Called once, at boot, by whoever built the deleter."""

    async def handle(context: JobContext) -> None:
        await delete_folder(context, deleter=deleter, access=access, forgets=forgets)

    # One at a time, as a delete of files is.
    register_handler(DELETE_FOLDER, handle, name=_NAME, family=Family.OTHER, alone=True)
