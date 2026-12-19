# SPDX-License-Identifier: AGPL-3.0-or-later
"""A scan between two steps of a move to another disk finds neither a second copy nor a missing one.

The move's row and its two copies are laid down here as the move leaves them (`organize.transfer`
makes them for real): the copy at the target before the location is repointed, and the first copy
after it."""

from __future__ import annotations

import shutil
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest

from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, LibraryStore, Root
from sift.kernel.content.transfers import Step, Transfer, TransferStore
from sift.kernel.db import Database
from sift.kernel.jobs import JobContext
from sift.slices.library_roots import jobs
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.tests.conftest import RecordingReindexer
from sift.testing.library import a_png

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("handlers")]

Context = Callable[[str, dict[str, object]], Awaitable[JobContext]]


@pytest.fixture
async def second(library_store: LibraryStore, tmp_path: Path) -> Root:
    directory = tmp_path / "slow"
    directory.mkdir()
    return await library_store.create_root(name="Slow", abs_path=directory)


async def _scan(
    context_for: Context,
    root: Root,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)


async def _places(database: Database) -> list[tuple[str, str, str]]:
    rows = await database.fetch_all(
        "SELECT root_id, rel_path, status FROM asset_locations ORDER BY root_id, rel_path"
    )
    return [(str(row["root_id"]), str(row["rel_path"]), str(row["status"])) for row in rows]


@pytest.mark.parametrize("step", [Step.PLACED, Step.REPOINTED])
async def test_a_scan_of_either_disk_between_two_steps_sees_one_file_present(
    step: Step,
    context_for: Context,
    root: Root,
    root_path: Path,
    second: Root,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    temp_db: Database,
    content_store: ContentStore,
) -> None:
    (root_path / "p.png").write_bytes(a_png(3, 8))
    await _scan(context_for, root, settings, service, reindexer)
    location = await content_store.location_at(root.id, "p.png")
    assert location is not None
    shutil.copy2(root_path / "p.png", Path(second.abs_path) / "p.png")
    store = TransferStore(temp_db)
    await store.begin(
        Transfer(
            id="move",
            location_id=location.id,
            asset_id=location.asset_id,
            from_root_id=root.id,
            from_rel_path="p.png",
            to_root_id=second.id,
            to_rel_path="p.png",
            to_folder_id=None,
            staging=".p.png.move.sift-part",
            step=Step.INTENT,
        ),
        now=1,
    )
    await store.placed("move", now=2)
    if step is Step.REPOINTED:
        await content_store.relocate(
            location.id,
            root_id=second.id,
            rel_path="p.png",
            then=TransferStore.repointed("move", now=3),
        )
    named = root.id if step is Step.PLACED else second.id

    await _scan(context_for, second, settings, service, reindexer)
    await _scan(context_for, root, settings, service, reindexer)

    assert await _places(temp_db) == [(named, "p.png", "present")]
