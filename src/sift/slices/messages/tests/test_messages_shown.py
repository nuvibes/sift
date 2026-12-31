# SPDX-License-Identifier: AGPL-3.0-or-later
"""A User's messages read through the one statement that leaves out what they may not be shown now.

Driven through the real share and take-back writes, so what is proved is what a guest's envelope
says: a share names its thing, taking it back takes the message and the count with it, a thing
hidden some other way drops out of the page and the count alike, and the words are built from the
thing's name now.
"""

from __future__ import annotations

from typing import Any

import pytest

import sift.main  # noqa: F401 (every component registers its tables on import)
from sift.kernel import messages
from sift.kernel.access import Effect, ObjectType, Repository, Viewer
from sift.kernel.audience import Audience
from sift.kernel.changes import About
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.messages import Kind, Reader, Thing, library_folders
from sift.slices.messages.sentences import (
    listed_of,
    members_named,
    names_of,
    placed,
    sentence_of,
    things_of,
)
from sift.slices.messages.tests.test_messages_kinds import OUTSIDE
from sift.slices.sharing.service import SharingService
from sift.testing.fixtures import Actors, World, hide
from sift.testing.steps import Counted
from sift.testing.writes import count_of, some_files

pytestmark = [pytest.mark.integration]


def reader(viewer: Viewer, *, hidden_open: bool = False) -> Reader:
    return Reader(user_id=viewer.id, is_admin=viewer.is_admin, hidden_open=hidden_open)


async def words(database: Database, viewer: Viewer, *, hidden_open: bool = False) -> list[str]:
    """The reader's list as the sentences they read, newest first."""
    found = await messages.shown(database, reader(viewer, hidden_open=hidden_open), limit=50)
    page = await placed(database, reader(viewer, hidden_open=hidden_open), found.messages)
    names = await names_of(database, page)
    return ["".join(p.text for p in sentence_of(one, names.get(one.id))) for one in page]


async def unread(database: Database, viewer: Viewer, *, hidden_open: bool = False) -> int:
    return (await messages.shown(database, reader(viewer, hidden_open=hidden_open), limit=1)).unread


async def settled(sharing: SharingService) -> None:
    """A wide share's files are filed after the press: until then its message is not shown."""
    if sharing._folding is not None:
        await sharing._folding


@pytest.fixture
def sharing(temp_db: Database, access: Repository) -> SharingService:
    return SharingService(temp_db, access)


async def test_a_share_names_its_thing_and_taking_it_back_takes_the_message(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await sharing.share(actors.admin, ObjectType.TAG, world.tag, actors.guest.id, Effect.SHARE)

    assert await words(temp_db, actors.guest) == ["You were given access to tag"]
    assert await unread(temp_db, actors.guest) == 1

    await sharing.revoke(actors.admin, ObjectType.TAG, world.tag, actors.guest.id, Effect.SHARE)

    assert await words(temp_db, actors.guest) == []
    assert await unread(temp_db, actors.guest) == 0
    # Deleted, not only hidden: sharing it again is a new message, never the old one back.
    rows = await temp_db.fetch_all("SELECT id FROM messages WHERE user_id = ?", (actors.guest.id,))
    assert rows == []


async def test_a_restrict_takes_the_share_message_back(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await sharing.share(
        actors.admin, ObjectType.PERSON, world.person, actors.guest.id, Effect.SHARE
    )
    await sharing.share(
        actors.admin, ObjectType.PERSON, world.person, actors.guest.id, Effect.RESTRICT
    )

    assert await words(temp_db, actors.guest) == []
    rows = await temp_db.fetch_all("SELECT id FROM messages WHERE user_id = ?", (actors.guest.id,))
    assert rows == []


async def test_a_thing_hidden_some_other_way_drops_out_of_the_page_and_the_count(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    """Taken away by a restrict on the folder its only file is in: no write here knew about the
    message, so only the read can leave it out."""
    await sharing.share(actors.admin, ObjectType.TAG, world.tag, actors.guest.id, Effect.SHARE)
    await messages.tell(temp_db, actors.guest.id, Kind.OUTSIDE_SIGN_IN)
    assert await unread(temp_db, actors.guest) == 2

    await sharing.share(
        actors.admin, ObjectType.FOLDER, world.leaf, actors.guest.id, Effect.RESTRICT
    )

    # Counted over the same rows the page is: the one still shown, never the one taken away.
    assert await words(temp_db, actors.guest) == [OUTSIDE]
    assert await unread(temp_db, actors.guest) == 1
    stored = await temp_db.fetch_all(
        "SELECT kind FROM messages WHERE user_id = ? AND about_kind = 'tag'", (actors.guest.id,)
    )
    assert [row["kind"] for row in stored] == ["shared"]


async def test_a_shared_library_folder_is_named_and_linked_only_while_it_may_be_seen(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    # The folder a scan keeps for the library folder itself, above the ones the world starts from.
    folder = new_id()
    await temp_db.execute(
        "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, NULL, '', ?)",
        (folder, world.root, "Zebrafinch"),
    )
    await temp_db.execute(
        "UPDATE folders SET parent_id = ? WHERE root_id = ? AND parent_id IS NULL AND id <> ?",
        (folder, world.root, folder),
    )
    await sharing.share(actors.admin, ObjectType.ROOT, world.root, actors.guest.id, Effect.SHARE)
    await settled(sharing)

    assert await words(temp_db, actors.guest) == ["You were given access to Zebrafinch"]
    found = await messages.shown(temp_db, reader(actors.guest), limit=5)
    (one,) = await placed(temp_db, reader(actors.guest), found.messages)
    assert one.about == Thing("folder", folder)

    # The guest hides that folder themselves, and Hidden is locked: its name is not said.
    await hide(temp_db, "folder", folder, actors.guest.id)
    assert await library_folders(temp_db, reader(actors.guest), [world.root]) == {}
    opened = reader(actors.guest, hidden_open=True)
    assert await library_folders(temp_db, opened, [world.root]) == {world.root: folder}


async def test_the_unread_count_is_the_visible_unread(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    for kind, thing in ((ObjectType.TAG, world.tag), (ObjectType.SITE, world.site)):
        await sharing.share(actors.admin, kind, thing, actors.guest.id, Effect.SHARE)
    await sharing.share(actors.admin, ObjectType.ITEM, world.loose, actors.guest.id, Effect.SHARE)
    page = await messages.shown(temp_db, reader(actors.guest), limit=50)
    assert page.total == 3
    assert page.unread == 3

    await messages.mark_read(temp_db, reader(actors.guest), page.messages[0].id)
    assert await unread(temp_db, actors.guest) == 2
    assert await messages.mark_all_read(temp_db, reader(actors.guest)) == 2
    assert await unread(temp_db, actors.guest) == 0


async def test_a_file_in_hidden_is_left_out_until_hidden_is_opened(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await sharing.share(actors.admin, ObjectType.ITEM, world.loose, actors.guest.id, Effect.SHARE)
    await hide(temp_db, "asset", world.loose, actors.guest.id)

    assert await words(temp_db, actors.guest) == []
    assert await unread(temp_db, actors.guest) == 0
    assert await words(temp_db, actors.guest, hidden_open=True) == [
        "You were given access to loose.mp4"
    ]


async def test_the_words_are_the_things_name_now_and_never_a_kept_one(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await sharing.share(actors.admin, ObjectType.TAG, world.tag, actors.guest.id, Effect.SHARE)
    await temp_db.execute("UPDATE tags SET name = 'evening swim' WHERE id = ?", (world.tag,))

    assert await words(temp_db, actors.guest) == ["You were given access to evening swim"]
    columns = {row["name"] for row in await temp_db.fetch_all("PRAGMA table_info(messages)")}
    assert columns == {"id", "user_id", "kind", "about_kind", "about_id", "at", "read_at"}


async def test_a_thing_with_no_name_is_said_in_a_strangers_words(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await sharing.share(
        actors.admin, ObjectType.PERSON, world.person, actors.guest.id, Effect.SHARE
    )
    await temp_db.execute("UPDATE people SET name = '' WHERE id = ?", (world.person,))

    assert await words(temp_db, actors.guest) == ["You were given access to a Person"]


async def test_a_share_of_everything_is_said_without_a_name(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await sharing.share(actors.admin, ObjectType.GLOBAL, None, actors.guest.id, Effect.SHARE)
    await settled(sharing)
    assert await words(temp_db, actors.guest) == ["You were given access to the whole library"]

    await sharing.revoke(actors.admin, ObjectType.GLOBAL, None, actors.guest.id, Effect.SHARE)
    assert await words(temp_db, actors.guest) == []


async def test_sharing_twice_is_one_message(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    for _ in range(2):
        await sharing.share(actors.admin, ObjectType.TAG, world.tag, actors.guest.id, Effect.SHARE)
    assert await words(temp_db, actors.guest) == ["You were given access to tag"]


# --- things shared together are one message ------------------------------------------------------


async def _folders_shared(sharing: SharingService, actors: Actors, *folders: str) -> None:
    for folder in folders:
        await sharing.share(actors.admin, ObjectType.FOLDER, folder, actors.guest.id, Effect.SHARE)
    await settled(sharing)


async def test_many_folders_shared_together_are_one_message(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await _folders_shared(sharing, actors, world.top, world.mid, world.leaf)
    await sharing.share(actors.admin, ObjectType.TAG, world.tag, actors.guest.id, Effect.SHARE)

    assert sorted(await words(temp_db, actors.guest)) == [
        "You were given access to 3 folders",
        "You were given access to tag",
    ]
    page = await messages.shown(temp_db, reader(actors.guest), limit=1, offset=1)
    assert (page.total, page.unread) == (2, 2)

    # Taking one back leaves the rest, and the last one left is said by its name again.
    for folder, left in ((world.mid, "2 folders"), (world.leaf, "top")):
        await sharing.revoke(actors.admin, ObjectType.FOLDER, folder, actors.guest.id, Effect.SHARE)
        assert f"You were given access to {left}" in await words(temp_db, actors.guest)


async def test_a_folder_in_hidden_is_not_counted_among_the_ones_shared(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await _folders_shared(sharing, actors, world.top, world.leaf, world.other)
    await hide(temp_db, "folder", world.other, actors.guest.id)

    assert await words(temp_db, actors.guest) == ["You were given access to 2 folders"]
    assert await words(temp_db, actors.guest, hidden_open=True) == [
        "You were given access to 3 folders"
    ]


async def test_a_message_of_many_is_read_and_removed_whole_by_any_of_its_ids(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await _folders_shared(sharing, actors, world.top, world.mid, world.leaf)
    guest = reader(actors.guest)
    (one,) = (await messages.shown(temp_db, guest, limit=5)).messages
    assert [each.about for each in (one, *one.others)] == [
        Thing("folder", world.leaf),
        Thing("folder", world.mid),
        Thing("folder", world.top),
    ]

    assert await messages.mark_read(temp_db, guest, one.others[-1].id) is not None
    assert await unread(temp_db, actors.guest) == 0
    # A share after it was read is a message of its own, unread.
    await _folders_shared(sharing, actors, world.other)
    assert await unread(temp_db, actors.guest) == 1
    assert len(await words(temp_db, actors.guest)) == 2

    assert await messages.remove(temp_db, guest, one.others[0].id) is True
    kept = await temp_db.fetch_all("SELECT about_id FROM messages")
    assert [row["about_id"] for row in kept] == [world.other]


async def test_shares_further_apart_are_messages_of_their_own(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await _folders_shared(sharing, actors, world.top, world.mid, world.leaf)
    apart = messages.TOGETHER_SECONDS
    for at, folder in ((0, world.top), (apart, world.mid), (2 * apart + 1, world.leaf)):
        await temp_db.execute("UPDATE messages SET at = ? WHERE about_id = ?", (at, folder))

    assert await words(temp_db, actors.guest) == [
        "You were given access to leaf",
        "You were given access to 2 folders",
    ]


# --- one User's list is theirs alone -------------------------------------------------------------


async def test_nobody_reads_marks_or_removes_another_users_message(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await sharing.share(actors.admin, ObjectType.TAG, world.tag, actors.guest.id, Effect.SHARE)
    theirs = (await messages.shown(temp_db, reader(actors.guest), limit=1)).messages[0].id

    admin = reader(actors.admin)
    assert (await messages.shown(temp_db, admin, limit=50)).messages == ()
    assert (await messages.shown(temp_db, admin, limit=1, only=theirs)).messages == ()
    assert await messages.mark_read(temp_db, admin, theirs) is None
    assert await messages.remove(temp_db, admin, theirs) is False
    assert await unread(temp_db, actors.guest) == 1


async def test_a_user_removed_takes_their_messages(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await sharing.share(actors.admin, ObjectType.TAG, world.tag, actors.guest.id, Effect.SHARE)
    await temp_db.execute("DELETE FROM users WHERE id = ?", (actors.guest.id,))
    assert await temp_db.fetch_all("SELECT id FROM messages") == []


# --- the time a guest's read takes does not follow what is hidden from them ----------------------


async def _steps(path: Any, params: dict[str, object]) -> int:
    """How many steps of SQLite's machine the one read takes, which grows with the rows it reads."""
    counted = Counted(path)
    try:
        await counted.fetch_all(messages._SHOWN, params)
    finally:
        counted.connection.close()
    return counted.steps


async def _taken_back_many(
    temp_db: Database, sharing: SharingService, actors: Actors, count: int
) -> None:
    """`count` tags shared with the guest and taken back again, each through the real writes."""
    for n in range(count):
        tag = new_id()
        await temp_db.execute(
            "INSERT INTO tags (id, name, created_at) VALUES (?, ?, 0)", (tag, f"t{n}")
        )
        await sharing.share(actors.admin, ObjectType.TAG, tag, actors.guest.id, Effect.SHARE)
        await sharing.revoke(actors.admin, ObjectType.TAG, tag, actors.guest.id, Effect.SHARE)


async def test_a_guests_read_costs_the_same_however_much_was_taken_back(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await sharing.share(actors.admin, ObjectType.TAG, world.tag, actors.guest.id, Effect.SHARE)
    params: dict[str, object] = {
        "viewer": actors.guest.id,
        "only": None,
        "open": 0,
        "is_admin": 0,
        "within": messages.TOGETHER_SECONDS,
        "limit": 10,
        "offset": 0,
    }
    before = await _steps(temp_db.path, params)
    await _taken_back_many(temp_db, sharing, actors, 100)
    assert await _steps(temp_db.path, params) == before


# --- what a write refuses, and what the table keeps ----------------------------------------------


async def test_a_message_about_an_unknown_kind_of_thing_is_refused(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        with pytest.raises(ValueError, match="cannot be about"):
            await messages.post_message(connection, "u", Kind.SHARED, Thing("password", "x"))
        with pytest.raises(ValueError, match="not a kind"):
            await messages.post_message(connection, "u", "a word", None)  # type: ignore[arg-type]
        # Nobody to tell: a write Sift began itself.
        await messages.post_message(connection, None, Kind.SHARED, None)


async def test_past_the_most_unread_the_oldest_unread_go_first(
    temp_db: Database, actors: Actors, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(messages, "MOST_UNREAD", 3)
    for n in range(5):
        async with temp_db.write() as connection:
            await messages.post_message(
                connection, actors.admin.id, Kind.INVITE_USED, Thing("login", f"g{n}")
            )
            await connection.execute("UPDATE messages SET at = ? WHERE about_id = ?", (n, f"g{n}"))
    kept = await temp_db.fetch_all("SELECT about_id FROM messages ORDER BY at")
    assert [row["about_id"] for row in kept] == ["g2", "g3", "g4"]


async def test_the_prune_keeps_a_month_of_read_and_half_a_year_of_unread(
    temp_db: Database, actors: Actors
) -> None:
    now = 1_800_000_000
    day = 86_400
    rows = [
        ("read-old", now - 31 * day, now),
        ("read-new", now - 29 * day, now),
        ("unread-old", now - 181 * day, None),
        ("unread-new", now - 179 * day, None),
    ]
    for name, at, read_at in rows:
        await temp_db.execute(
            "INSERT INTO messages (id, user_id, kind, at, read_at) VALUES (?, ?, 'shared', ?, ?)",
            (name, actors.guest.id, at, read_at),
        )
    assert await messages.prune(temp_db, now=now) == 2
    left = await temp_db.fetch_all("SELECT id FROM messages ORDER BY id")
    assert [row["id"] for row in left] == ["read-new", "unread-new"]


async def test_a_prune_tells_the_user_whose_list_lost_a_row_and_nobody_else(
    temp_db: Database, actors: Actors, monkeypatch: pytest.MonkeyPatch
) -> None:
    rung: list[tuple[object, object]] = []
    monkeypatch.setattr(messages, "announce", lambda who, about: rung.append((who, about)))
    now = 1_800_000_000
    for name, user, at in (
        ("old-one", actors.guest.id, now - 200 * 86_400),
        ("old-two", actors.guest.id, now - 201 * 86_400),
        ("new", actors.admin.id, now - 86_400),
    ):
        await temp_db.execute(
            "INSERT INTO messages (id, user_id, kind, at, read_at) VALUES (?, ?, 'shared', ?, NULL)",
            (name, user, at),
        )

    assert await messages.prune(temp_db, now=now) == 2
    assert rung == [(Audience.of_user(actors.guest.id), About.MESSAGES)]

    rung.clear()
    assert await messages.prune(temp_db, now=now) == 0
    assert rung == []


# --- the files of one press are one message --------------------------------------------------------


async def _on_a_disk(database: Database, world: World, how_many: int) -> list[str]:
    """That many files in the library: one with no place is shown to nobody."""
    files = await some_files(database, how_many)
    async with database.write() as connection:
        await connection.executemany(
            "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename,"
            " first_seen_at, last_seen_at) VALUES (?, ?, (SELECT root_id FROM folders WHERE id = ?),"
            " ?, ?, 0, 0)",
            [(new_id(), one, world.top, f"{one}.jpg", f"{one}.jpg") for one in files],
        )
    return files


async def _pressed(
    sharing: SharingService, actors: Actors, files: list[str], carried: dict[str, Any], **how: bool
) -> None:
    guest, back = actors.guest.id, how.get("back", False)
    await sharing.on_files(actors.admin, files, guest, Effect.SHARE, back=back, carried=carried)
    await settled(sharing)


async def _held(database: Database, viewer: Viewer) -> list[str]:
    """The reader's sentences, with what each message holds read as the page reads it."""
    asked = reader(viewer)
    found = await messages.shown(database, asked, limit=50)
    page = await messages.with_members(
        database, asked, await placed(database, asked, found.messages)
    )
    names = await names_of(database, page)
    return ["".join(p.text for p in sentence_of(one, names.get(one.id))) for one in page]


async def test_a_share_past_the_most_unread_is_one_message_and_keeps_the_others(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    """The most a User may have unread counts messages, not the files each is about."""
    files = await _on_a_disk(temp_db, world, messages.MOST_UNREAD + 20)
    await sharing.share(actors.admin, ObjectType.TAG, world.tag, actors.guest.id, Effect.SHARE)
    carried: dict[str, Any] = {}
    for at in range(0, len(files), 200):
        await _pressed(sharing, actors, files[at : at + 200], carried)

    assert await count_of(temp_db, "SELECT COUNT(*) AS n FROM messages") == 2
    assert await unread(temp_db, actors.guest) == 2
    assert await _held(temp_db, actors.guest) == [
        f"You were given access to {len(files)} files",
        "You were given access to tag",
    ]
    (one,) = (await messages.shown(temp_db, reader(actors.guest), limit=1)).messages
    page = await messages.with_members(temp_db, reader(actors.guest), (one,))
    listed = things_of(page[0], {}, await members_named(temp_db, page))
    assert len(listed) == messages.MOST_LISTED
    assert listed_of(page[0], listed) == f"{messages.MOST_LISTED} of {len(files)} files"

    # What is taken back or hidden leaves the count, and the last one takes the message.
    await hide(temp_db, "asset", files[0], actors.guest.id)
    await _pressed(sharing, actors, files[1:3], {}, back=True)
    assert f"You were given access to {len(files) - 3} files" in await _held(temp_db, actors.guest)
    await _pressed(sharing, actors, files[3:], {}, back=True)
    assert await _held(temp_db, actors.guest) == ["You were given access to tag"]


async def test_a_message_read_between_two_pages_is_followed_by_one_of_its_own(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    files = await _on_a_disk(temp_db, world, 5)
    carried: dict[str, Any] = {}
    await _pressed(sharing, actors, files[:3], carried)
    (one,) = (await messages.shown(temp_db, reader(actors.guest), limit=5)).messages
    assert await messages.mark_read(temp_db, reader(actors.guest), one.id) is not None

    await _pressed(sharing, actors, files[3:], carried)

    assert await unread(temp_db, actors.guest) == 1
    assert await _held(temp_db, actors.guest) == [
        "You were given access to 2 files",
        "You were given access to 3 files",
    ]
