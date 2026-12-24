# SPDX-License-Identifier: AGPL-3.0-or-later
"""A person, tag, Collection, Site, Photo Set, song, folder or library folder no longer there takes
its place in Hidden with it, so whose Hidden held it is kept as it goes: while theirs is locked no
line of History names it to them, and every other reader keeps each line. App History counts the
lines it shows."""

from __future__ import annotations

from dataclasses import replace
from typing import NamedTuple

import pytest

import sift.slices.insights.schema
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Repository, Role, Viewer, gone_from_hidden
from sift.kernel.access.history_events import events_of_entity, events_recent
from sift.kernel.access.history_feed import presses_recent
from sift.kernel.access.history_held import withheld
from sift.kernel.access.history_person import history_of_person
from sift.kernel.access.merged import follow
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor, Object, record_event, record_press
from sift.kernel.vocabulary import Subject, SubjectKind
from sift.testing.fixtures import create_user
from sift.testing.library import hidden_row
from sift.testing.steps import Counted

pytestmark = pytest.mark.anyio

PIN = "UPDATE users SET pin_hash = 'x' WHERE id = ?"
GONE = "Quillmere"
ROOT = "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, 0)"
FOLDER = "INSERT INTO folders (id, root_id, rel_path, name) VALUES (?, ?, ?, ?)"
CREATED = {
    "person": "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)",
    "tag": "INSERT INTO tags (id, name, created_at) VALUES (?, ?, 0)",
    "collection": "INSERT INTO collections (id, name, created_at) VALUES (?, ?, 0)",
    "site": "INSERT INTO sites (id, name) VALUES (?, ?)",
    "photo_set": "INSERT INTO photo_sets (id, name, created_at) VALUES (?, ?, 0)",
    "song": "INSERT INTO songs (id, name, created_at) VALUES (?, ?, 0)",
}
TABLES = {
    "person": "people",
    "tag": "tags",
    "collection": "collections",
    "site": "sites",
    "photo_set": "photo_sets",
    "song": "songs",
    "folder": "folders",
}
KINDS = [*TABLES, "library folder"]
#: The kinds a write can take the files off first.
THINGS = [kind for kind in TABLES if kind != "folder"]
DELETED = {kind: f"DELETE FROM {TABLES[kind]} WHERE id = ?" for kind in THINGS}  # noqa: S608
SWEPT = {
    kind: f"DELETE FROM {kind}_user_state WHERE {kind}_id = ?"  # noqa: S608
    for kind in THINGS
}
SHOWN = {
    kind: f"UPDATE {kind}_user_state SET hidden = 0 WHERE {kind}_id = ?"  # noqa: S608
    for kind in THINGS
}
COUNTED = (
    "INSERT INTO viewer_entity_counts (user_id, kind, object_id, permitted, concealed)"
    " VALUES (?, ?, ?, ?, ?)"
)
NOT_KNOWN = (
    "INSERT INTO gone_from_hidden (user_id, kind, thing_id, known, held)"
    " SELECT id, ?, ?, 0, pin_hash IS NOT NULL FROM users"
)


class Library(NamedTuple):
    db: Database
    access: Repository
    admin: Viewer
    guest: Viewer
    file: str
    person: str
    root: str


@pytest.fixture
async def library(temp_db: Database, access: Repository) -> Library:
    """A file, a person who stays, and a library folder, seen by an admin with a PIN and a guest."""
    admin, guest = await create_user(temp_db, Role.ADMIN), await create_user(temp_db, Role.GUEST)
    await temp_db.execute(PIN, (admin.id,))
    file, person, root = new_id(), new_id(), new_id()
    await temp_db.execute(ROOT, (root, "Harbor", "/harbor"))
    await temp_db.execute(CREATED["person"], (person, "Neve Alder"))
    await temp_db.execute(
        "INSERT INTO assets (id, identity, media_type, original_filename, added_at)"
        " VALUES (?, 'one', 'image', 'lighthouse.jpg', 0)",
        (file,),
    )
    for user in (admin, guest):
        await temp_db.execute(
            "INSERT OR REPLACE INTO viewer_assets (user_id, asset_id, concealed) VALUES (?, ?, 0)",
            (user.id, file),
        )
    return Library(temp_db, access, admin, guest, file, person, root)


async def _created(library: Library, kind: str) -> tuple[str, SubjectKind]:
    """One thing of this kind; its id, and the kind an act names it by."""
    db, key = library.db, new_id()
    if kind == "library folder":
        await db.execute(ROOT, (key, GONE, "/gone"))
        return key, "folder"
    if kind == "folder":
        await db.execute(FOLDER, (key, library.root, GONE, GONE))
    else:
        await db.execute(CREATED[kind], (key, GONE))
    return key, kind  # type: ignore[return-value]


async def _kept(library: Library, kind: str, thing: str) -> list[tuple[str, int, int]]:
    """What is written down of it: each User, `known` and `held`."""
    rows = await library.db.fetch_all(
        "SELECT user_id, known, held FROM gone_from_hidden WHERE kind = ? AND thing_id = ?",
        (kind, thing),
    )
    return [(str(row["user_id"]), int(row["known"]), int(row["held"])) for row in rows]


async def _hidden_then_deleted(library: Library, kind: str) -> tuple[str, SubjectKind]:
    return await _named_then_deleted(library, kind, hidden=True)


async def _named_then_deleted(
    library: Library, kind: str, *, hidden: bool
) -> tuple[str, SubjectKind]:
    """A thing named by acts of every shape, in the admin's Hidden or not, then deleted with its
    own line."""
    db, by = library.db, Actor.user(library.admin.id)
    key, said_as = await _created(library, kind)
    if hidden and kind == "library folder":
        await db.execute(
            "INSERT INTO root_user_state (root_id, user_id, hidden, hidden_at, updated_at)"
            " VALUES (?, ?, 1, 0, 0)",
            (key, library.admin.id),
        )
    elif hidden:
        await db.execute(*hidden_row(kind, key, library.admin.id))
    this = Subject(kind=said_as, id=key, name=GONE)
    thing = Object(kind=said_as, id=key, name=GONE)
    who = Subject(kind="person", id=library.person, name="Neve Alder")
    async with db.write() as connection:
        await record_event(connection, actor=by, verb="hidden", subject=this)
        await record_event(connection, actor=by, verb="edited", subject=[this, who])
        await record_event(connection, actor=by, verb="filed", subject=who, object=thing)
        await record_press(connection, actor=by, verb="linked", files=[library.file], object=thing)
        table = "library_roots" if kind == "library folder" else TABLES[kind]
        # nosemgrep: sift-no-string-built-sql (a table name off this test's own list)
        await connection.execute(f"DELETE FROM {table} WHERE id = ?", (key,))  # noqa: S608
        await record_event(connection, actor=by, verb="deleted", subject=this)
        # An act that names nothing gone.
        await record_event(connection, actor=by, verb="edited", subject=who)
    return key, said_as


async def _said(library: Library, viewer: Viewer) -> tuple[str, int]:
    """What App History, a person's History and a person's acts say, and how many lines the first
    of them counts."""
    db = library.db
    acts = await events_recent(db, viewer, limit=100)
    page, total = await presses_recent(db, viewer)
    if viewer.is_admin:
        assert len(page) == total, "the count is of the lines shown"
    said = [acts, page, await events_of_entity(db, viewer, "person", library.person)]
    said += [await history_of_person(db, viewer, library.person, access=library.access)]
    return repr(said), total


@pytest.mark.parametrize("kind", KINDS)
async def test_a_gone_thing_that_was_in_hidden_is_named_with_hidden_open_alone(
    library: Library, kind: str
) -> None:
    key, said_as = await _hidden_then_deleted(library, kind)

    shut, lines = await _said(library, library.admin)
    assert GONE not in shut and key not in shut
    assert lines == 1, "the act that names nothing gone is still told"
    assert await events_of_entity(library.db, library.admin, said_as, key) == []

    opened, lines = await _said(library, replace(library.admin, show_hidden=True))
    assert GONE in opened and lines == 6


@pytest.mark.parametrize("kind", KINDS)
async def test_a_gone_thing_that_was_not_in_the_readers_hidden_is_named(
    library: Library, kind: str
) -> None:
    """The admin who deletes what they never hid keeps every line of it, and so does a guest with
    a PIN of what another User hid."""
    await _named_then_deleted(library, kind, hidden=False)
    said, lines = await _said(library, library.admin)
    assert GONE in said and lines == 6

    await library.db.execute(PIN, (library.guest.id,))
    await _hidden_then_deleted(library, kind)
    assert GONE in (await _said(library, library.guest))[0]


@pytest.mark.parametrize("kind", THINGS)
async def test_a_thing_every_file_of_which_was_in_hidden_is_held_as_it_goes(
    library: Library, kind: str
) -> None:
    """Though the thing itself was never hidden, as for one that is there."""
    key, said_as = await _created(library, kind)
    await library.db.execute(COUNTED, (library.admin.id, kind, key, 1, 1))
    await library.db.execute(DELETED[kind], (key,))
    assert await _kept(library, said_as, key) == [(library.admin.id, 1, 1)]


@pytest.mark.parametrize("kind", KINDS)
async def test_what_went_before_it_was_kept_is_held_from_a_pin_until_those_rows_go(
    library: Library, kind: str
) -> None:
    """One statement tells of all of it, and what is hidden from then on is held as before."""
    key, said_as = await _named_then_deleted(library, kind, hidden=False)
    await library.db.execute(NOT_KNOWN, (said_as, key))
    shut, lines = await _said(library, library.admin)
    assert GONE not in shut and lines == 1
    assert GONE in (await _said(library, library.guest))[0], "with no PIN nothing was hidden"
    await library.db.execute(PIN, (library.guest.id,))
    assert GONE not in (await _said(library, library.guest))[0], "one set since may be a second"

    await library.db.execute("DELETE FROM gone_from_hidden WHERE known = 0")
    said, lines = await _said(library, library.admin)
    assert GONE in said and lines == 6
    later, _ = await _hidden_then_deleted(library, kind)
    assert later not in (await _said(library, library.admin))[0]


async def test_a_reader_with_a_hide_and_no_pin_is_held_from_it_as_for_a_thing_that_is_there(
    library: Library,
) -> None:
    """A copy put back can leave a User hides and no PIN."""
    await _hidden_then_deleted(library, "tag")
    await library.db.execute("UPDATE users SET pin_hash = NULL WHERE id = ?", (library.admin.id,))
    assert GONE not in (await _said(library, library.admin))[0]


async def test_what_is_held_follows_the_delete_and_what_is_not_known_the_pin_too(
    library: Library,
) -> None:
    """A row known holds from the delete on, whatever becomes of the PIN: the hide was there. A row
    not known holds from the delete on, and only while there is a PIN."""
    db, user = library.db, library.guest.id
    known, unknown, asset = new_id(), new_id(), library.file
    no_pin = "UPDATE users SET pin_hash = NULL WHERE id = ?"
    another = "UPDATE users SET pin_hash = 'y' WHERE id = ?"
    await db.execute(CREATED["tag"], (known, GONE))
    await db.execute(*hidden_row("tag", known, user))

    async def held() -> tuple[int, int, int]:
        rows = await db.fetch_all(
            "SELECT thing_id, held FROM gone_from_hidden WHERE user_id = ?", (user,)
        )
        by = {str(row["thing_id"]): int(row["held"]) for row in rows}
        return by[known], by[unknown], by[asset]

    async with db.write() as connection:
        await gone_from_hidden.keep(connection, "tag", known)
    # As the fill writes them for a User with no PIN: a thing that has gone, and a file on record
    # with no place on a disk.
    not_known = (
        "INSERT INTO gone_from_hidden (user_id, kind, thing_id, known, held) VALUES (?, ?, ?, 0, 0)"
    )
    await db.execute(not_known, (user, "tag", unknown))
    await db.execute(not_known, (user, "asset", asset))
    assert await held() == (0, 0, 0), "the thing stays, and there is no PIN"
    await db.execute(DELETED["tag"], (known,))
    assert await held() == (1, 0, 0), "the one known has gone"
    await db.execute("DELETE FROM viewer_assets WHERE asset_id = ?", (asset,))
    await db.execute("DELETE FROM assets WHERE id = ?", (asset,))
    assert await held() == (1, 0, 0), "one not known goes, and there is no PIN"
    for write, now in ((PIN, 1), (another, 1), (no_pin, 0), (PIN, 1)):
        await db.execute(write, (user,))
        assert await held() == (1, now, now)


async def test_a_file_not_known_of_that_goes_is_held_from_a_pin(library: Library) -> None:
    db, user = library.db, library.admin.id
    await db.execute("DELETE FROM viewer_assets WHERE asset_id = ?", (library.file,))
    await db.execute(
        "INSERT INTO gone_from_hidden (user_id, kind, thing_id, known, held)"
        " VALUES (?, 'asset', ?, 0, 0)",
        (user, library.file),
    )
    await db.execute("DELETE FROM assets WHERE id = ?", (library.file,))
    assert await _kept(library, "asset", library.file) == [(user, 0, 1)]


async def _kept_before_its_files_came_off(library: Library, kind: str) -> str:
    """A thing in the admin's Hidden, asked of before a write takes its files."""
    key, _ = await _created(library, kind)
    await library.db.execute(*hidden_row(kind, key, library.admin.id))
    async with library.db.write() as connection:
        await gone_from_hidden.keep(connection, kind, key)
    return key


@pytest.mark.parametrize("kind", THINGS)
async def test_what_is_kept_before_the_files_come_off_holds_nothing_until_the_thing_goes(
    library: Library, kind: str
) -> None:
    key = await _kept_before_its_files_came_off(library, kind)
    assert await _kept(library, kind, key) == [(library.admin.id, 1, 0)]
    # A merge sweeps the hide itself before the thing goes.
    await library.db.execute(SWEPT[kind], (key,))
    await library.db.execute(DELETED[kind], (key,))
    assert await _kept(library, kind, key) == [(library.admin.id, 1, 1)]


@pytest.mark.parametrize("kind", THINGS)
async def test_a_thing_taken_out_of_hidden_before_it_goes_is_not_held(
    library: Library, kind: str
) -> None:
    key = await _kept_before_its_files_came_off(library, kind)
    await library.db.execute(SHOWN[kind], (key,))
    await library.db.execute(DELETED[kind], (key,))
    assert await _kept(library, kind, key) == []


@pytest.mark.parametrize("kind", THINGS)
async def test_a_thing_a_file_of_which_is_seen_again_before_it_goes_is_not_held(
    library: Library, kind: str
) -> None:
    key = await _kept_before_its_files_came_off(library, kind)
    await library.db.execute(SWEPT[kind], (key,))
    await library.db.execute(COUNTED, (library.admin.id, kind, key, 2, 1))
    await library.db.execute(DELETED[kind], (key,))
    assert await _kept(library, kind, key) == []


@pytest.mark.parametrize("kind", THINGS)
async def test_a_thing_put_back_under_its_own_id_is_kept_of_no_more(
    library: Library, kind: str
) -> None:
    key, _ = await _created(library, kind)
    await library.db.execute(*hidden_row(kind, key, library.admin.id))
    await library.db.execute(DELETED[kind], (key,))
    assert await _kept(library, kind, key) == [(library.admin.id, 1, 1)]
    async with library.db.write() as connection:
        await connection.execute(CREATED[kind], (key, GONE))
        await gone_from_hidden.forget(connection, kind, key)
    assert await _kept(library, kind, key) == []


async def test_a_folder_takes_those_under_it_and_a_library_folder_its_folders_and_files(
    library: Library,
) -> None:
    """Each is written down before the hide on the one above goes with it."""
    db, admin = library.db, library.admin.id
    above, below, beside, root, inside = (new_id() for _ in range(5))
    under = "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)"
    await db.execute(FOLDER, (above, library.root, "tide", "tide"))
    await db.execute(under, (below, library.root, above, "tide/pool", "pool"))
    await db.execute(FOLDER, (beside, library.root, "tidemark", "tidemark"))
    await db.execute(*hidden_row("folder", above, admin))
    await db.execute("DELETE FROM folders WHERE id IN (?, ?)", (above, beside))
    assert await _kept(library, "folder", above) == [(admin, 1, 1)]
    assert await _kept(library, "folder", below) == [(admin, 1, 1)]
    assert await _kept(library, "folder", beside) == []

    await db.execute(ROOT, (root, GONE, "/gone"))
    await db.execute(FOLDER, (inside, root, "cove", "cove"))
    await db.execute(
        "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
        " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, 'cove/a.jpg', 'a.jpg', 0, 0)",
        (new_id(), library.file, root, inside),
    )
    await db.execute(
        "INSERT INTO root_user_state (root_id, user_id, hidden, hidden_at, updated_at)"
        " VALUES (?, ?, 1, 0, 0)",
        (root, admin),
    )
    await db.execute("DELETE FROM library_roots WHERE id = ?", (root,))
    assert await _kept(library, "folder", root) == [(admin, 1, 1)]
    assert await _kept(library, "folder", inside) == [(admin, 1, 1)]
    assert await _kept(library, "asset", library.file) == [(admin, 1, 0)], "still on record"
    await db.execute("DELETE FROM assets WHERE id = ?", (library.file,))
    assert await _kept(library, "asset", library.file) == [(admin, 1, 1)]


@pytest.mark.parametrize("kind", KINDS)
async def test_a_thing_still_there_and_out_of_hidden_is_named(library: Library, kind: str) -> None:
    key, said_as = await _created(library, kind)
    async with library.db.write() as connection:
        await record_event(
            connection,
            actor=Actor.user(library.admin.id),
            verb="edited",
            subject=Subject(kind=said_as, id=key, name=GONE),
            object=Object(kind="person", id=library.person, name="Neve Alder"),
        )
    said, lines = await _said(library, library.admin)
    assert GONE in said and lines == 1


@pytest.mark.parametrize("hidden", [True, False])
async def test_the_lines_of_one_merged_away_are_held_from_who_hid_it_alone(
    library: Library, hidden: bool
) -> None:
    """An act of the one merged away follows to the one kept, which is there. The merge's own line
    names the one merged away."""
    db, by = library.db, Actor.user(library.admin.id)
    losing, _ = await _created(library, "person")
    if hidden:
        await db.execute(*hidden_row("person", losing, library.admin.id))
    async with db.write() as connection:
        await record_event(
            connection,
            actor=by,
            verb="edited",
            subject=Subject(kind="person", id=losing, name=None),
        )
        await record_event(
            connection,
            actor=by,
            verb="merged",
            subject=Subject(kind="person", id=losing, name=GONE),
            object=Object(kind="person", id=library.person, name="Neve Alder"),
        )
        await follow(connection, kind="person", keeping=library.person, losing=losing, name=GONE)
        await connection.execute("DELETE FROM people WHERE id = ?", (losing,))

    shut = await events_recent(db, library.admin, limit=10)
    assert {one.verb for one in shut} == (set() if hidden else {"edited", "merged"})
    assert (await presses_recent(db, library.admin))[1] == (0 if hidden else 2)
    opened = await events_recent(db, replace(library.admin, show_hidden=True), limit=10)
    assert {one.verb for one in opened} == {"edited", "merged"}


async def test_what_is_held_back_from_a_press_is_the_same_asked_alone(library: Library) -> None:
    """The totals of a press read on their own hold back the gone things a page's read does."""
    await _hidden_then_deleted(library, "tag")
    presses = [
        str(row["press_id"])
        for row in await library.db.fetch_all(
            "SELECT DISTINCT press_id FROM workbench_decisions WHERE press_id IS NOT NULL"
        )
    ]
    values = {"viewer": library.admin.id, "admin": 1, "reveal": 0, "missing": 0, "ledger": "ledger"}
    held = await withheld(library.db, values, presses)
    assert sum(one.acts for one in held.values()) == 5


@pytest.mark.parametrize("kind", ["tag", "folder"])
async def test_an_act_naming_a_gone_thing_is_held_without_asking_the_vault_of_it_again(
    library: Library, kind: str
) -> None:
    """A page costs little more for each line it holds back: far less than the vault asked of it."""
    db, by = library.db, Actor.user(library.admin.id)
    key, said_as = await _hidden_then_deleted(library, kind)
    who = Subject(kind="person", id=library.person, name="Neve Alder")

    async def steps() -> int:
        counted = Counted(db.path)
        assert (await presses_recent(counted, library.admin))[1] == 1  # type: ignore[arg-type]
        return counted.steps

    async def more(acts: int) -> None:
        async with db.write() as connection:
            # Each edit is a press of its own.
            for n in range(acts):
                await record_event(
                    connection,
                    actor=by,
                    verb="edited",
                    subject=who if n % 2 else Subject(kind=said_as, id=key, name=GONE),
                    object=Object(kind=said_as, id=key, name=GONE) if n % 2 else None,
                )

    await more(10)
    few = await steps()
    await more(100)
    # 172 a line; 327 where the vault is asked again of each.
    assert (await steps() - few) / 100 < 200
