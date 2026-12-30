# SPDX-License-Identifier: AGPL-3.0-or-later
"""Removal never reveals: whichever row goes, by whatever statement, a file that stays on record
stays out of the sight a folder or a library folder kept it from.

Each case deletes with a bare statement, as a writer that calls nothing would."""

from __future__ import annotations

from typing import NamedTuple

import pytest

from sift.kernel.access import Repository, Viewer
from sift.kernel.access.held_follows import Carried, carried
from sift.kernel.access.history import history_of_asset
from sift.kernel.access.viewer import Role
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import create_user, hide
from sift.testing.writes import some_files

pytestmark = pytest.mark.anyio

_GRANT = (
    "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
    " VALUES (?, ?, ?, ?, ?, 0)"
)
_PLACED = (
    "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
    " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, 0, 0)"
)
#: What holds the file: a folder above its copy, the copy's own folder, or its library folder.
HOLDERS = ("above", "inner", "root")
#: What goes: the copy's row, its folder's, the folder above's, or the library folder's.
REMOVALS = {
    "the copy": "DELETE FROM asset_locations WHERE id = :copy",
    "its folder": "DELETE FROM folders WHERE id = :inner",
    "the folder above": "DELETE FROM folders WHERE id = :above",
    "the library folder": "DELETE FROM library_roots WHERE id = :held_root",
}


class Library(NamedTuple):
    db: Database
    access: Repository
    admin: Viewer
    guest: Viewer
    #: The file, with one copy in the held place and one in an open library folder.
    file: str
    places: dict[str, str]

    async def shown(self, viewer: Viewer) -> bool:
        loaded = await self.access.load_viewer(viewer.id)
        assert loaded is not None
        listed = {
            one.asset.id for one in (await self.access.visible_assets(loaded, limit=50)).items
        }
        assert await self.access.can_view(loaded, self.file) == (self.file in listed)
        return self.file in listed


@pytest.fixture
async def library(temp_db: Database, access: Repository) -> Library:
    """Two library folders shared whole with a guest: the file has a copy two folders deep in the
    first and a copy at the top of the second."""
    admin = await create_user(temp_db, Role.ADMIN)
    guest = await create_user(temp_db, Role.GUEST)
    (file,) = await some_files(temp_db, 1)
    held_root, open_root, above, inner, copy = (new_id() for _ in range(5))
    async with temp_db.write() as connection:
        for root, name in ((held_root, "Harbor"), (open_root, "Quay")):
            await connection.execute(
                "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, 0)",
                (root, name, f"/{name}"),
            )
            await connection.execute(_GRANT, (new_id(), "root", root, guest.id, "share"))
        for folder, parent, path in ((above, None, "tide"), (inner, above, "tide/pool")):
            await connection.execute(
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)",
                (folder, held_root, parent, path, path.rpartition("/")[2]),
            )
        await connection.execute(
            _PLACED, (copy, file, held_root, inner, "tide/pool/a.jpg", "a.jpg")
        )
        await connection.execute(_PLACED, (new_id(), file, open_root, None, "a.jpg", "a.jpg"))
    places = {"held_root": held_root, "above": above, "inner": inner, "copy": copy}
    made = Library(temp_db, access, admin, guest, file, places)
    assert await made.shown(admin) and await made.shown(guest)
    return made


@pytest.mark.parametrize("removal", REMOVALS)
@pytest.mark.parametrize("holder", HOLDERS)
@pytest.mark.parametrize("held", ["hidden", "restricted"])
async def test_a_file_that_stays_is_not_shown_by_a_row_going(
    library: Library, held: str, holder: str, removal: str
) -> None:
    kind = "root" if holder == "root" else "folder"
    place = library.places["held_root" if holder == "root" else holder]
    if held == "hidden":
        await hide(library.db, kind, place, library.admin.id)
        kept_from, still_shown = library.admin, library.guest
    else:
        await library.db.execute(_GRANT, (new_id(), kind, place, library.guest.id, "restrict"))
        kept_from, still_shown = library.guest, library.admin
    assert not await library.shown(kept_from)

    asked = {key: value for key, value in library.places.items() if f":{key}" in REMOVALS[removal]}
    await library.db.execute(REMOVALS[removal], asked)

    assert not await library.shown(kept_from), "removal never reveals"
    assert await library.shown(still_shown), "and hides from nobody else"
    # What was given to the file is written down as given, unless its library folder holds it still.
    carried = await library.db.fetch_all("SELECT user_id, held, through FROM held_carried")
    if holder == "root" and removal != "the library folder" and removal != "the copy":
        assert not carried
    else:
        assert [tuple(map(str, row)) for row in carried] == [(kept_from.id, held, place)]


@pytest.mark.parametrize("removal", REMOVALS)
async def test_a_file_nothing_held_is_shown_as_before(library: Library, removal: str) -> None:
    asked = {key: value for key, value in library.places.items() if f":{key}" in REMOVALS[removal]}
    await library.db.execute(REMOVALS[removal], asked)
    assert await library.shown(library.admin) and await library.shown(library.guest)
    assert not await library.db.fetch_all("SELECT 1 FROM held_carried")


async def test_a_file_deleted_whole_goes_without_a_row_left(library: Library) -> None:
    """The copies go with the file: nothing is written for a file that is not staying."""
    await hide(library.db, "folder", library.places["above"], library.admin.id)
    await library.db.execute("DELETE FROM assets WHERE id = ?", (library.file,))
    left = await library.db.fetch_all(
        "SELECT 1 FROM asset_user_state WHERE asset_id = ?", (library.file,)
    )
    assert not left


@pytest.mark.parametrize("held", ["hidden", "restricted"])
async def test_what_sift_kept_names_the_folder_the_file_left(library: Library, held: str) -> None:
    """By the folder's row while that is on record, and by the path kept for the folder after."""
    above = library.places["above"]
    if held == "hidden":
        await hide(library.db, "folder", above, library.admin.id)
        whose = library.admin.id
    else:
        await library.db.execute(_GRANT, (new_id(), "folder", above, library.guest.id, "restrict"))
        whose = library.guest.id
    assert await carried(library.db, library.file) == []

    await library.db.execute(REMOVALS["the copy"], {"copy": library.places["copy"]})
    assert await carried(library.db, library.file) == [
        Carried(whose, held, "folder", above, "tide")
    ]

    await library.db.execute(REMOVALS["the folder above"], {"above": above})
    assert await carried(library.db, library.file) == [Carried(whose, held, "folder", None, "tide")]


async def test_what_sift_kept_names_a_library_folder_that_is_gone(library: Library) -> None:
    root = library.places["held_root"]
    await library.db.execute(_GRANT, (new_id(), "root", root, library.guest.id, "restrict"))
    await library.db.execute(REMOVALS["the library folder"], {"held_root": root})
    assert await carried(library.db, library.file) == [
        Carried(library.guest.id, "restricted", "root", None, "Harbor")
    ]


async def test_history_says_sift_kept_the_file_held_and_not_that_somebody_did(
    library: Library,
) -> None:
    """The hide and the restrict given to the file are nobody's act, and are told as that."""
    await hide(library.db, "folder", library.places["above"], library.admin.id)
    await library.db.execute(
        _GRANT, (new_id(), "folder", library.places["above"], library.guest.id, "restrict")
    )
    await library.db.execute(REMOVALS["its folder"], {"inner": library.places["inner"]})

    admin = await library.access.load_viewer(library.admin.id, show_hidden=True)
    assert admin is not None
    told = repr(await history_of_asset(library.db, library.access, admin, library.file))
    assert "Sift kept " in told
    assert " hidden: the file left a hidden folder" in told
    assert ": the file left a folder kept private" in told
    assert "You hid" not in told
    assert "was kept private from" not in told
