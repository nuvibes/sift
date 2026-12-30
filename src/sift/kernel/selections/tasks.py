# SPDX-License-Identifier: AGPL-3.0-or-later
"""The tasks behind a kept selection: listing a large one, acting on one, and letting old ones go."""

from __future__ import annotations

from sift.kernel.jobs import JobContext, JobFailedPermanently, register_handler
from sift.kernel.jobs.quiet_hours import WHEN_QUIET
from sift.kernel.jobs.schedules import ScheduledTask, register_schedule
from sift.kernel.selections.acting import ACT_ON_SELECTION, NAME, Actions
from sift.kernel.selections.store import LIST_FILES, SelectionRefused, Selections

SELECTIONS_PRUNE = "selections_prune"

#: Daily: a selection is kept for a day.
PRUNE_EVERY_SECONDS = 24 * 60 * 60

#: Upkeep nobody times: drawn on no pane, run once a day at the opening of quiet hours.
register_schedule(
    ScheduledTask(
        id="selections-prune",
        title="Delete old selections",
        explain="Deletes the lists Sift keeps of files you selected, a day after you select them.",
        job_type=SELECTIONS_PRUNE,
        when_default=WHEN_QUIET,
        every=lambda _values: PRUNE_EVERY_SECONDS,
        shown=False,
    )
)


def register_handlers(*, selections: Selections, actions: Actions) -> None:
    """Claim the tasks. Called once, at start."""

    async def listing(context: JobContext) -> None:
        wanted = context.require_str("selection_id", "This task needs a selection to list.")
        try:
            await selections.list_files(wanted)
        except SelectionRefused as refused:
            raise JobFailedPermanently(str(refused.detail)) from refused

    register_handler(LIST_FILES, listing, name="Listing selected files", unlisted=True)
    # One at a time: a second waits behind the first rather than racing it for the writer.
    register_handler(ACT_ON_SELECTION, actions.run, name=NAME, alone=True)

    async def prune(context: JobContext) -> None:
        went = await selections.sweep()
        await context.set_note(f"Deleted {went:,} {'selection' if went == 1 else 'selections'}")

    register_handler(SELECTIONS_PRUNE, prune, name="Deleting old selections", unlisted=True)
