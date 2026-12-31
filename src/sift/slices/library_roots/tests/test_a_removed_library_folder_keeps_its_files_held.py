# SPDX-License-Identifier: AGPL-3.0-or-later
"""A library folder removed, and added again: what kept a file out of somebody's sight still does.

Its folders come back with new rows, so a hide or a restrict that named an old one would be lost,
and the grants must not go while the files they kept from a guest can still be opened."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Literal, NamedTuple

import pytest

from sift.kernel.access import Repository, Viewer
from sift.kernel.access.held_follows import follow_again, still_hidden_through
from sift.kernel.access.viewer import Role
from sift.kernel.content import LibraryStore, Root
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor
from sift.kernel.library_write import forget_folder
from sift.slices.library_roots.service import LibraryService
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


_TIDE_NOW = "SELECT id FROM folders WHERE rel_path = 'tide'"
#: A person showing the place again, as the write itself.
_SHOWN = {
    "folder": "UPDATE folder_user_state SET hidden = 0 WHERE folder_id = ? AND user_id = ?",
    "root": "UPDATE root_user_state SET hidden = 0 WHERE root_id = ? AND user_id = ?",
}


class Library(NamedTuple):
    db: Database
    access: Repository
    store: LibraryStore
    service: LibraryService
    admin: Viewer
    guest: Viewer
    root: Root
    #: A file in the folder `tide` and one in `cove`.
    tide: str
    cove: str

    async def place(self, root: Root) -> dict[str, str]:
        """Each file in its folder, as a scan finds them; the folders by name."""
        folders = {}
        for name, file in (("tide", self.tide), ("cove", self.cove)):
            folder = await self.store.upsert_folder(root.id, name)
            folders[name] = folder.id
            await self.db.execute(
                _PLACED, (new_id(), file, root.id, folder.id, f"{name}/a.jpg", "a.jpg")
            )
        return folders

    async def shown(self, viewer: Viewer) -> set[str]:
        loaded = await self.access.load_viewer(viewer.id)
        assert loaded is not None
        page = await self.access.visible_assets(loaded, limit=50)
        listed = {one.asset.id for one in page.items}
        for one in (self.tide, self.cove):
            assert await self.access.can_view(loaded, one) == (one in listed)
        return listed

    async def removed_and_added_again(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Removed through the service, looking at what the guest is shown as the rows go."""
        before = await self.shown(self.guest)
        seen: list[set[str]] = []
        real = self.store.delete_root

        async def looked(root_id: str, *, actor: Actor) -> bool:
            seen.append(await self.shown(self.guest))
            return await real(root_id, actor=actor)

        monkeypatch.setattr(self.store, "delete_root", looked)
        assert await self.service.remove_root(self.root.id, actor=Actor.user(self.admin.id))
        assert seen == [before], "nothing more is shown while it is being removed"
        assert await self.shown(self.guest) == await self.shown(self.admin) == set()
        left = await self.db.fetch_all(
            "SELECT 1 FROM acl_grants WHERE object_type IN ('folder', 'root')"
        )
        assert not left
        again = await self.store.create_root(name="Coast", abs_path=Path(self.root.abs_path))
        await self.place(again)
        await self.db.execute(_GRANT, (new_id(), "root", again.id, self.guest.id, "share"))


@pytest.fixture
async def library(
    temp_db: Database,
    access: Repository,
    library_store: LibraryStore,
    service: LibraryService,
    root: Root,
) -> tuple[Library, dict[str, str]]:
    admin = await create_user(temp_db, Role.ADMIN)
    guest = await create_user(temp_db, Role.GUEST)
    tide, cove = await some_files(temp_db, 2)
    made = Library(temp_db, access, library_store, service, admin, guest, root, tide, cove)
    folders = await made.place(root)
    await temp_db.execute(_GRANT, (new_id(), "root", root.id, guest.id, "share"))
    assert await made.shown(admin) == await made.shown(guest) == {tide, cove}
    return made, folders


async def test_a_guest_is_kept_from_a_folders_files_through_its_removal_and_return(
    library: tuple[Library, dict[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    made, folders = library
    await made.db.execute(_GRANT, (new_id(), "folder", folders["tide"], made.guest.id, "restrict"))
    assert await made.shown(made.guest) == {made.cove}

    await made.removed_and_added_again(monkeypatch)

    assert await made.shown(made.guest) == {made.cove}
    assert await made.shown(made.admin) == {made.tide, made.cove}


@pytest.mark.parametrize("hidden", ["folder", "root"])
async def test_an_admins_hidden_keeps_a_folders_files_through_its_removal_and_return(
    library: tuple[Library, dict[str, str]], monkeypatch: pytest.MonkeyPatch, hidden: str
) -> None:
    made, folders = library
    place = folders["tide"] if hidden == "folder" else made.root.id
    await hide(made.db, hidden, place, made.admin.id)
    kept = {made.cove} if hidden == "folder" else set()
    assert await made.shown(made.admin) == kept

    await made.removed_and_added_again(monkeypatch)

    assert await made.shown(made.admin) == kept
    assert await made.shown(made.guest) == {made.tide, made.cove}


@pytest.mark.parametrize("hidden", ["folder", "root"])
async def test_a_place_shown_again_shows_its_files_that_stand_under_it_again(
    library: tuple[Library, dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
    hidden: Literal["folder", "root"],
) -> None:
    """Removed and added again, the place is hidden still and each file has a hide of its own.
    Showing the place shows the files that are under it again; one that is elsewhere stays."""
    made, folders = library
    await hide(
        made.db, hidden, folders["tide"] if hidden == "folder" else made.root.id, made.admin.id
    )
    await made.removed_and_added_again(monkeypatch)
    read = _TIDE_NOW if hidden == "folder" else "SELECT id FROM library_roots"
    now = await made.db.fetch_one(read)
    assert now is not None
    # One more file that the folder held, now in the folder beside it.
    left_it: list[str] = []
    if hidden == "folder":
        left_it = await some_files(made.db, 1)
        cove = await made.db.fetch_one("SELECT id, root_id FROM folders WHERE rel_path = 'cove'")
        assert cove is not None
        await made.db.execute(
            _PLACED, (new_id(), left_it[0], cove["root_id"], cove["id"], "cove/b.jpg", "b.jpg")
        )
        await made.db.execute(
            "INSERT INTO asset_user_state (asset_id, user_id, hidden, hidden_at, updated_at)"
            " VALUES (?, ?, 1, 0, 0)",
            (left_it[0], made.admin.id),
        )
        await made.db.execute(
            "INSERT INTO held_carried (user_id, asset_id, held, at, through)"
            " VALUES (?, ?, 'hidden', 0, ?)",
            (made.admin.id, left_it[0], now["id"]),
        )
    await made.db.execute(_SHOWN[hidden], (now["id"], made.admin.id))
    assert await made.shown(made.admin) == ({made.cove} if hidden == "folder" else set())

    back = await follow_again(made.db, made.admin.id, hidden, now["id"], "hidden")

    files = {made.tide} if hidden == "folder" else {made.tide, made.cove}
    assert back == len(files)
    assert await made.shown(made.admin) == {made.tide, made.cove}
    left = await made.db.fetch_all("SELECT asset_id FROM held_carried")
    assert [one["asset_id"] for one in left] == left_it
    viewer = await made.access.load_viewer(made.admin.id)
    assert viewer is not None
    opened = replace(viewer, show_hidden=True)
    assert await still_hidden_through(made.db, opened, now["id"]) == len(left_it)


async def test_a_restrict_lifted_from_a_folder_added_again_lets_the_guest_see_its_files(
    library: tuple[Library, dict[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    made, folders = library
    await made.db.execute(_GRANT, (new_id(), "folder", folders["tide"], made.guest.id, "restrict"))
    await made.removed_and_added_again(monkeypatch)
    now = await made.db.fetch_one(_TIDE_NOW)
    assert now is not None
    await made.db.execute(
        "DELETE FROM acl_grants WHERE object_type = 'folder' AND object_id = ?", (now["id"],)
    )
    assert await made.shown(made.guest) == {made.cove}

    assert await follow_again(made.db, made.guest.id, "folder", now["id"], "restricted") == 1

    assert await made.shown(made.guest) == {made.tide, made.cove}
    assert not await made.db.fetch_all("SELECT 1 FROM held_carried")


@pytest.mark.parametrize("hidden", ["folder", "root"])
async def test_what_left_a_hidden_place_is_counted_by_the_place_added_again(
    library: tuple[Library, dict[str, str]], monkeypatch: pytest.MonkeyPatch, hidden: str
) -> None:
    """The files a hidden folder or library folder left are its own to count when it is shown
    again, and the row made again at its place is the one a person shows."""
    made, folders = library
    was = folders["tide"] if hidden == "folder" else made.root.id
    await hide(made.db, hidden, was, made.admin.id)

    await made.removed_and_added_again(monkeypatch)

    read = _TIDE_NOW if hidden == "folder" else "SELECT id FROM library_roots"
    now = await made.db.fetch_one(read)
    assert now is not None and now["id"] != was
    through = await made.db.fetch_all(
        "SELECT asset_id, through FROM held_carried WHERE user_id = ? AND held = 'hidden'",
        (made.admin.id,),
    )
    files = {made.tide} if hidden == "folder" else {made.tide, made.cove}
    assert {(one["asset_id"], one["through"]) for one in through} == {
        (file, now["id"]) for file in files
    }


async def test_a_grant_left_naming_a_place_that_is_gone_goes_at_the_next_start(
    library: tuple[Library, dict[str, str]],
) -> None:
    """A removal that stopped after the rows went left its grants: nothing reads one."""
    made, _folders = library
    for kind in ("folder", "root"):
        await made.db.execute(_GRANT, (new_id(), kind, new_id(), made.guest.id, "restrict"))

    await made.db.initialize_schema()

    rows = await made.db.fetch_all(
        "SELECT object_id FROM acl_grants WHERE object_type IN ('folder', 'root')"
    )
    assert [str(row["object_id"]) for row in rows] == [made.root.id]


@pytest.mark.parametrize("held", ["hidden", "restricted"])
@pytest.mark.parametrize("on", ["folder", "root"])
async def test_a_folder_added_again_holds_what_is_put_in_it_afterwards(
    library: tuple[Library, dict[str, str]], monkeypatch: pytest.MonkeyPatch, held: str, on: str
) -> None:
    """The folder's own hide and restrict are kept by its path: a file put in the folder that is
    there again, which was never in the first, is out of the same sight."""
    made, folders = library
    place = folders["tide"] if on == "folder" else made.root.id
    if held == "hidden":
        await hide(made.db, on, place, made.admin.id)
        kept_from = made.admin
    else:
        await made.db.execute(_GRANT, (new_id(), on, place, made.guest.id, "restrict"))
        kept_from = made.guest

    await made.removed_and_added_again(monkeypatch)

    (later,) = await some_files(made.db, 1)
    again = await made.db.fetch_one("SELECT id, root_id FROM folders WHERE rel_path = 'tide'")
    assert again is not None and str(again["id"]) != folders["tide"]
    await made.db.execute(
        _PLACED,
        (new_id(), later, str(again["root_id"]), str(again["id"]), "tide/later.jpg", "l.jpg"),
    )
    loaded = await made.access.load_viewer(kept_from.id)
    assert loaded is not None
    assert not await made.access.can_view(loaded, later)
    assert not await made.db.fetch_all("SELECT 1 FROM held_paths"), "taken back, and kept no more"


async def test_a_folder_gone_from_the_disk_and_back_is_hidden_again(
    library: tuple[Library, dict[str, str]],
) -> None:
    made, folders = library
    await hide(made.db, "folder", folders["cove"], made.admin.id)
    assert await forget_folder(made.store, made.access, folders["cove"])
    back = await made.store.upsert_folder(made.root.id, "cove")
    assert back.id != folders["cove"]
    state = await made.db.fetch_all(
        "SELECT hidden FROM folder_user_state WHERE folder_id = ? AND user_id = ?",
        (back.id, made.admin.id),
    )
    assert [int(row["hidden"]) for row in state] == [1]
