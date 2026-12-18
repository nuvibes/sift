# SPDX-License-Identifier: AGPL-3.0-or-later
"""A task counted in files whose types are each a product of the same files: a video waiting for
its preview, its strip and its fingerprint is one file waiting, not three."""

from __future__ import annotations

from datetime import datetime

import pytest

import sift.main  # noqa: F401 (every task, and every schema, is declared by importing it)
from sift.kernel.access import Role, Viewer
from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue
from sift.kernel.settings_registry import get_registered
from sift.slices.tasks import EVERYTHING, KeepAwake, Selection, TasksService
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


def test_one_files_products_are_one_file_waiting() -> None:
    """The night's import: 4,470 previews, 4,473 strips and 12,660 fingerprints were 12,660 files,
    said as 21,603."""
    live = {
        "preview": {"queued": 4470},
        "sprite": {"queued": 4473},
        "fingerprint_file": {"queued": 12660},
    }
    held = {"preview": 10, "fingerprint_file": 30}
    types = ("generate", *live)
    kept = {"live": live, "held": {}, "held_waiting": held, "carried": []}

    summed = _work_of(types, ("previews",), **kept, uncounted=frozenset({"generate"}))  # type: ignore[arg-type]
    assert (summed.waiting, summed.held) == (21_603, 40)
    files = _work_of(types, ("previews",), **kept, uncounted=frozenset({"generate"}), per_file=True)  # type: ignore[arg-type]
    assert (files.waiting, files.held) == (12_660, 30)


async def test_the_generate_row_counts_files_not_products(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    queue = JobQueue(temp_db)
    service = TasksService(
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
        passes=("generate", "identify"),
        now=lambda: datetime.now().replace(hour=13).timestamp(),
    )
    for job_type in ("preview", "sprite", "fingerprint_file"):
        await queue.enqueue(job_type, {"asset_id": "a-video"}, require_handler=False)
    await queue.enqueue("fingerprint_file", {"asset_id": "a-photo"}, require_handler=False)

    rows = {one.task.id: one for one in await service.states(Viewer(id="a", role=Role.ADMIN))}

    assert rows["generate"].task.unit[0] == "file"
    assert rows["generate"].waiting == 2
