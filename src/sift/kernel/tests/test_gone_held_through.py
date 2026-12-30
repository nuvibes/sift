# SPDX-License-Identifier: AGPL-3.0-or-later
"""A folder deleted while a place above it was in a User's Hidden is held through that place: shown
again, it lets go of the folder unless another place above holds it too, and put back it holds it
again. What was hidden itself, or went with what held it, stays held whatever is shown."""

from __future__ import annotations

from typing import NamedTuple

import pytest

import sift.main  # noqa: F401 (every component registers its tables on import)
from sift.kernel.access import Role, Viewer, gone_from_hidden
from sift.kernel.access.history_events import events_recent
from sift.kernel.access.history_feed import presses_recent
from sift.kernel.db import Database
from sift.kernel.ledger import Actor, record_event
from sift.kernel.vocabulary import Subject
from sift.testing.fixtures import create_user, hide

pytestmark = pytest.mark.anyio

ROOT, TOP, TIDE, POOL, REEF, BESIDE = "r", "f-top", "f-tide", "f-pool", "f-reef", "f-cove"
#: Each folder with the one above it and its path.
FOLDERS = (
    (TOP, None, ""),
    (TIDE, TOP, "tide"),
    (POOL, TIDE, "tide/pool"),
    (REEF, POOL, "tide/pool/reef"),
    (BESIDE, TOP, "cove"),
)
PLACED = "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)"
HELD = "SELECT thing_id FROM gone_from_hidden WHERE user_id = ? AND held = 1 ORDER BY thing_id"
#: What a library from before the step has: the table of the holders and what writes it, not there.
BEFORE_THE_STEP = (
    "DROP TABLE gone_held_through",
    "DROP TRIGGER gone_folder_departs",
    "DROP TRIGGER gone_through_folder_hidden",
    "DROP TRIGGER gone_through_folder_turned",
    "DROP TRIGGER gone_through_root_hidden",
    "DROP TRIGGER gone_through_root_turned",
    "UPDATE schema_version SET version = 1 WHERE component = 'gone_from_hidden'",
)


class Library(NamedTuple):
    db: Database
    admin: Viewer
    other: Viewer

    async def hide(self, kind: str, place: str, *, hidden: bool = True) -> None:
        await hide(self.db, kind, place, self.admin.id, hidden=hidden)

    async def show(self, kind: str, place: str) -> None:
        await self.hide(kind, place, hidden=False)

    async def delete(self, folder: str) -> None:
        await self.db.execute("DELETE FROM folders WHERE id = ?", (folder,))

    async def held(self, viewer: Viewer | None = None) -> list[str]:
        """Each folder gone that this User's Hidden holds."""
        rows = await self.db.fetch_all(HELD, ((viewer or self.admin).id,))
        return [str(row["thing_id"]) for row in rows]

    async def holders(self) -> int:
        (row,) = await self.db.fetch_all("SELECT COUNT(*) AS n FROM gone_held_through")
        return int(row["n"])


@pytest.fixture
async def library(temp_db: Database) -> Library:
    """A library folder with a folder three deep in it, and two admins."""
    await temp_db.initialize_schema()
    admin, other = await create_user(temp_db, Role.ADMIN), await create_user(temp_db, Role.ADMIN)
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'Harbor', '/h', 0)",
        (ROOT,),
    )
    for folder, above, path in FOLDERS:
        await temp_db.execute(PLACED, (folder, ROOT, above, path, path or "Harbor"))
    return Library(temp_db, admin, other)


@pytest.mark.parametrize(("kind", "place"), [("folder", TIDE), ("folder", TOP), ("root", ROOT)])
async def test_a_place_shown_again_lets_go_of_the_folders_held_through_it_alone(
    library: Library, kind: str, place: str
) -> None:
    await library.hide(kind, place)
    await library.delete(POOL)
    assert await library.held() == [POOL, REEF]

    await library.show(kind, place)
    assert await library.held() == []
    # Put back, it holds what was under it again.
    await library.hide(kind, place)
    assert await library.held() == [POOL, REEF]


@pytest.mark.parametrize("first", ["folder", "root"])
async def test_a_folder_held_through_two_places_is_let_go_of_with_the_last(
    library: Library, first: str
) -> None:
    places = {"folder": TIDE, "root": ROOT}
    for kind, place in places.items():
        await library.hide(kind, place)
    await library.delete(POOL)

    await library.show(first, places.pop(first))
    assert await library.held() == [POOL, REEF]
    ((kind, place),) = places.items()
    await library.show(kind, place)
    assert await library.held() == []


@pytest.mark.parametrize("hidden_first", [True, False])
async def test_a_place_hidden_after_the_delete_holds_what_was_under_it(
    library: Library, hidden_first: bool
) -> None:
    """The folder was under it, so one above both shown again is not enough."""
    await library.hide("folder", TOP)
    if hidden_first:
        await library.hide("folder", TIDE)
        await library.show("folder", TIDE)
    await library.delete(POOL)
    await library.hide("folder", TIDE)
    await library.show("folder", TOP)
    assert await library.held() == [POOL, REEF]
    await library.show("folder", TIDE)
    assert await library.held() == []


async def test_a_folder_hidden_itself_stays_held_whatever_is_shown_above(library: Library) -> None:
    await library.hide("folder", POOL)
    await library.hide("folder", TIDE)
    await library.hide("root", ROOT)
    await library.delete(POOL)
    assert await library.holders() == 0, "nothing that can be shown says it is out of Hidden"

    await library.show("folder", TIDE)
    await library.show("root", ROOT)
    assert await library.held() == [POOL, REEF]


async def test_one_under_a_hidden_folder_going_with_it_stays_held_and_the_others_do_not(
    library: Library,
) -> None:
    await library.hide("folder", REEF)
    await library.hide("folder", TOP)
    await library.delete(TIDE)
    assert await library.held() == [POOL, REEF, TIDE]
    await library.show("folder", TOP)
    assert await library.held() == [REEF]


@pytest.mark.parametrize("goes", ["folder", "library folder"])
async def test_a_holder_that_is_deleted_was_not_shown_again(library: Library, goes: str) -> None:
    """Its hide goes with it, and nobody took it off."""
    await library.hide("folder", TIDE)
    await library.delete(POOL)
    if goes == "folder":
        await library.delete(TIDE)
    else:
        await library.db.execute("DELETE FROM library_roots WHERE id = ?", (ROOT,))
    assert not await library.db.fetch_all("SELECT 1 FROM folder_user_state")
    assert await library.held() == [POOL, REEF, TIDE]
    # Whatever else above it is hidden and shown.
    if goes == "folder":
        await library.hide("folder", TOP)
        await library.show("folder", TOP)
        assert await library.held() == [POOL, REEF, TIDE]


async def test_one_users_hide_lets_go_of_nothing_in_another_s(library: Library) -> None:
    for viewer in (library.admin, library.other):
        await hide(library.db, "folder", TIDE, viewer.id)
    await library.delete(POOL)
    await library.show("folder", TIDE)
    assert await library.held() == []
    assert await library.held(library.other) == [POOL, REEF]

    await library.db.execute("DELETE FROM users WHERE id = ?", (library.other.id,))
    assert await library.holders() == 2 * 3, "one row a place above, for each folder of one User"


@pytest.mark.parametrize("kind", ["folder", "root"])
async def test_a_folder_beside_the_one_in_hidden_is_not_held_as_it_goes(
    library: Library, kind: str
) -> None:
    """Another folder, or another library folder, says nothing of this one."""
    if kind == "root":
        await library.db.execute(
            "INSERT INTO library_roots (id, name, abs_path, created_at)"
            " VALUES ('r-two', 'Quay', '/q', 0)"
        )
        await library.db.execute(PLACED, ("f-two", "r-two", None, "", "Quay"))
        await library.hide("root", "r-two")
        await library.delete(BESIDE)
        await library.db.execute("DELETE FROM library_roots WHERE id = ?", (ROOT,))
    else:
        await library.hide("folder", TIDE)
        await library.delete(BESIDE)
    assert await library.held() == []
    assert await library.holders() == 0


async def test_one_kept_from_before_the_holders_were_stays_held(library: Library) -> None:
    """The step finds nobody to ask what held it, and keeps on the private side."""
    before = "INSERT INTO gone_from_hidden (user_id, kind, thing_id) VALUES (?, 'folder', ?)"
    for statement in BEFORE_THE_STEP:
        await library.db.execute(statement)
    await library.hide("folder", TIDE)
    await library.db.execute(before, (library.admin.id, "f-before"))

    await library.db.initialize_schema()
    (row,) = await library.db.fetch_all(
        "SELECT version FROM schema_version WHERE component = 'gone_from_hidden'"
    )
    assert int(row["version"]) == gone_from_hidden.VERSION
    await library.delete(POOL)
    assert await library.held() == ["f-before", POOL, REEF]
    await library.show("folder", TIDE)
    assert await library.held() == ["f-before"]


async def test_history_names_a_folder_again_once_nothing_above_it_is_in_hidden(
    library: Library,
) -> None:
    """By its id: its name says nothing of where it was."""
    db = library.db
    async with db.write() as connection:
        await record_event(
            connection,
            actor=Actor.user(library.admin.id),
            verb="edited",
            subject=Subject(kind="folder", id=POOL, name="Quillmere"),
        )

    async def said() -> bool:
        acts = await events_recent(db, library.admin, limit=10)
        page, total = await presses_recent(db, library.admin)
        assert len(acts) == len(page) == total
        return "Quillmere" in repr(page)

    await library.hide("folder", TIDE)
    await library.delete(POOL)
    for shown in (True, False, True):
        await library.hide("folder", TIDE, hidden=not shown)
        assert await said() is shown


@pytest.mark.parametrize(("hidden", "shown"), [("r-two", True), (ROOT, False)])
async def test_a_library_folder_in_hidden_holds_only_the_acts_of_folders_that_were_in_it(
    library: Library, hidden: str, shown: bool
) -> None:
    """A folder gone with its library folder is held by that one's Hidden, and by no other's."""
    db = library.db
    await db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES ('r-two', 'Quay', '/q', 0)"
    )
    await db.execute(PLACED, ("f-two", "r-two", None, "", "Quay"))
    async with db.write() as connection:
        await record_event(
            connection,
            actor=Actor.user(library.admin.id),
            verb="edited",
            subject=Subject(kind="folder", id=BESIDE, name="Quillmere"),
        )
    await library.hide("root", hidden)

    await db.execute("DELETE FROM library_roots WHERE id = ?", (ROOT,))
    assert not await db.fetch_all("SELECT 1 FROM folders WHERE id = ?", (BESIDE,))
    if hidden == ROOT:
        await library.hide("root", "r-two")

    acts = await events_recent(db, library.admin, limit=10)
    page, total = await presses_recent(db, library.admin)
    assert len(acts) == len(page) == total
    assert ("Quillmere" in repr(page)) is shown
