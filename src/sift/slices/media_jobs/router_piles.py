# SPDX-License-Identifier: AGPL-3.0-or-later
"""The presses on a whole pile of tasks; each answers how many, and the task where it was one."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from sift.kernel import wiring
from sift.kernel.access import Repository, Viewer
from sift.kernel.db import Database
from sift.kernel.jobs import Job, JobQueue
from sift.kernel.jobs.families import CHECKS
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.wire import Wire
from sift.slices.auth import csrf_protect, require_admin
from sift.slices.media_jobs.activity_wire import NamedTask, Stopped
from sift.slices.media_jobs.reading import unfinished_now
from sift.slices.media_jobs.router import _access, _database, _task_named
from sift.slices.media_jobs.router_controls import WhichWork, types_of
from sift.slices.media_jobs.shown import Shown

piles = APIRouter()

_NamesIt = Callable[[Job | None], Awaitable[NamedTask | None]]


def _names_it(
    database: Annotated[Database | None, Depends(_database)],
    access: Annotated[Repository | None, Depends(_access)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> _NamesIt:
    """How a press on a whole pile names the one task it took, for this viewer."""
    return lambda job: _task_named(database, job, Shown(access, viewer))


class Retried(Wire):
    """How many jobs went back in the queue, and which where it was one."""

    retried: int
    task: NamedTask | None = None


@piles.post("/retry-failed", dependencies=[Depends(csrf_protect)])
async def retry_failed_jobs(
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    name_it: Annotated[_NamesIt, Depends(_names_it)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> Retried:
    """Put everything that failed back in the queue; canceled work is left alone.

    Nothing to retry is a success with a zero, not a 404.
    """
    took = await queue.retry_failed()
    return Retried(retried=took.rows, task=await name_it(took.one))


@piles.post("/retry-canceled", dependencies=[Depends(csrf_protect)])
async def retry_canceled_jobs(
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    name_it: Annotated[_NamesIt, Depends(_names_it)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> Retried:
    """Start everything that was stopped, again: the other half of `cancel-all`.

    Failures are left alone; `retry-failed` is for them. Nothing to start is a success with a zero.
    """
    took = await queue.retry_canceled()
    return Retried(retried=took.rows, task=await name_it(took.one))


class Cleared(Wire):
    """How many settled jobs were thrown away, and which where it was one."""

    cleared: int
    task: NamedTask | None = None


@piles.post("/clear-failed", dependencies=[Depends(csrf_protect)])
async def clear_failed_jobs(
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    name_it: Annotated[_NamesIt, Depends(_names_it)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> Cleared:
    """Throw away everything that failed, for the failures no retry can fix.

    Canceled and finished work is left alone. Nothing to clear is a success with a zero.
    """
    took = await queue.clear_failed()
    return Cleared(cleared=took.rows, task=await name_it(took.one))


@piles.post("/clear-canceled", dependencies=[Depends(csrf_protect)])
async def clear_canceled_jobs(
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    name_it: Annotated[_NamesIt, Depends(_names_it)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> Cleared:
    """Throw away everything that was stopped, the pile a stopped import leaves behind.

    Finished work is left alone. Nothing to clear is a success with a zero.
    """
    took = await queue.clear_canceled()
    return Cleared(cleared=took.rows, task=await name_it(took.one))


@piles.post("/cancel-all", dependencies=[Depends(csrf_protect)])
async def cancel_everything(
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    name_it: Annotated[_NamesIt, Depends(_names_it)],
    ledger: Annotated[Ledger, Depends(wiring.ledger)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> Stopped:
    """Stop every job that has not finished, running work included: what runs keeps queueing
    more (a scan hands out a read per file).

    Nothing is deleted, and the next scan of a folder picks up what was never read. Nothing to stop
    is a success with a zero.
    """
    # Told first, so the runs this press ends are recorded as stopped by hand.
    ledger.stopped_by_hand()
    runs, one = await unfinished_now(queue)
    took = await queue.cancel_everything()
    return Stopped(stopped=took.rows, runs=runs, task=await name_it(one or took.one))


@piles.post("/cancel-work", dependencies=[Depends(csrf_protect)])
async def cancel_work(
    which: WhichWork,
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    name_it: Annotated[_NamesIt, Depends(_names_it)],
    ledger: Annotated[Ledger, Depends(wiring.ledger)],
) -> Stopped:
    """Cancel every unfinished task of a pass or one of its sub-tasks; the whole queue is
    `cancel-all`, so a press naming neither is refused."""
    named = types_of(which)
    if named is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Name a task or one of its parts.")
    ledger.stopped_by_hand([one for one in named[0] if one not in CHECKS])
    took = await queue.stop_types(*named)
    return Stopped(stopped=took.rows, task=await name_it(took.one))
