# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file deleted while a place above it, or something it belonged to, was in a User's Hidden is held
through each of those: shown again, the last of them lets go of it, and put back it holds it again.
A file hidden itself, or whose holder went, stays held whatever is shown."""

from __future__ import annotations

from typing import NamedTuple

import pytest

import sift.main  # noqa: F401 (every component registers its tables on import)
from sift.kernel.access import Role, Viewer, gone_from_hidden
from sift.kernel.access.history_feed import presses_recent
from sift.kernel.content import LibraryStore
from sift.kernel.db import Database
from sift.kernel.ledger import Actor, record_event
from sift.kernel.vocabulary import Subject
from sift.testing.fixtures import create_user, hide

pytestmark = pytest.mark.anyio

FILE = "a-one"
QUAY, TOP, TIDE, POOL, COVE = "r-quay", "f-top", "f-tide", "f-pool", "f-cove"
FOLDERS = ((TOP, None, ""), (TIDE, TOP, "tide"), (POOL, TIDE, "tide/pool"), (COVE, TOP, "cove"))
PLACES = {"folder": TIDE, "root": QUAY}
#: What the file belongs to, one of each kind, and the statements that say so.
BELONGS = {
    "person": ("p-one", "people", "asset_people", "person_id"),
    "tag": ("t-one", "tags", "asset_tags", "tag_id"),
    "collection": ("c-one", "collections", "collection_items", "collection_id"),
    "photo_set": ("s-one", "photo_sets", "photo_set_items", "photo_set_id"),
    "song": ("g-one", "songs", "song_files", "song_id"),
}
THINGS = {**{kind: one[0] for kind, one in BELONGS.items()}, "site": "w-above"}
HOLDERS = {**PLACES, **THINGS}
WAYS = ["file", "copy first", "one write"]
HELD = "SELECT held FROM gone_from_hidden WHERE user_id = ? AND kind = 'asset' AND thing_id = ?"
THROUGH = "SELECT holder_kind FROM gone_held_through WHERE holds = 1 ORDER BY holder_kind"


class Library(NamedTuple):
    db: Database
    admin: Viewer

    async def hide(self, kind: str, *, hidden: bool = True) -> None:
        await hide(self.db, kind, {**HOLDERS, "asset": FILE}[kind], self.admin.id, hidden=hidden)

    async def show(self, kind: str) -> None:
        await self.hide(kind, hidden=False)

    async def go(self, way: str = "file") -> None:
        """The file deleted with its copy, or after it: in the same write or some time later."""
        if way == "copy first":
            await self.db.execute("DELETE FROM asset_locations")
        async with self.db.write() as connection:
            if way == "one write":
                await connection.execute("DELETE FROM asset_locations")
            await connection.execute("DELETE FROM assets WHERE id = ?", (FILE,))

    async def placed(self, folder: str, path: str) -> None:
        await self.db.execute(
            "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
            " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, 'a.jpg', 0, 0)",
            (f"l-{folder}", FILE, QUAY, folder, path),
        )

    async def held(self) -> int | None:
        """What is kept of the file for the User: None where nothing is."""
        row = await self.db.fetch_one(HELD, (self.admin.id, FILE))
        return None if row is None else int(row["held"])


@pytest.fixture
async def library(temp_db: Database, library_store: LibraryStore) -> Library:
    """A file two folders deep that belongs to one thing of each kind."""
    admin = await create_user(temp_db, Role.ADMIN)
    async with temp_db.write() as connection:
        await connection.execute(
            "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'Quay', '/q', 0)",
            (QUAY,),
        )
        for folder, above, path in FOLDERS:
            await connection.execute(
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
                " VALUES (?, ?, ?, ?, ?)",
                (folder, QUAY, above, path, path or "Quay"),
            )
        await connection.execute(
            "INSERT INTO assets (id, identity, media_type, original_filename, added_at)"
            " VALUES (?, 'one', 'image', 'sandbar.jpg', 0)",
            (FILE,),
        )
        for thing, table, _files, _column in BELONGS.values():
            await connection.execute(
                # nosemgrep: sift-no-string-built-sql (names from this test's own constants)
                f"INSERT INTO {table} (id, name, created_at) VALUES (?, 'Quillmere', 0)",  # noqa: S608
                (thing,),
            )
        await connection.execute("INSERT INTO sites (id, name) VALUES ('w-above', 'Quillmere')")
        await connection.execute(
            "INSERT INTO sites (id, name, parent_id) VALUES ('w-one', 'Alderway', 'w-above')"
        )
        await connection.execute(
            "INSERT INTO usernames (id, site_id, name, created_at) VALUES ('u-one', 'w-one', 'tide', 0)"
        )
    library = Library(temp_db, admin)
    await library.placed(POOL, "tide/pool/a.jpg")
    return library


async def _belongs(library: Library, *kinds: str) -> None:
    """The file put in the thing of each of these kinds."""
    for kind in kinds:
        if kind == "site":
            await library.db.execute(
                "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, 'u-one')", (FILE,)
            )
            continue
        thing, _table, files, column = BELONGS[kind]
        await library.db.execute(
            # nosemgrep: sift-no-string-built-sql (names from this test's own constants)
            f"INSERT INTO {files} (asset_id, {column}) VALUES (?, ?)",  # noqa: S608
            (FILE, thing),
        )


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("kind", HOLDERS)
async def test_what_held_a_file_lets_go_of_it_when_shown_and_holds_it_when_put_back(
    library: Library, kind: str, way: str
) -> None:
    await _belongs(library, *THINGS)
    await library.hide(kind)
    await library.go(way)
    assert await library.held() == 1
    for hidden in (False, True, False):
        await library.hide(kind, hidden=hidden)
        assert await library.held() == int(hidden)


@pytest.mark.parametrize("way", WAYS)
async def test_a_file_held_through_several_is_let_go_of_with_the_last(
    library: Library, way: str
) -> None:
    await _belongs(library, *THINGS)
    for kind in HOLDERS:
        await library.hide(kind)
    await library.go(way)
    through = [str(row["holder_kind"]) for row in await library.db.fetch_all(THROUGH)]
    assert through == sorted(HOLDERS)
    for kind in HOLDERS:
        assert await library.held() == 1, kind
        await library.show(kind)
    assert await library.held() == 0


@pytest.mark.parametrize("way", WAYS)
async def test_a_file_hidden_itself_stays_held_whatever_is_shown(
    library: Library, way: str
) -> None:
    await _belongs(library, "tag")
    for kind in ("asset", "folder", "tag"):
        await library.hide(kind)
    await library.go(way)
    for kind in ("folder", "tag"):
        await library.show(kind)
    assert await library.held() == 1


async def test_a_file_shown_while_it_has_no_copy_is_not_held_as_it_is_cleared(
    library: Library,
) -> None:
    """And while it is still on record, nothing says it is one that went."""
    await library.hide("folder")
    await library.db.execute("DELETE FROM asset_locations")
    assert await library.held() == 0
    for hidden in (False, True, False):
        await library.hide("folder", hidden=hidden)
        assert await library.held() == 0
    await library.go()
    assert await library.held() == 0
    await library.hide("folder")
    assert await library.held() == 1


@pytest.mark.parametrize("way", WAYS)
async def test_a_file_found_again_in_another_hidden_folder_is_held_through_that_one(
    library: Library, way: str
) -> None:
    await library.hide("folder")
    await library.db.execute("DELETE FROM asset_locations")
    await library.show("folder")
    await library.placed(COVE, "cove/a.jpg")
    await hide(library.db, "folder", COVE, library.admin.id)
    await library.go(way)
    # What held it before says nothing of it now.
    await library.hide("folder")
    await library.show("folder")
    assert await library.held() == 1
    await hide(library.db, "folder", COVE, library.admin.id, hidden=False)
    assert await library.held() == 0


async def test_a_file_found_again_in_the_open_keeps_the_hide_it_was_given(library: Library) -> None:
    """Its copy in the hidden folder went while the file stayed, so the hide is the file's own: a
    copy found in an open folder does not show it, and it is held as it goes."""
    await library.hide("folder")
    await library.db.execute("DELETE FROM asset_locations")
    await library.placed(COVE, "cove/a.jpg")
    await library.go("copy first")
    assert await library.held() == 1


@pytest.mark.parametrize("goes", ["folder", "library folder", "tag", "the hide of a tag"])
async def test_a_holder_that_goes_was_not_shown_again(library: Library, goes: str) -> None:
    """Nor is a hide taken away with no one showing the thing, as a merge does."""
    kind = {"library folder": "root", "the hide of a tag": "tag"}.get(goes, goes)
    await _belongs(library, "tag")
    await library.hide(kind)
    await library.go()
    await library.db.execute(
        {
            "folder": "DELETE FROM folders WHERE rel_path = 'tide'",
            "library folder": "DELETE FROM library_roots",
            "tag": "DELETE FROM tags",
            "the hide of a tag": "DELETE FROM tag_user_state",
        }[goes]
    )
    assert await library.held() == 1


async def test_a_library_folder_that_goes_takes_what_held_its_files(library: Library) -> None:
    """Its files stay on record, and no hide left to take off held them."""
    await _belongs(library, "tag")
    for kind in ("root", "tag"):
        await library.hide(kind)
    # Whichever of its hide and its copies SQLite comes to first: here the hide.
    await library.db.execute(
        "CREATE TRIGGER hide_first BEFORE DELETE ON asset_locations"
        " BEGIN DELETE FROM root_user_state; END"
    )
    await library.db.execute("DELETE FROM library_roots")
    await library.go()
    await library.show("tag")
    assert await library.held() == 1


async def test_a_file_in_hidden_through_nothing_that_is_there_stays_held(library: Library) -> None:
    """A verdict nothing explains is kept: no show says it is over."""
    await library.db.execute("UPDATE viewer_assets SET concealed = 1")
    await library.go()
    await library.hide("folder")
    await library.show("folder")
    assert await library.held() == 1


async def test_a_file_with_no_copy_to_say_where_it_was_stays_held(library: Library) -> None:
    await _belongs(library, "tag")
    await library.hide("tag")
    await library.db.execute("DROP TRIGGER gone_location_departs")
    await library.db.execute("DELETE FROM asset_locations")
    await library.db.execute(
        "INSERT INTO viewer_assets (user_id, asset_id, concealed) VALUES (?, ?, 1)",
        (library.admin.id, FILE),
    )
    await library.go()
    await library.show("tag")
    assert await library.held() == 1


async def test_a_folder_the_walk_never_reached_holds_its_file_for_good(library: Library) -> None:
    await _belongs(library, "tag")
    await library.db.execute("DELETE FROM folder_ancestry WHERE folder_id = ?", (POOL,))
    await library.hide("tag")
    await library.go()
    await library.show("tag")
    assert await library.held() == 1


async def test_history_names_the_file_again_once_nothing_that_held_it_is_in_hidden(
    library: Library,
) -> None:
    await _belongs(library, "tag")
    for kind in ("folder", "tag"):
        await library.hide(kind)
    async with library.db.write() as connection:
        await connection.execute("DELETE FROM assets WHERE id = ?", (FILE,))
        await record_event(
            connection,
            actor=Actor.user(library.admin.id),
            verb="deleted",
            subject=Subject(kind="asset", id=FILE, name="sandbar.jpg"),
        )

    async def said() -> bool:
        page, total = await presses_recent(library.db, library.admin)
        assert len(page) == total
        return "sandbar.jpg" in repr(page)

    assert not await said()
    await library.show("folder")
    assert not await said()
    await library.show("tag")
    assert await said()


async def test_version_three_writes_the_library_folders_trigger_again(library: Library) -> None:
    """What was kept of a file as an earlier library folder went goes with the next, if it is shown."""
    await library.db.execute("DROP TRIGGER gone_root_departs")
    async with library.db.write() as connection:
        await gone_from_hidden.initialize(connection, 2)
    await library.db.execute(
        "INSERT INTO gone_from_hidden (user_id, kind, thing_id, held) VALUES (?, 'asset', ?, 0)",
        (library.admin.id, FILE),
    )
    await library.db.execute("DELETE FROM library_roots")
    assert await library.held() is None
