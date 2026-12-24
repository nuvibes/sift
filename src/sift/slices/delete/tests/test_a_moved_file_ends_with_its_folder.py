# SPDX-License-Identifier: AGPL-3.0-or-later
"""Deleting a folder ends the files whose last copy it held, wherever they were recorded before."""

from __future__ import annotations

import shutil
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest

from sift.kernel.access import Repository, Role, Viewer
from sift.kernel.content import ContentStore, LibraryStore, Root
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.slices.delete.service import Deleter
from sift.slices.library_roots.tests import conftest, test_moved_files
from sift.slices.library_roots.tests.test_a_move_leaves_no_old_place import (
    leftovers,
    library,
    move,
    places,
    the_file,
)
from sift.slices.library_roots.tests.test_moved_files import NAMES, TAKEN, put
from sift.testing.fixtures import create_user

pytestmark = pytest.mark.integration

__all__ = ["library"]

share = test_moved_files.share
scan = test_moved_files.scan
root = conftest.root
root_path = conftest.root_path

Scan = Callable[..., Awaitable[object]]
NAME = NAMES[0]


@pytest.fixture
async def admin(temp_db: Database) -> Viewer:
    return await create_user(temp_db, role=Role.ADMIN)


async def delete_folder(
    deleter: Deleter, library_store: LibraryStore, root: Root, rel_path: str, admin: Viewer
) -> None:
    folder = await library_store.folder_at(root.id, rel_path)
    assert folder is not None
    await deleter.remove_folder(folder.id, actor=admin)


async def test_deleting_the_last_folder_of_files_moved_twice_leaves_nothing_of_them(
    library: Path,
    scan: Scan,
    deleter: Deleter,
    library_store: LibraryStore,
    root: Root,
    temp_db: Database,
    admin: Viewer,
) -> None:
    asset_id = await the_file(temp_db)
    for was, now in ("ab", "bc"):
        move(library, was, now)
        await scan(now)
        await scan(was)
    await delete_folder(deleter, library_store, root, "c", admin)
    assert not (library / "c").exists()
    assert await places(temp_db) == {}
    assert await temp_db.fetch_all("SELECT id FROM assets WHERE id = ?", (asset_id,)) == []
    assert await temp_db.fetch_all("SELECT id FROM assets WHERE stranded_at IS NOT NULL") == []


async def test_deleting_a_folder_ends_a_file_an_earlier_version_left_places_behind(
    library: Path,
    deleter: Deleter,
    library_store: LibraryStore,
    content_store: ContentStore,
    root: Root,
    temp_db: Database,
    admin: Viewer,
) -> None:
    asset_id = await the_file(temp_db)
    await leftovers(content_store, root, asset_id, "b", "c")
    await delete_folder(deleter, library_store, root, "a", admin)
    assert await content_store.existing_ids([asset_id]) == set()
    said = await temp_db.fetch_all("SELECT id FROM workbench_decisions WHERE verb = 'deleted'")
    assert len(said) == 2, "one line a file that ended"


@pytest.mark.parametrize("other", ["present", "unscanned", "returned", "away", "empty"])
async def test_a_file_that_may_still_be_somewhere_keeps_its_entry(
    other: str,
    library: Path,
    deleter: Deleter,
    library_store: LibraryStore,
    content_store: ContentStore,
    root: Root,
    temp_db: Database,
    admin: Viewer,
    tmp_path: Path,
) -> None:
    """A second copy that is there, one that left and no scan has judged, one back since it was
    marked, a drive unplugged, and a mount point left empty."""
    asset_id = await the_file(temp_db)
    drive = tmp_path / "drive"
    put(drive / NAME)
    second = await library_store.create_root(name="Drive", abs_path=drive)
    far = await content_store.add_location(
        asset_id=asset_id,
        root_id=second.id,
        rel_path=NAME,
        size_bytes=(drive / NAME).stat().st_size,
        mtime=TAKEN,
    )
    put(drive / "stays.jpg", more=b"stays")
    if other == "unscanned":
        (drive / NAME).rename(tmp_path / NAME)
    if other not in ("present", "unscanned"):
        await content_store.mark_missing(far.id)
    if other in ("away", "empty"):
        shutil.rmtree(drive)
    if other == "empty":
        drive.mkdir()
    await leftovers(content_store, root, asset_id, "b")

    await delete_folder(deleter, library_store, root, "a", admin)

    assert await content_store.existing_ids([asset_id]) == {asset_id}
    kept = {one.rel_path for one in await content_store.locations(asset_id)}
    assert kept == {NAME, f"b/{NAME}"}


async def test_removing_the_library_folder_of_a_moved_file_strands_it_as_any_other(
    library: Path,
    scan: Scan,
    library_store: LibraryStore,
    root: Root,
    temp_db: Database,
    access: Repository,
    admin: Viewer,
) -> None:
    """The files are still on disk, so their entries wait for the folder to be added again."""
    asset_id = await the_file(temp_db)
    move(library, "a", "b")
    await scan("b")
    await library_store.delete_root(root.id, actor=Actor.user(admin.id))
    row = await temp_db.fetch_one("SELECT stranded_at FROM assets WHERE id = ?", (asset_id,))
    assert row is not None
    assert row["stranded_at"] is not None
    assert await access.open_asset(admin, asset_id) is None
