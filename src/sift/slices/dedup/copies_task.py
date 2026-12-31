# SPDX-License-Identifier: AGPL-3.0-or-later
"""Removing extra copies, as a task: the pass a person starts by turning it on, and the run asked
for once a scan or an import has settled, which judges only the copies first seen since."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Final, Protocol

from sift.kernel.access import Viewer
from sift.kernel.jobs import (
    BACKGROUND_PRIORITY,
    STOP_TO_CANCEL,
    JobContext,
    JobQueue,
    register_handler,
)
from sift.kernel.jobs.families import Family
from sift.kernel.log import get_logger
from sift.kernel.seams import SettingsSeam
from sift.kernel.whole_file import write_json_whole
from sift.slices.dedup.copies_pass import ExtraCopies, Mode, Tally

log = get_logger(__name__)

#: The task, by the name the queue knows it by.
EXTRA_COPIES: Final = "extra_copies"

#: The setting, and its three values; anything else reads as off.
KEY: Final = "dedup.extra_copies"
OFF: Final = "off"
MODES: Final = (OFF, "sift", "disk")
MODE_LABELS: Final = ("Off", "Remove from Sift", "Delete from disk")

#: What a pass stopped partway has done, in the task's own folder: it names where copies were, and a
#: job's payload never holds a path.
_TALLY: Final = "tally.json"


class Viewers(Protocol):
    async def load_viewer(self, user_id: str, *, show_hidden: bool = False) -> Viewer | None: ...


def title_of(mode: Mode) -> str:
    """A pass's row, in the words of the mode it was turned on in."""
    return "Remove extra copies from Sift" if mode == "sift" else "Delete extra copies from disk"


async def start(queue: JobQueue, mode: Mode, *, actor: Viewer) -> str:
    """The pass over every file stored twice, as the press that turned it on asked for it."""
    return await queue.enqueue(
        EXTRA_COPIES,
        {"mode": mode, "title": title_of(mode)},
        requested_by=actor.id,
    )


def note_of(tally: Tally, mode: Mode, *, finished: bool) -> str:
    """What a run did, in a sentence or two."""
    copies = f"{tally.removed:,} extra {'copy' if tally.removed == 1 else 'copies'}"
    if tally.removed == 0:
        said = "Sift didn't find any extra copies to remove."
    elif mode == "sift":
        said = f"Removed {copies} from Sift."
    else:
        said = f"Deleted {copies} from disk."
    if tally.left:
        stayed = "copy" if len(tally.left) == 1 else "copies"
        said += f" {len(tally.left):,} {stayed} stayed."
    if not finished:
        said += " Stopped before Sift checked every file."
    return said


def _read_tally(path: Path) -> Tally:
    """What an earlier stretch of this pass did, or a fresh tally where none was kept."""
    try:
        return Tally.from_carried(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return Tally()


async def extra_copies(
    context: JobContext, *, copies: ExtraCopies, viewers: Viewers, settings: SettingsSeam
) -> None:
    """One run. Nothing is removed unless the mode turned on from the panel is still the setting,
    and the person who turned it on is still an admin."""
    pressed = context.job.requested_by is not None
    armed = await copies.armed()
    if armed is None or await settings.get_app(KEY) != armed.mode:
        await context.set_note(
            "Remove extra copies automatically is off, so Sift didn't remove anything."
        )
        return
    actor = await viewers.load_viewer(armed.by_user, show_hidden=True)
    if actor is None or not actor.is_admin:
        await context.set_note(
            "The person who turned on Remove extra copies automatically isn't an admin anymore,"
            " so Sift didn't remove anything."
        )
        return
    started = copies.now()
    kept_at = context.workspace / _TALLY
    tally = await asyncio.to_thread(_read_tally, kept_at)
    total = await copies.files_stored_twice() if pressed else 0
    if pressed:
        await context.set_units(total)

    async def progress(judged: int) -> bool:
        if pressed:
            await context.report_progress(min(1.0, judged / max(1, total)))
        return context.stopping() is None

    finished = await copies.run(
        mode=armed.mode,
        actor=actor,
        since=None if pressed else armed.since,
        tally=tally,
        progress=progress,
    )
    if not finished and context.stopping() != STOP_TO_CANCEL:
        await asyncio.to_thread(write_json_whole, kept_at, tally.carried())
        await context.carry_forward(context.payload, note_of(tally, armed.mode, finished=False))
    await copies.finish(tally, mode=armed.mode, actor=actor, pressed=pressed)
    if finished and not pressed:
        await copies.move_since(started)
    await context.set_note(note_of(tally, armed.mode, finished=finished))
    log.info("dedup.extra_copies_ended", pressed=pressed, removed=tally.removed, finished=finished)


def register(*, copies: ExtraCopies, viewers: Viewers, settings: SettingsSeam) -> None:
    """Claim the task. Called once, at boot."""

    async def handle(context: JobContext) -> None:
        await extra_copies(context, copies=copies, viewers=viewers, settings=settings)

    register_handler(
        EXTRA_COPIES,
        handle,
        name="Removing extra copies",
        family=Family.OTHER,
        # One at a time: two runs would judge the same copies.
        alone=True,
        urgency=BACKGROUND_PRIORITY,
    )
