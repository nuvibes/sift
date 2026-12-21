# SPDX-License-Identifier: AGPL-3.0-or-later
"""The task that keeps the messages table small, and its job."""

from __future__ import annotations

from sift.kernel import messages as kept
from sift.kernel.db import Database
from sift.kernel.jobs import JobContext, register_handler
from sift.kernel.jobs.quiet_hours import WHEN_QUIET
from sift.kernel.jobs.schedules import ScheduledTask, register_schedule

MESSAGES_PRUNE = "messages_prune"

#: Daily: the horizons are in days.
PRUNE_EVERY_SECONDS = 24 * 60 * 60

#: Upkeep nobody times: drawn on no pane, run once a day at the opening of quiet hours.
register_schedule(
    ScheduledTask(
        id="messages-prune",
        title="Delete old messages",
        explain="Deletes read messages after 30 days, and any message after 180 days.",
        job_type=MESSAGES_PRUNE,
        when_default=WHEN_QUIET,
        every=lambda _values: PRUNE_EVERY_SECONDS,
        shown=False,
    )
)


def register_handlers(*, database: Database) -> None:
    """Claim the prune's job type. Called once, at boot."""

    async def prune(context: JobContext) -> None:
        removed = await kept.prune(database)
        await context.set_note(f"Deleted {removed:,} {'message' if removed == 1 else 'messages'}")

    register_handler(MESSAGES_PRUNE, prune, name="Deleting old messages", unlisted=True)
