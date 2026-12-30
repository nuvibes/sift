# SPDX-License-Identifier: AGPL-3.0-or-later
"""A folder deleted with Sift's own Delete: a file of it that has another copy elsewhere stays out
of the sight it was kept from, as it does when the folder goes from the disk by hand."""

from __future__ import annotations

from dataclasses import replace

import pytest

import sift.main  # noqa: F401 (every store a file's end clears registers itself)
from sift.kernel.access import Repository, Viewer
from sift.kernel.config import get_settings
from sift.kernel.content import ContentStore, LibraryStore
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.ingress import Origin, verify_ingress
from sift.slices.delete.service import Deleter
from sift.slices.delete.tests.conftest import CORPUS, Library
from sift.testing.fixtures import hide

_GRANT = (
    "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
    " VALUES (?, ?, ?, ?, ?, 0)"
)


async def _shown(access: Repository, viewer: Viewer, file: str) -> bool:
    loaded = await access.load_viewer(viewer.id)
    assert loaded is not None
    listed = {one.asset.id for one in (await access.visible_assets(loaded, limit=50)).items}
    assert await access.can_view(loaded, file) == (file in listed)
    return file in listed


@pytest.mark.parametrize("held", ["hidden", "restricted"])
async def test_a_file_with_another_copy_stays_held_when_its_folder_is_deleted(
    held: str,
    deleter: Deleter,
    managed: Library,
    admin: Viewer,
    guest: Viewer,
    temp_db: Database,
    access: Repository,
    content_store: ContentStore,
    library_store: LibraryStore,
) -> None:
    outer = await library_store.upsert_folder(managed.root.id, "tide")
    twice = await library_store.upsert_folder(managed.root.id, "tide/twice")
    opened = await library_store.upsert_folder(managed.root.id, "cove")
    file = ""
    for folder, path in ((twice, "tide/twice"), (opened, "cove")):
        (managed.path / path).mkdir(parents=True)
        target = managed.path / path / "clip.mp4"
        target.write_bytes((CORPUS / "accepted.mp4").read_bytes())
        added = await content_store.ingest(
            verify_ingress(target, origin=Origin.SCAN, settings=get_settings()),
            root_id=managed.root.id,
            rel_path=f"{path}/clip.mp4",
            folder_id=folder.id,
        )
        assert file in ("", added.asset.id), "one file, two copies"
        file = added.asset.id
    await temp_db.execute(_GRANT, (new_id(), "root", managed.root.id, guest.id, "share"))
    if held == "hidden":
        await hide(temp_db, "folder", outer.id, admin.id)
        kept_from, still_shown = admin, guest
    else:
        await temp_db.execute(_GRANT, (new_id(), "folder", outer.id, guest.id, "restrict"))
        kept_from, still_shown = guest, admin
    assert not await _shown(access, kept_from, file)
    assert await _shown(access, still_shown, file)

    await deleter.remove_folder(twice.id, actor=replace(admin, show_hidden=True))

    assert await library_store.get_folder(twice.id) is None
    assert (managed.path / "cove" / "clip.mp4").exists()
    assert not await _shown(access, kept_from, file)
    assert await _shown(access, still_shown, file)
