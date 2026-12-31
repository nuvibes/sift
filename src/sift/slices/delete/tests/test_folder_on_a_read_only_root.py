# SPDX-License-Identifier: AGPL-3.0-or-later
"""Deleting a folder in a library Sift may not write in is refused before a file goes."""

from __future__ import annotations

from typing import Any

import pytest

from sift.kernel.access import Role, Viewer
from sift.kernel.db import Database
from sift.slices.delete.refusals import DeleteRefused
from sift.slices.delete.service import Deleter
from sift.slices.delete.tests.conftest import Library
from sift.testing.fixtures import create_user


@pytest.fixture
async def admin(temp_db: Database) -> Viewer:
    return await create_user(temp_db, role=Role.ADMIN)


async def test_a_folder_on_a_read_only_root_is_refused_and_keeps_every_file(
    deleter: Deleter, read_only: Library, add_file: Any, admin: Viewer
) -> None:
    folder = await deleter._library.upsert_folder(read_only.root.id, "clips")
    await add_file(read_only, "clips/one.mp4", folder_id=folder.id)
    before = sorted(read_only.path.rglob("*"))

    with pytest.raises(
        DeleteRefused, match="Sift doesn't have permission to change files in this folder, so"
    ):
        await deleter.remove_folder(folder.id, actor=admin)

    assert sorted(read_only.path.rglob("*")) == before


async def test_an_empty_folder_on_a_read_only_root_is_refused_and_stays(
    deleter: Deleter, read_only: Library, admin: Viewer
) -> None:
    """No file under it to refuse, so the folder's own check is the only one that can."""
    (read_only.path / "empty").mkdir()
    folder = await deleter._library.upsert_folder(read_only.root.id, "empty")

    with pytest.raises(
        DeleteRefused, match="Sift doesn't have permission to change files in this folder, so"
    ):
        await deleter.remove_folder(folder.id, actor=admin)

    assert (read_only.path / "empty").is_dir()
