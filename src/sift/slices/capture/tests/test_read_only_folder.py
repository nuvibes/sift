# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file taken in is refused, before a byte lands, by a library folder Sift may not write in."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.config import Settings
from sift.kernel.content import FolderRow
from sift.kernel.ingress import NoDestination, Origin
from sift.kernel.jobs import JobContext
from sift.slices.capture.pipeline import import_file

from .conftest import VIDEO_SECONDS, RecordingReindexer, draw

pytestmark = [pytest.mark.integration]


async def test_a_read_only_folder_refuses_the_file_and_nothing_lands(
    context_for: Callable[[str, dict[str, object]], Awaitable[JobContext]],
    settings: Settings,
    subfolder: FolderRow,
    root_path: Path,
    tmp_path: Path,
    reindexer: RecordingReindexer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sift.kernel.paths import is_writable as real

    # Windows ignores chmod, so the filesystem's answer is faked for this library alone.
    def refusing_here(path: Path, **_options: str) -> bool:
        return False if root_path in (path, *path.parents) else real(path)

    monkeypatch.setattr("sift.kernel.content.library.is_writable", refusing_here)
    staged = draw(tmp_path / "staging" / "clip.mp4", "testsrc2=size=64x64:rate=5", VIDEO_SECONDS)
    before = sorted(root_path.rglob("*"))
    ctx = await context_for("import", {"staging_id": "x"})

    with pytest.raises(
        NoDestination, match="Sift doesn't have permission to change files in this folder, so"
    ):
        await import_file(
            path=staged,
            origin=Origin.DROP,
            dest_folder_id=subfolder.id,
            ctx=ctx,
            settings=settings,
            reindexer=reindexer,
        )

    assert sorted(root_path.rglob("*")) == before
    assert staged.is_file()
