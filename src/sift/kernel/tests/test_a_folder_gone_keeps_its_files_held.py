# SPDX-License-Identifier: AGPL-3.0-or-later
"""A folder's row goes while its files stay on record: whatever kept them out of sight still does.

A scan forgets a folder that is gone from the disk and keeps its files' rows, so a hide or a
restrict that reached them through the folder has to outlive it."""

from __future__ import annotations

from typing import NamedTuple

import pytest

from sift.kernel.access import Repository, Viewer
from sift.kernel.access.constraints import NO_FILTER
from sift.kernel.access.viewer import Role
from sift.kernel.content.library import LibraryStore
from sift.kernel.db import Database
from sift.kernel.db_writer import PRESS_FIRST_PAGE
from sift.kernel.ids import new_id
from sift.kernel.library_write import forget_folder
from sift.testing.fixtures import create_user, hide
from sift.testing.writes import Writes, count_of, some_files

pytestmark = pytest.mark.anyio

ROOT, TOP, ABOVE, INNER, BESIDE = (new_id() for _ in range(5))
NAMED = {"above": ABOVE, "inner": INNER}
FOLDERS = (
    (TOP, None, ""),
    (ABOVE, TOP, "tide"),
    (INNER, ABOVE, "tide/pool"),
    (BESIDE, TOP, "cove"),
)
_GRANT = (
    "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
    " VALUES (?, ?, ?, ?, ?, 0)"
)
_PLACED = (
    "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
    " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, 0, 0)"
)


class Library(NamedTuple):
    db: Database
    access: Repository
    store: LibraryStore
    admin: Viewer
    guest: Viewer
    #: A file in the inner folder, one with a second copy beside it, and one beside it alone.
    inner: str
    both: str
    beside: str

    async def shown(self, viewer: Viewer) -> set[str]:
        """What a wall lists, checked against what opens and what the total says."""
        loaded = await self.access.load_viewer(viewer.id)
        assert loaded is not None
        page = await self.access.visible_assets(loaded, limit=50)
        listed = {one.asset.id for one in page.items}
        assert page.total == len(listed) == await self.access.count_visible(loaded, NO_FILTER)
        for one in (self.inner, self.both, self.beside):
            assert await self.access.can_view(loaded, one) == (one in listed)
        return listed

    async def scan_finds_it_gone(self, folder: str) -> None:
        assert await forget_folder(self.store, self.access, folder)
        row = await self.db.fetch_one(
            "SELECT folder_id FROM asset_locations WHERE asset_id = ? AND rel_path LIKE 'tide/%'",
            (self.inner,),
        )
        assert row is not None, "the file's copy stays on record"


@pytest.fixture
async def library(temp_db: Database, access: Repository, library_store: LibraryStore) -> Library:
    """A library folder with a folder two deep and one beside it, a file in each, shared whole
    with a guest."""
    admin = await create_user(temp_db, Role.ADMIN)
    guest = await create_user(temp_db, Role.GUEST)
    inner, both, beside = await some_files(temp_db, 3)
    async with temp_db.write() as connection:
        await connection.execute(
            "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'Harbor', '/h', 0)",
            (ROOT,),
        )
        for folder, above, path in FOLDERS:
            await connection.execute(
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)",
                (folder, ROOT, above, path, path.rpartition("/")[2] or "Harbor"),
            )
        for file, folder, path in (
            (inner, INNER, "tide/pool/a.jpg"),
            (both, INNER, "tide/pool/b.jpg"),
            (both, BESIDE, "cove/b.jpg"),
            (beside, BESIDE, "cove/c.jpg"),
        ):
            await connection.execute(
                _PLACED, (new_id(), file, ROOT, folder, path, path.rpartition("/")[2])
            )
        await connection.execute(_GRANT, (new_id(), "root", ROOT, guest.id, "share"))
    made = Library(temp_db, access, library_store, admin, guest, inner, both, beside)
    assert await made.shown(admin) == await made.shown(guest) == {inner, both, beside}
    return made


@pytest.mark.parametrize("hidden", ["above", "inner"])
async def test_files_hidden_through_a_folder_stay_hidden_when_a_folder_row_goes(
    library: Library, hidden: str
) -> None:
    """Hidden through the folder above, or through the one that goes: a locked Hidden keeps them."""
    await hide(library.db, "folder", NAMED[hidden], library.admin.id)
    assert await library.shown(library.admin) == {library.beside}

    await library.scan_finds_it_gone(INNER)

    assert await library.shown(library.admin) == {library.beside}
    assert await library.shown(library.guest) == {library.inner, library.both, library.beside}


@pytest.mark.parametrize("restricted", ["above", "inner"])
async def test_files_a_guest_is_kept_from_through_a_folder_stay_kept_when_a_folder_row_goes(
    library: Library, restricted: str
) -> None:
    await library.db.execute(
        _GRANT, (new_id(), "folder", NAMED[restricted], library.guest.id, "restrict")
    )
    assert await library.shown(library.guest) == {library.beside}

    await library.scan_finds_it_gone(INNER)

    assert await library.shown(library.guest) == {library.beside}
    assert await library.shown(library.admin) == {library.inner, library.both, library.beside}


async def test_files_nothing_held_are_shown_as_before_when_their_folder_row_goes(
    library: Library,
) -> None:
    """Nobody's Hidden gains a file because a folder went."""
    await library.scan_finds_it_gone(INNER)
    everything = {library.inner, library.both, library.beside}
    assert await library.shown(library.admin) == await library.shown(library.guest) == everything


async def test_many_files_are_given_what_held_them_a_page_a_write(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    """More files than one page takes: each page is a write of its own, and none is left out."""
    more = await some_files(library.db, 3 * PRESS_FIRST_PAGE)
    async with library.db.write() as connection:
        for at, file in enumerate(more):
            await connection.execute(
                _PLACED, (new_id(), file, ROOT, INNER, f"tide/pool/m{at}.jpg", f"m{at}.jpg")
            )
    await hide(library.db, "folder", ABOVE, library.admin.id)
    await library.db.execute(_GRANT, (new_id(), "folder", ABOVE, library.guest.id, "restrict"))
    writes = Writes(library.db, monkeypatch)

    await library.access.keep_what_folders_held([INNER])

    assert writes.opened > 2
    held = "SELECT COUNT(*) AS n FROM asset_user_state WHERE user_id = ? AND hidden = 1"
    kept = "SELECT COUNT(*) AS n FROM acl_grants WHERE object_type = 'item' AND effect = 'restrict'"
    assert await count_of(library.db, held, (library.admin.id,)) == len(more) + 2
    assert await count_of(library.db, kept) == len(more) + 2
    await library.scan_finds_it_gone(INNER)
    assert await library.shown(library.admin) == await library.shown(library.guest)
    assert await library.shown(library.guest) == {library.beside}
