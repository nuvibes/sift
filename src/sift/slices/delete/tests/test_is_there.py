# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel import lanes
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.slices.delete.service import Deleter

from .conftest import Library
from .test_inside_an_archive import add_member

Add = Callable[..., Any]


async def test_a_copy_on_the_disk_at_the_size_sift_knew_is_there(
    deleter: Deleter, managed: Library, add_file: Add
) -> None:
    kept = await add_file(managed, "kept.mp4")

    assert await deleter.is_there(kept.asset.id) is True


async def test_a_copy_gone_from_the_disk_is_not_there(
    deleter: Deleter, managed: Library, add_file: Add
) -> None:
    kept = await add_file(managed, "kept.mp4")
    (managed.path / "kept.mp4").unlink()

    assert await deleter.is_there(kept.asset.id) is False


async def test_a_copy_cut_short_is_not_there(
    deleter: Deleter, managed: Library, add_file: Add
) -> None:
    kept = await add_file(managed, "kept.mp4")
    (managed.path / "kept.mp4").write_bytes(b"cut short")

    assert await deleter.is_there(kept.asset.id) is False


async def test_a_folder_where_the_copy_was_is_not_there(
    deleter: Deleter, managed: Library, add_file: Add
) -> None:
    kept = await add_file(managed, "kept.mp4")
    (managed.path / "kept.mp4").unlink()
    (managed.path / "kept.mp4").mkdir()

    assert await deleter.is_there(kept.asset.id) is False


async def test_a_copy_sift_marked_missing_is_not_asked_for(
    deleter: Deleter, managed: Library, add_file: Add, temp_db: Database
) -> None:
    kept = await add_file(managed, "kept.mp4")
    await temp_db.execute(
        "UPDATE asset_locations SET status = 'missing' WHERE asset_id = ?", (kept.asset.id,)
    )

    assert await deleter.is_there(kept.asset.id) is False


async def test_a_storage_that_does_not_answer_is_a_no(
    deleter: Deleter, managed: Library, add_file: Add, monkeypatch: pytest.MonkeyPatch
) -> None:
    kept = await add_file(managed, "kept.mp4")

    async def silent(path: Path, question: Callable[[], Any]) -> Any:
        raise lanes.StoppedAnswering(path, "share")

    monkeypatch.setattr(lanes, "read", silent)

    assert await deleter.is_there(kept.asset.id) is False


async def test_a_picture_inside_an_archive_is_there_while_its_archive_is(
    deleter: Deleter, managed: Library, content_store: ContentStore, settings: Settings
) -> None:
    member = await add_member(managed, content_store, settings)

    assert await deleter.is_there(member.asset.id) is True
    (managed.path / "shoot.zip").unlink()
    assert await deleter.is_there(member.asset.id) is False
