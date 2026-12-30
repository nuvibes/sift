# SPDX-License-Identifier: AGPL-3.0-or-later
"""A task counted in files counts each file once, however many of its tasks wait: its preview, its
strip and its fingerprint by themselves, and the task of a run that names them."""

from __future__ import annotations

from datetime import datetime

import pytest

import sift.main  # noqa: F401 (every task, and every schema, is declared by importing it)
from sift.kernel.access import Role, Viewer
from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue
from sift.kernel.jobs.queue_rows import WaitingFiles, WaitingWork
from sift.kernel.jobs.quiet_hours import AT_NOW, AT_QUIET
from sift.kernel.settings_registry import get_registered
from sift.slices.tasks import EVERYTHING, KeepAwake, Selection, TasksService, TaskState
from sift.slices.tasks.service import _work_of
from sift.wiring.tasks import TASK_ORDER, rows_products

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("clean_handlers")]

_STARTERS = (
    "generate",
    "identify",
    "faces",
    "smart-search",
    "watermarks",
    "music",
    "music-lookup",
    "enrichment",
)


class _Settings:
    async def get(self, key: str) -> object:
        declared = get_registered(key)
        return None if declared is None else declared.default


async def _nothing(at: str, viewer: Viewer, only: Selection = EVERYTHING) -> list[str]:
    return []


def _service(queue: JobQueue, temp_db: Database) -> TasksService:
    return TasksService(
        queue=queue,
        read=_Settings().get,
        database=temp_db,
        ledger=None,
        governs={"generate": ("preview", "sprite", "fingerprint_file")},
        starters={one: _nothing for one in _STARTERS},
        keep_awake=KeepAwake(lambda _flags: 1),
        order=TASK_ORDER,
        products=rows_products({"generate": ("previews", "sprites", "fingerprints")}),
        carriers=("generate", "generate_file"),
        now=lambda: datetime.now().replace(hour=13).timestamp(),
    )


async def _generate(service: TasksService) -> TaskState:
    rows = {one.task.id: one for one in await service.states(Viewer(id="a", role=Role.ADMIN))}
    assert rows["generate"].task.unit[0] == "file"
    return rows["generate"]


@pytest.mark.regression
async def test_the_generate_row_counts_each_file_once_across_all_its_tasks(
    temp_db: Database,
) -> None:
    """Three files: a video with four tasks of its own and a run's, a second video only a run's,
    and a photo with one. Eight waiting tasks are three files."""
    await temp_db.initialize_schema()
    queue = JobQueue(temp_db)
    service = _service(queue, temp_db)

    async def add(job_type: str, payload: dict[str, object], at: str | None = None) -> None:
        await queue.enqueue(job_type, payload, require_handler=False, at=at)

    for job_type in ("preview", "sprite", "fingerprint_file"):
        await add(job_type, {"asset_id": "a-video"})
    for product in ("previews", "sprites"):
        await add("generate_file", {"asset_id": "a-video", "products": [product]})
    await add("generate_file", {"asset_id": "b-video", "products": ["previews", "sprites"]})
    await add("generate_file", {"asset_id": "c-video", "products": ["music"]})
    await add("fingerprint_file", {"asset_id": "a-photo"})
    # The run's own page walks the library: it is no file.
    await add("generate", {"products": ["previews"]})

    generate = await _generate(service)
    assert (generate.waiting, generate.held) == (3, 0)


@pytest.mark.regression
async def test_a_file_is_held_to_quiet_hours_only_when_all_its_tasks_are(
    temp_db: Database,
) -> None:
    await temp_db.initialize_schema()
    queue = JobQueue(temp_db)
    service = _service(queue, temp_db)
    for asset, job_type, at in (
        ("a-video", "preview", AT_QUIET),
        ("a-video", "sprite", AT_QUIET),
        ("b-video", "preview", AT_QUIET),
        ("b-video", "sprite", AT_NOW),
    ):
        await queue.enqueue(job_type, {"asset_id": asset}, require_handler=False, at=at)

    generate = await _generate(service)
    assert (generate.waiting, generate.held) == (2, 1)


async def test_a_file_nothing_is_queued_for_is_never_counted_as_waiting(temp_db: Database) -> None:
    """The row's number is said as "queued", so it is of the queue: a file that only lacks its
    pictures is not in it until a task is there for it."""
    await temp_db.initialize_schema()
    queue = JobQueue(temp_db)
    service = _service(queue, temp_db)
    await temp_db.execute(
        "INSERT INTO assets (id, identity, media_type, size_bytes, added_at, probed_at)"
        " VALUES ('a-video', 'digest-a', 'video', 1, 1, 1)"
    )
    assert (await _generate(service)).waiting == 0

    await queue.enqueue("preview", {"asset_id": "a-video"}, require_handler=False)
    assert (await _generate(service)).waiting == 1


async def test_a_card_whose_every_file_waits_for_quiet_hours_says_when_they_open() -> None:
    files = [WaitingFiles(2, (WaitingWork("file", True, ("faces",)),))]
    work = _work_of((), ("faces",), live={}, held={}, held_waiting={}, carried=[], files=files)
    assert (work.waiting, work.held, work.holding) == (2, 2, 2)
