# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable

from sift.kernel.jobs import JobContext, register_handler
from sift.kernel.log import get_logger
from sift.slices.tasks.parts import DryReport, Selection

log = get_logger(__name__)

TASK_DRY_RUN = "task_dry_run"

Rehearse = Callable[[str, Selection, str | None], Awaitable[DryReport]]


def selection_of(payload: dict[str, object]) -> Selection:
    parts = payload.get("parts")
    folders = payload.get("locations")
    return Selection(
        parts=tuple(str(one) for one in parts) if isinstance(parts, list) else None,
        locations=tuple(str(one) for one in folders) if isinstance(folders, list) else None,
    )


def register_handlers(rehearse: Rehearse) -> None:

    async def handle(context: JobContext) -> None:
        task_id = str(context.payload.get("task") or "")
        report = await rehearse(task_id, selection_of(context.payload), context.job.requested_by)
        await context.set_progress(1.0)
        await context.set_note(report.note())
        log.info("tasks.dry_run", task=task_id)

    register_handler(TASK_DRY_RUN, handle, name="Checking what a task would do")
