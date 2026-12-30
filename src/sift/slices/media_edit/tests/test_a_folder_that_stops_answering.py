# SPDX-License-Identifier: AGPL-3.0-or-later
"""An edit whose library folder stops answering: given up, and its next run makes the one copy."""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import lanes
from sift.kernel.access import Repository, Viewer
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue
from sift.kernel.storage_waits import NOT_ANSWERING
from sift.kernel.tests.silent_disk import SilentDisk
from sift.slices.media_edit import jobs as job_module
from sift.slices.media_edit.editor import EditService
from sift.slices.media_edit.router import _refusal
from sift.slices.media_edit.tests.conftest import FakeDuplicates, FakeReindexer, Library
from sift.slices.media_edit.tests.test_edit_job import CORPUS, FakeFfmpeg, run_edit, step
from sift.slices.organize.service import Organizer

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("stub_handlers")]


@pytest.fixture
def disks(monkeypatch: pytest.MonkeyPatch, managed: Library) -> Iterator[SilentDisk]:
    silent = SilentDisk(monkeypatch, library=managed.path)
    yield silent
    silent.release()


@pytest.mark.parametrize(
    ("module", "name", "after"),
    [
        (shutil, "disk_usage", False),
        (os.path, "exists", False),
        (job_module, "verify_ingress", True),
    ],
    ids=["the room", "whether it was built", "the finished file"],
)
async def test_an_edit_given_up_on_leaves_the_name_free_for_its_next_run(
    disks: SilentDisk,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    settings: Settings,
    access: Repository,
    organizer: Organizer,
    editor: EditService,
    temp_db: Database,
    content_store: ContentStore,
    job_queue: JobQueue,
    monkeypatch: pytest.MonkeyPatch,
    module: Any,
    name: str,
    after: bool,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")

    async def runs() -> None:
        monkeypatch.setattr(job_module, "run_tool", FakeFfmpeg(CORPUS / "accepted.jpg").run)
        await run_edit(
            asset_id=original.asset.id,
            steps=[step(operation="rotate", turn="right")],
            filename="photo-rotated-right.jpg",
            admin=admin,
            settings=settings,
            access=access,
            organizer=organizer,
            editor=editor,
            duplicates=FakeDuplicates(),
            reindexer=FakeReindexer(),
            temp_db=temp_db,
            content_store=content_store,
            job_queue=job_queue,
        )

    disks.hangs(module, name, about=managed.path, after=after)
    with pytest.raises(lanes.StoppedAnswering):
        await runs()
    await disks.answers()
    assert [one.name for one in managed.path.iterdir()] == ["photo.jpg"]
    await temp_db.execute("UPDATE jobs SET state = 'done'")
    await runs()
    kept = sorted(one.name for one in managed.path.iterdir())
    assert kept == ["photo-rotated-right.jpg", "photo.jpg"]


def test_a_request_is_refused_in_a_sentence() -> None:
    refused = _refusal(lanes.StoppedAnswering(Path("a"), "share"))
    assert (refused.status_code, refused.detail) == (409, NOT_ANSWERING)
