# SPDX-License-Identifier: AGPL-3.0-or-later
"""The task that keeps the messages table small, the pass that tells a guest what was added to
what is shared with them, and their jobs."""

from __future__ import annotations

import asyncio

from sift.kernel import messages as kept
from sift.kernel.access import visibility_arrivals
from sift.kernel.db import Database
from sift.kernel.jobs import JobContext, JobQueue, register_handler
from sift.kernel.jobs.quiet_hours import WHEN_QUIET
from sift.kernel.jobs.schedules import ScheduledTask, register_schedule

MESSAGES_PRUNE = "messages_prune"
MESSAGES_ADDED = "messages_added"

#: The name of the task that asks for the pass behind a write.
ASKING_TASK = "messages.asking"

#: Daily: the horizons are in days.
PRUNE_EVERY_SECONDS = 24 * 60 * 60

#: Upkeep nobody times: drawn on no pane, run once a day at the opening of quiet hours.
register_schedule(
    ScheduledTask(
        id="messages-prune",
        title="Delete old messages",
        explain="Deletes messages 30 days after you read them, and unread ones after 180 days.",
        job_type=MESSAGES_PRUNE,
        when_default=WHEN_QUIET,
        every=lambda _values: PRUNE_EVERY_SECONDS,
        shown=False,
    )
)


def register_handlers(*, database: Database, queue: JobQueue) -> None:
    """Claim the job types, and ask for the pass after every write that leaves an arrival.
    Called once, at boot."""
    asked: set[asyncio.Task[str]] = set()

    def ask() -> None:
        task = asyncio.get_running_loop().create_task(
            queue.enqueue_when_settled(MESSAGES_ADDED), name=ASKING_TASK
        )
        asked.add(task)
        task.add_done_callback(asked.discard)

    async def added(context: JobContext) -> None:
        told = await kept.tell_what_arrived(database)
        if told is None:
            await context.queue.enqueue_when_settled(MESSAGES_ADDED)
            return
        await context.set_note(f"Told guests of {told:,} {'thing' if told == 1 else 'things'}")

    register_handler(MESSAGES_ADDED, added, name="Telling guests what was added", unlisted=True)
    visibility_arrivals.when_waiting(database, ask)

    async def prune(context: JobContext) -> None:
        removed = await kept.prune(database)
        await context.set_note(f"Deleted {removed:,} {'message' if removed == 1 else 'messages'}")

    register_handler(MESSAGES_PRUNE, prune, name="Deleting old messages", unlisted=True)
