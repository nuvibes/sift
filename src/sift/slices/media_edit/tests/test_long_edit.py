# SPDX-License-Identifier: AGPL-3.0-or-later
"""A copy past Windows' limit is made and kept, and a sample's leftovers are tidied."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.access import Repository, Viewer
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue
from sift.kernel.long_paths import listed, open_whole, read_bytes, system_path, system_tree
from sift.slices.media_edit import jobs, tidy
from sift.slices.media_edit.editor import EditService
from sift.slices.media_edit.service import CompressService
from sift.slices.media_edit.tests import test_edit_job
from sift.slices.media_edit.tests.conftest import FakeDuplicates, FakeReindexer, Library
from sift.slices.media_edit.tests.test_jobs import CORPUS, FakeFfmpeg, run_compress
from sift.slices.media_edit.tests.test_jobs import duplicates as duplicates
from sift.slices.media_edit.tests.test_jobs import ffmpeg as ffmpeg
from sift.slices.media_edit.tests.test_jobs import reindexer as reindexer
from sift.slices.organize.service import Organizer
from sift.testing.short_paths import FILE, long_paths_really_off

DEEP = "d" * 110

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.usefixtures("stub_handlers"),
    pytest.mark.skipif(sys.platform != "win32", reason="the limit is Windows' own"),
]


async def test_the_copy_lands_beside_a_deep_original(
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    settings: Settings,
    access: Repository,
    organizer: Organizer,
    compressor: CompressService,
    duplicates: FakeDuplicates,
    reindexer: FakeReindexer,
    temp_db: Database,
    content_store: ContentStore,
    job_queue: JobQueue,
    ffmpeg: Callable[..., FakeFfmpeg],
) -> None:
    folder = managed.path / DEEP / DEEP
    os.makedirs(system_tree(folder))
    original = await add_file(managed, f"{DEEP}/{DEEP}/clip.mp4")
    ran = ffmpeg(CORPUS / "accepted.mp4", sizes=[1000])
    with long_paths_really_off():
        await run_compress(
            asset_id=original.asset.id,
            filename="clip-10MB.mp4",
            admin=admin,
            settings=settings,
            access=access,
            organizer=organizer,
            compressor=compressor,
            duplicates=duplicates,
            reindexer=reindexer,
            temp_db=temp_db,
            content_store=content_store,
            job_queue=job_queue,
        )
        assert sorted(one.name for one, _entry in listed(folder)) == ["clip-10MB.mp4", "clip.mp4"]
        # What the stand-in encoder wrote last: its bytes, and 32 more for each run of it.
        made = (CORPUS / "accepted.mp4").read_bytes() + bytes(32 * len(ran.calls))
        assert read_bytes(folder / "clip-10MB.mp4") == made
    assert system_tree(folder / "clip.mp4") in ran.calls[0]
    landed = await content_store.location_at(managed.root.id, f"{DEEP}/{DEEP}/clip-10MB.mp4")
    assert landed is not None
    kept = [dict(row) for row in await temp_db.fetch_all("SELECT * FROM asset_locations")]
    assert "?" not in str(kept)


async def test_an_edits_copy_passes_the_limit_beside_an_original_that_does_not(
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    settings: Settings,
    access: Repository,
    organizer: Organizer,
    editor: EditService,
    duplicates: FakeDuplicates,
    reindexer: FakeReindexer,
    temp_db: Database,
    content_store: ContentStore,
    job_queue: JobQueue,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The added words of the copy's name are what makes its path too long."""
    inside = "d" * (FILE - len(str(managed.path / "x" / "photo.jpg")) + 1)
    folder = managed.path / inside
    assert len(str(folder / "photo.jpg")) == FILE
    os.makedirs(system_tree(folder))
    original = await add_file(managed, f"{inside}/photo.jpg", source="accepted.jpg")
    fake = test_edit_job.FakeFfmpeg(CORPUS / "accepted.jpg")
    monkeypatch.setattr(jobs, "run_tool", fake.run)
    with long_paths_really_off():
        await test_edit_job.run_edit(
            asset_id=original.asset.id,
            steps=[test_edit_job.step(operation="rotate", turn="right")],
            filename="photo-rotated-right.jpg",
            admin=admin,
            settings=settings,
            access=access,
            organizer=organizer,
            editor=editor,
            duplicates=duplicates,
            reindexer=reindexer,
            temp_db=temp_db,
            content_store=content_store,
            job_queue=job_queue,
        )
        names = sorted(one.name for one, _entry in listed(folder))
        assert names == ["photo-rotated-right.jpg", "photo.jpg"]
        kept = read_bytes(folder / "photo-rotated-right.jpg")
    assert kept == (CORPUS / "accepted.jpg").read_bytes() + bytes(32)
    landed = await content_store.location_at(managed.root.id, f"{inside}/photo-rotated-right.jpg")
    assert landed is not None


def test_a_deep_sample_is_measured_and_removed(tmp_path: Path) -> None:
    sample = tmp_path / DEEP / DEEP / "a.mp4"
    os.makedirs(system_tree(sample.parent))
    with long_paths_really_off():
        with open_whole(sample, "wb") as writing:
            writing.write(b"four")
        assert tidy._size(sample) == 4
        assert tidy._remove_all([sample]) == 1
        assert not os.path.exists(system_path(sample))
