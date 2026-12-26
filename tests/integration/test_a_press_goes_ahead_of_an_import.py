# SPDX-License-Identifier: AGPL-3.0-or-later
"""Each task a person presses and waits for is the next one claimed while an import has thousands
of files waiting, whether it is new or joins a row already waiting."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from types import SimpleNamespace
from typing import Any, cast

import pytest

import sift.main  # noqa: F401 (every slice registers its tables)
from sift.kernel.access import Viewer
from sift.kernel.jobs import WAITED_ON_PRIORITY, JobContext, JobQueue, register_handler
from sift.slices.delete import task as deleting_files
from sift.slices.people import merge_task as merging_people
from sift.slices.photo_sets import deleting, filling
from sift.slices.songs import merge_task as merging_songs
from sift.slices.swap import undo_task

pytestmark = [pytest.mark.usefixtures("clean_handlers"), pytest.mark.integration]

PRESSER = "acct-1"

Press = Callable[[JobQueue], Awaitable[Any]]


async def _delete(queue: JobQueue) -> None:
    actor = cast(Viewer, SimpleNamespace(id=PRESSER))
    files = [f"file{n}" for n in range(deleting_files.MOST_WHILE_WAITING + 1)]
    await deleting_files.start(queue, files, mode="disk", actor=actor)


async def _fill(queue: JobQueue) -> None:
    await filling.Filling.start(cast(filling.Filling, None), queue, by=PRESSER)


PRESSES: dict[str, Press] = {
    deleting_files.DELETE_FILES: _delete,
    filling.FILL: _fill,
    deleting.FINISH_DELETING: lambda queue: deleting.start(queue, by=PRESSER),
    undo_task.UNDO_SWAP: lambda queue: undo_task.start(queue, "one", actor_id=PRESSER),
    merging_people.MERGE_PEOPLE: lambda queue: merging_people.start(
        queue, "person", "one", actor_id=PRESSER
    ),
    merging_songs.MERGE_SONGS: lambda queue: merging_songs.start(queue, "one", actor_id=PRESSER),
}


async def _nothing(_context: JobContext) -> None:
    return None


async def _an_import_waits(queue: JobQueue, job_type: str) -> None:
    for kind in ("read_a_file", job_type):
        register_handler(kind, _nothing, name=f"Test {kind}")
    files = [{"asset_id": f"new{n}"} for n in range(200)]
    await queue.enqueue_many("read_a_file", files, priority=WAITED_ON_PRIORITY)


@pytest.mark.parametrize("job_type", PRESSES)
async def test_a_pressed_task_is_claimed_next(job_queue: JobQueue, job_type: str) -> None:
    await _an_import_waits(job_queue, job_type)
    await PRESSES[job_type](job_queue)

    claimed = await job_queue.claim("worker")
    assert claimed is not None and claimed.type == job_type


@pytest.mark.parametrize("job_type", [filling.FILL, deleting.FINISH_DELETING])
async def test_a_press_that_joins_a_row_sift_queued_brings_it_forward(
    job_queue: JobQueue, job_type: str
) -> None:
    await _an_import_waits(job_queue, job_type)
    waiting = await job_queue.enqueue(job_type, {}, requested_by=None)
    await PRESSES[job_type](job_queue)

    claimed = await job_queue.claim("worker")
    assert claimed is not None and claimed.id == waiting
