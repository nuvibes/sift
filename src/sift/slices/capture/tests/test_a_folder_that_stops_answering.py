# SPDX-License-Identifier: AGPL-3.0-or-later
"""An import whose library folder stops answering part way: given up, tried again, and landed once,
whatever the copy left waiting did in the end."""

from __future__ import annotations

import os
import shutil
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import lanes, library_write, long_paths
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, Root
from sift.kernel.ingress import Origin
from sift.kernel.jobs import JobContext
from sift.kernel.tests.silent_disk import SilentDisk
from sift.slices.capture import pipeline
from sift.slices.capture.pipeline import import_file

from .conftest import VIDEO_SECONDS, RecordingReindexer, draw

pytestmark = [pytest.mark.integration]

Context = Callable[[str, dict[str, object]], Awaitable[JobContext]]


@pytest.fixture
def disks(
    monkeypatch: pytest.MonkeyPatch, root: Root, root_path: Path, tmp_path: Path
) -> Iterator[SilentDisk]:
    silent = SilentDisk(monkeypatch, library=root_path, staging=tmp_path / "staging")
    yield silent
    silent.release()


#: Where the import stops: what hangs, and whether it does its work before it goes quiet.
STEPS: dict[str, tuple[Any, str, bool]] = {
    "whether Sift may write there": (library_write, "check_folder_writable", False),
    "the room on the disk": (shutil, "disk_usage", False),
    "the name is not claimed": (os, "open", False),
    "the name is claimed and nothing said": (os, "open", True),
    "the copy is there and nothing says so": (os, "stat", True),
}


@pytest.mark.parametrize("step", STEPS)
async def test_an_import_tried_again_lands_one_copy(
    disks: SilentDisk,
    context_for: Context,
    settings: Settings,
    content_store: ContentStore,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    reindexer: RecordingReindexer,
    default_folder: str,
    step: str,
) -> None:
    staged = draw(tmp_path / "staging" / "clip.mp4", "testsrc2=size=64x64:rate=5", VIDEO_SECONDS)
    module, name, after = STEPS[step]

    async def lands() -> None:
        await import_file(
            path=staged,
            origin=Origin.DROP,
            dest_folder_id=default_folder,
            ctx=await context_for("import", {"staging_id": "x"}),
            settings=settings,
            reindexer=reindexer,
        )

    about = root_path / "clip.mp4" if module in (os, Path) else root_path
    disks.hangs(module, name, about=about, after=after)
    with pytest.raises(lanes.StoppedAnswering) as stopped:
        await lands()
    assert stopped.value.storage == "library"
    assert lanes.stuck() == {"library": 1}, "the staged file's disk answered"
    assert staged.is_file(), "the bytes are kept for the retry"

    await disks.answers()
    assert list(root_path.iterdir()) == [], "the copy left waiting took itself back"
    await lands()
    assert [one.name for one in root_path.iterdir()] == ["clip.mp4"]
    assert await content_store.location_at(root.id, "clip.mp4") is not None


async def test_a_staged_file_that_stops_answering_never_marks_the_library_stuck(
    disks: SilentDisk, root: Root, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.kernel.destination import Destination

    staged = tmp_path / "staging" / "clip.mp4"
    staged.parent.mkdir()
    staged.write_bytes(b"the bytes")
    disks.hangs(long_paths, "open", about=staged)
    to = Destination(root=root, rel_dir="", folder_id="top")
    with pytest.raises(lanes.StoppedAnswering) as stopped:
        await pipeline._copied_in(staged, to)
    assert (stopped.value.storage, lanes.stuck()) == ("staging", {"staging": 1})
    await disks.answers()
