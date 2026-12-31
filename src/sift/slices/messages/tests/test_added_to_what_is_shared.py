# SPDX-License-Identifier: AGPL-3.0-or-later
"""A guest is told once, a kind, when things come to be in what is already shared with them, and
never by a share press, by their own Hidden, or of a thing they may not be shown."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import Any

import pytest

import sift.main  # noqa: F401 (every component registers its tables on import)
import sift.slices.messages.jobs as feature_jobs
from sift.kernel import messages
from sift.kernel.access import (
    Effect,
    ObjectType,
    Repository,
    Role,
    Viewer,
    visibility_arrivals,
    visibility_refill,
)
from sift.kernel.access.sentences_things import KIND_WORDS
from sift.kernel.access.viewer import LOGICAL_TYPES
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.jobs import JobQueue
from sift.kernel.messages import Kind, Reader, Stored, tell_what_arrived
from sift.slices.messages.sentences import (
    WALLS,
    members_named,
    names_of,
    sentence_of,
    things_of,
)
from sift.slices.sharing import SharingService
from sift.testing.fixtures import Actors, World, create_user, hide

pytestmark = [pytest.mark.integration]


@pytest.fixture
def sharing(temp_db: Database, access: Repository) -> SharingService:
    return SharingService(temp_db, access)


async def _person(database: Database, name: str, *files: str) -> str:
    person = new_id()
    await database.execute(
        "INSERT INTO people (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
        (person, name, name.lower()),
    )
    for file in files:
        await _files(database, person, file)
    return person


async def _files(database: Database, person: str, file: str) -> None:
    await database.execute(
        "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (file, person)
    )


async def _told(database: Database, guest: Viewer, *, hidden_open: bool = False) -> list[Stored]:
    """The guest's messages that things were added, as their list would hold them."""
    reader = Reader(user_id=guest.id, is_admin=False, hidden_open=hidden_open)
    found = await messages.shown(database, reader, limit=50)
    held = await messages.with_members(database, reader, found.messages)
    return [one for one in held if one.kind == Kind.ADDED]


async def _said(database: Database, guest: Viewer) -> list[str]:
    told = tuple(await _told(database, guest))
    names = await names_of(database, told)
    return ["".join(piece.text for piece in sentence_of(one, names.get(one.id))) for one in told]


async def _waiting(database: Database) -> int:
    row = await database.fetch_one("SELECT COUNT(*) AS n FROM viewer_arrivals WHERE net > 0")
    assert row is not None
    return int(row["n"])


async def _share(sharing: SharingService, actors: Actors, world: World) -> None:
    await sharing.share(actors.admin, ObjectType.FOLDER, world.top, actors.guest.id, Effect.SHARE)


async def test_a_person_named_under_a_shared_folder_is_told_once(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await _share(sharing, actors, world)
    # The press says itself: the people already under the folder are not news.
    assert await tell_what_arrived(temp_db) == 0
    assert await _told(temp_db, actors.guest) == []

    juno = await _person(temp_db, "Juno Pellerin", world.twin)
    assert await tell_what_arrived(temp_db) == 1
    assert await _said(temp_db, actors.guest) == [
        "Juno Pellerin was added to what's shared with you"
    ]
    (one,) = await _told(temp_db, actors.guest)
    assert (one.about, one.members) == (messages.Thing("person", one.id), (juno,))

    await _person(temp_db, "Cassia Lynn", world.solo)
    await _person(temp_db, "Esme Wrenfield", world.solo)
    assert await tell_what_arrived(temp_db) == 2
    # Beside the one not read yet: one line, counted now.
    assert await _said(temp_db, actors.guest) == ["3 people were added to what's shared with you"]
    (three,) = await _told(temp_db, actors.guest)
    each = things_of(three, {}, await members_named(temp_db, (three,)))
    assert sorted((piece.text, piece.kind) for piece in each) == [
        ("Cassia Lynn", "person"),
        ("Esme Wrenfield", "person"),
        ("Juno Pellerin", "person"),
    ]
    assert await tell_what_arrived(temp_db) == 0


async def test_an_admin_and_a_guest_with_no_share_are_told_nothing(
    temp_db: Database, actors: Actors, world: World
) -> None:
    await _person(temp_db, "Juno Pellerin", world.twin)

    assert await _waiting(temp_db) == 0
    assert await tell_what_arrived(temp_db) == 0


async def test_a_message_read_is_followed_by_one_of_its_own(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await _share(sharing, actors, world)
    await _person(temp_db, "Juno Pellerin", world.twin)
    await tell_what_arrived(temp_db)
    reader = Reader(user_id=actors.guest.id, is_admin=False, hidden_open=False)
    # The share's own message and this one.
    assert await messages.mark_all_read(temp_db, reader) == 2

    await _person(temp_db, "Cassia Lynn", world.solo)
    await tell_what_arrived(temp_db)

    assert sorted(await _said(temp_db, actors.guest)) == [
        "Cassia Lynn was added to what's shared with you",
        "Juno Pellerin was added to what's shared with you",
    ]


# --- what a guest must not learn -----------------------------------------------------------------


async def test_a_person_in_the_guests_hidden_is_not_counted_until_it_is_open(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await _share(sharing, actors, world)
    juno = await _person(temp_db, "Juno Pellerin", world.twin)
    await _person(temp_db, "Cassia Lynn", world.solo)
    await tell_what_arrived(temp_db)

    await hide(temp_db, "person", juno, actors.guest.id)

    assert await _said(temp_db, actors.guest) == ["Cassia Lynn was added to what's shared with you"]
    (opened,) = await _told(temp_db, actors.guest, hidden_open=True)
    assert len(opened.members) == 2


async def test_a_guest_taking_a_person_out_of_hidden_is_told_nothing(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await _share(sharing, actors, world)
    await hide(temp_db, "person", world.person, actors.guest.id)

    await hide(temp_db, "person", world.person, actors.guest.id, hidden=False)

    assert await _waiting(temp_db) == 0
    assert await tell_what_arrived(temp_db) == 0


async def test_a_restrict_made_later_takes_the_person_out_of_the_line(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await _share(sharing, actors, world)
    juno = await _person(temp_db, "Juno Pellerin", world.twin)
    await tell_what_arrived(temp_db)

    await sharing.share(actors.admin, ObjectType.PERSON, juno, actors.guest.id, Effect.RESTRICT)
    assert await _told(temp_db, actors.guest) == []

    # Taking the restrict away is a press, and says nothing new.
    await sharing.revoke(actors.admin, ObjectType.PERSON, juno, actors.guest.id, Effect.RESTRICT)
    assert await tell_what_arrived(temp_db) == 0
    assert len(await _told(temp_db, actors.guest)) == 1


async def test_the_share_ending_takes_the_line_away(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await _share(sharing, actors, world)
    await _person(temp_db, "Juno Pellerin", world.twin)
    await tell_what_arrived(temp_db)

    await sharing.revoke(actors.admin, ObjectType.FOLDER, world.top, actors.guest.id, Effect.SHARE)

    assert await _told(temp_db, actors.guest) == []


async def test_a_person_who_loses_their_last_shared_file_leaves_the_line(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await _share(sharing, actors, world)
    juno = await _person(temp_db, "Juno Pellerin", world.twin)
    await tell_what_arrived(temp_db)

    await temp_db.execute("DELETE FROM asset_people WHERE person_id = ?", (juno,))

    assert await _told(temp_db, actors.guest) == []


async def test_a_person_who_came_and_went_before_the_pass_is_not_told(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await _share(sharing, actors, world)
    juno = await _person(temp_db, "Juno Pellerin", world.twin)
    await temp_db.execute("DELETE FROM asset_people WHERE person_id = ?", (juno,))

    assert await tell_what_arrived(temp_db) == 0
    assert await _told(temp_db, actors.guest) == []


async def test_a_file_given_back_to_a_person_in_one_write_is_not_news(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    """The count falls to nought and comes back: the person never left."""
    await _share(sharing, actors, world)

    async with temp_db.write() as connection:
        await connection.execute("DELETE FROM asset_people WHERE person_id = ?", (world.person,))
        await connection.execute(
            "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)",
            (world.twin, world.person),
        )

    assert await tell_what_arrived(temp_db) == 0


async def test_a_guest_made_an_admin_and_a_guest_again_is_told_nothing(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    """Their counts are dropped and made again: nothing of that is written down at all."""
    await _share(sharing, actors, world)

    for role in (Role.ADMIN, Role.GUEST):
        await temp_db.execute(
            "UPDATE users SET role = ? WHERE id = ?", (role.value, actors.guest.id)
        )

    row = await temp_db.fetch_one("SELECT COUNT(*) AS n FROM viewer_arrivals")
    assert row is not None and row["n"] == 0
    assert await tell_what_arrived(temp_db) == 0


async def test_a_person_who_left_and_came_back_before_the_pass_is_not_news(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await _share(sharing, actors, world)

    await temp_db.execute("DELETE FROM asset_people WHERE person_id = ?", (world.person,))
    await _files(temp_db, world.person, world.twin)

    assert await tell_what_arrived(temp_db) == 0


async def test_a_merge_tells_of_the_person_kept_only_where_they_are_new(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await _share(sharing, actors, world)
    kept = await _person(temp_db, "Juno Pellerin", world.loose)
    assert await tell_what_arrived(temp_db) == 0

    await temp_db.execute(
        "UPDATE asset_people SET person_id = ? WHERE person_id = ?", (kept, world.person)
    )

    assert await tell_what_arrived(temp_db) == 1
    assert await _said(temp_db, actors.guest) == [
        "Juno Pellerin was added to what's shared with you"
    ]


async def test_a_second_guest_is_told_of_their_own_share_alone(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    other = await create_user(temp_db, Role.GUEST)
    await _share(sharing, actors, world)
    await sharing.share(actors.admin, ObjectType.FOLDER, world.other, other.id, Effect.SHARE)

    await _person(temp_db, "Juno Pellerin", world.solo)

    assert await tell_what_arrived(temp_db) == 1
    assert len(await _told(temp_db, actors.guest)) == 1
    assert await _told(temp_db, other) == []


# --- the kinds -----------------------------------------------------------------------------------


def test_the_kinds_are_the_things_a_share_names_that_have_a_page() -> None:
    assert set(visibility_arrivals.KINDS) == {one.value for one in LOGICAL_TYPES}
    assert set(visibility_arrivals.KINDS) == set(WALLS)
    assert set(visibility_arrivals.KINDS) <= messages.ABOUT_KINDS & set(KIND_WORDS)
    assert not {"username", "folder", "loop", "asset"} & set(visibility_arrivals.KINDS)


async def test_a_username_and_a_folder_under_the_share_are_not_told(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await _share(sharing, actors, world)
    handle = new_id()

    await temp_db.execute(
        "INSERT INTO usernames (id, site_id, name, name_sort, created_at) VALUES (?, ?, ?, ?, 0)",
        (handle, world.site, "second", "second"),
    )
    await temp_db.execute(
        "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)", (world.twin, handle)
    )

    assert await tell_what_arrived(temp_db) == 0


async def test_many_people_are_one_row_and_leave_the_other_unread_messages(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await _share(sharing, actors, world)
    await messages.tell(temp_db, actors.guest.id, Kind.SWAP_APPROVED)
    async with temp_db.write() as connection:
        for at in range(messages.MOST_UNREAD + 20):
            person = new_id()
            await connection.execute(
                "INSERT INTO people (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
                (person, f"made up {at}", f"made up {at}"),
            )
            await connection.execute(
                "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)",
                (world.twin, person),
            )

    assert await tell_what_arrived(temp_db) == messages.MOST_UNREAD + 20

    assert await _said(temp_db, actors.guest) == ["520 people were added to what's shared with you"]
    rows = await temp_db.fetch_all(
        "SELECT kind FROM messages WHERE user_id = ? ORDER BY kind", (actors.guest.id,)
    )
    assert [row["kind"] for row in rows] == ["added", "shared", "swap_approved"]


# --- the pass ------------------------------------------------------------------------------------


async def test_a_write_that_leaves_an_arrival_asks_for_the_pass_and_no_other_does(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await visibility_refill.remember(temp_db)
    asked: list[int] = []
    visibility_arrivals.when_waiting(temp_db, lambda: asked.append(1))
    await _share(sharing, actors, world)
    assert asked == []

    await _person(temp_db, "Juno Pellerin", world.twin)
    assert len(asked) == 1, "the Person's own row crosses nothing; their first file does"

    # A later write that brings nothing does not ask again, though the first still waits: asked
    # by every write, the pass would be put off for as long as anything wrote.
    await temp_db.execute("UPDATE people SET notes = 'x' WHERE name = 'Juno Pellerin'")
    assert len(asked) == 1
    await _person(temp_db, "Cassia Lynn", world.solo)
    assert len(asked) == 2

    # A start asks again for what still waits.
    async with temp_db.write() as connection:
        await visibility_arrivals.ask_again(connection)
    assert len(asked) == 3
    assert await tell_what_arrived(temp_db) == 2


async def test_the_pass_runs_as_a_job_and_waits_while_a_page_is_left(
    temp_db: Database,
    job_queue: JobQueue,
    sharing: SharingService,
    actors: Actors,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    claimed: dict[str, Any] = {}
    monkeypatch.setattr(
        feature_jobs, "register_handler", lambda job, run, **_: claimed.setdefault(job, run)
    )
    feature_jobs.register_handlers(database=temp_db, queue=job_queue)
    await _share(sharing, actors, world)
    await _person(temp_db, "Juno Pellerin", world.twin)
    notes: list[str] = []
    again: list[str] = []

    class Queue:
        async def enqueue_when_settled(self, job_type: str) -> str:
            again.append(job_type)
            return ""

    class Context:
        queue = Queue()

        async def set_note(self, note: str) -> None:
            notes.append(note)

    await temp_db.execute("INSERT INTO visibility_refill (user_id) VALUES (?)", (actors.admin.id,))
    await claimed[feature_jobs.MESSAGES_ADDED](Context())
    assert (notes, again) == ([], [feature_jobs.MESSAGES_ADDED])

    await temp_db.execute("DELETE FROM visibility_refill")
    await claimed[feature_jobs.MESSAGES_ADDED](Context())
    assert notes == ["Told guests of 1 thing"]


async def test_later_writes_on_a_running_queue_do_not_put_the_pass_off(
    temp_db: Database,
    job_queue: JobQueue,
    sharing: SharingService,
    actors: Actors,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    feature_jobs.register_handlers(database=temp_db, queue=job_queue)
    await _share(sharing, actors, world)
    due = "SELECT run_after FROM jobs WHERE type = ? AND state = 'queued'"

    async def waiting() -> list[int]:
        for _ in range(20):
            await asyncio.sleep(0.01)
        rows = await temp_db.fetch_all(due, (feature_jobs.MESSAGES_ADDED,))
        return [int(row["run_after"]) for row in rows]

    assert await waiting() == []
    juno = await _person(temp_db, "Juno Pellerin", world.twin)
    (first,) = await waiting()

    # Half a minute on, the library is still writing: the pass keeps the time it was given.
    now = job_queue._now()
    monkeypatch.setattr(job_queue, "_now", lambda: now + 30)
    for note in ("a", "b", "c"):
        await temp_db.execute("UPDATE people SET notes = ? WHERE id = ?", (note, juno))
    assert await waiting() == [first]

    # Something new is a reason to wait for the batch to end.
    await _person(temp_db, "Cassia Lynn", world.solo)
    (moved,) = await waiting()
    assert moved > first


async def test_a_guest_deleted_takes_their_grants_and_what_waited_with_them(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await _share(sharing, actors, world)
    await _person(temp_db, "Juno Pellerin", world.twin)

    await temp_db.execute("DELETE FROM users WHERE id = ?", (actors.guest.id,))

    left = await temp_db.fetch_one(
        "SELECT (SELECT COUNT(*) FROM viewer_arrivals) + (SELECT COUNT(*) FROM visibility_granting)"
        " + (SELECT COUNT(*) FROM message_things) AS n"
    )
    assert left is not None and left["n"] == 0
    assert await tell_what_arrived(temp_db) == 0


async def test_a_share_that_ends_before_the_pass_tells_nothing(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await _share(sharing, actors, world)
    await _person(temp_db, "Juno Pellerin", world.twin)
    assert await _waiting(temp_db) == 1

    await sharing.revoke(actors.admin, ObjectType.FOLDER, world.top, actors.guest.id, Effect.SHARE)

    assert await tell_what_arrived(temp_db) == 0
    assert await _waiting(temp_db) == 0


async def test_a_person_being_deleted_leaves_the_line(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    await _share(sharing, actors, world)
    juno = await _person(temp_db, "Juno Pellerin", world.twin)
    await _person(temp_db, "Cassia Lynn", world.solo)
    await tell_what_arrived(temp_db)

    await temp_db.execute(
        "INSERT INTO merging (kind, losing_id, keeping_id, name, place, rows, started_at)"
        " VALUES ('person', ?, '', 'Juno Pellerin', 0, 1, 0)",
        (juno,),
    )

    assert await _said(temp_db, actors.guest) == ["Cassia Lynn was added to what's shared with you"]


async def test_each_kind_is_told_in_its_own_words_and_leads_to_its_page(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    """Two of a kind, so the line counts them and links to where they are listed."""
    reader = Reader(user_id=actors.guest.id, is_admin=False, hidden_open=False)
    async with temp_db.write() as connection:
        for kind in visibility_arrivals.KINDS:
            await messages.post_added(connection, actors.guest.id, kind, ["a", "b"])
    found = await messages.shown(temp_db, reader, limit=50)
    assert found.total == 0, "none of them is a thing the guest may be shown"

    lines = {
        kind: sentence_of(
            Stored(
                id="m",
                kind=Kind.ADDED,
                about=messages.Thing(kind, "m"),
                at=0,
                read_at=None,
                members=("a", "b"),
            ),
            None,
        )
        for kind in visibility_arrivals.KINDS
    }

    assert {kind: (line[0].text, line[0].href) for kind, line in lines.items()} == {
        "collection": ("2 Collections", "/collections"),
        "person": ("2 people", "/people"),
        "photo_set": ("2 Photo Sets", "/photo-sets"),
        "site": ("2 Sites", "/sites"),
        "song": ("2 songs", "/songs"),
        "tag": ("2 tags", "/tags"),
    }
    assert {"".join(piece.text for piece in line[1:]) for line in lines.values()} == {
        " were added to what's shared with you"
    }


async def test_counts_dropped_and_counted_again_are_no_news(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    """As a refill does for a guest who lost many files: every count goes and comes back."""
    await _share(sharing, actors, world)

    async with temp_db.write() as connection:
        await connection.execute(
            "CREATE TEMP TABLE held AS SELECT * FROM viewer_entity_counts"
            " WHERE user_id = ? AND kind = 'person'",
            (actors.guest.id,),
        )
        await connection.execute(
            "DELETE FROM viewer_entity_counts WHERE user_id = ? AND kind = 'person'",
            (actors.guest.id,),
        )
    async with temp_db.write() as connection:
        await connection.execute("INSERT INTO viewer_entity_counts SELECT * FROM held")
        await connection.execute("DROP TABLE held")

    assert await tell_what_arrived(temp_db) == 0


async def test_one_guest_is_never_handed_the_things_of_anothers_message(
    temp_db: Database, sharing: SharingService, actors: Actors, world: World
) -> None:
    other = await create_user(temp_db, Role.GUEST)
    await _share(sharing, actors, world)
    await _person(temp_db, "Juno Pellerin", world.twin)
    await tell_what_arrived(temp_db)
    await sharing.share(actors.admin, ObjectType.FOLDER, world.top, other.id, Effect.SHARE)
    (theirs,) = await _told(temp_db, actors.guest)

    reader = Reader(user_id=other.id, is_admin=False, hidden_open=False)
    (asked,) = await messages.with_members(temp_db, reader, (replace(theirs, members=()),))

    assert asked.members == ()


@pytest.mark.parametrize(("kind", "things"), [("username", ["a"]), ("person", [])])
async def test_nothing_is_said_of_a_kind_with_no_page_or_of_no_things(
    temp_db: Database, actors: Actors, kind: str, things: list[str]
) -> None:
    async with temp_db.write() as connection:
        with pytest.raises(ValueError, match="can be said to be added"):
            await messages.post_added(connection, actors.guest.id, kind, things)
