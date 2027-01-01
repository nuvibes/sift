# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence

import pytest

import sift.slices.stash_boxes.schema
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Repository, Viewer, history_members
from sift.kernel.access.history import Actor, Event
from sift.kernel.access.history_entity import history_of_site, history_of_tag
from sift.kernel.access.history_events import events_of_entity
from sift.kernel.access.history_members import (
    history_of_collection,
    history_of_photo_set,
    history_of_song,
)
from sift.kernel.access.history_person import history_of_person
from sift.kernel.access.history_receipts import files_called
from sift.kernel.db import Database
from sift.kernel.ledger import Actor as ActorOf
from sift.kernel.ledger import Object, record_event
from sift.kernel.records import Subject
from sift.kernel.secret_store import SecretStore
from sift.kernel.vocabulary import VIA_MUSIC_LOOKUP
from sift.kernel.vocabulary import Subject as LedgerSubject
from sift.slices.stash_boxes.service import StashBoxService
from sift.slices.tags_ratings.enrich import TagWriter
from sift.slices.tags_ratings.service import TagService
from sift.testing.fixtures import Actors, hide
from sift.testing.no_record import without_the_record

pytestmark = pytest.mark.anyio

MADE_AT = 1_700_000_000
PUT_AT = MADE_AT + 100
LINKED_AT = MADE_AT + 200
SHARED_AT = MADE_AT + 300

TAG = "01HX0000000000000000000701"
SITE = "01HX0000000000000000000702"
COLLECTION = "01HX0000000000000000000703"
PHOTO_SET = "01HX0000000000000000000704"
BOX = "01HX0000000000000000000705"
USERNAME = "01HX0000000000000000000706"
MISSING = "01HX0000000000000000000799"

A_DAY = 86400

LIBRARY_ROOT = "01HX0000000000000000000790"


async def make_file(database: Database, asset_id: str) -> None:
    await database.execute(
        "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
        " VALUES (?, ?, 1, 'video', ?)",
        (asset_id, f"digest-{asset_id}", MADE_AT),
    )
    await database.execute(
        "INSERT OR IGNORE INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
        (LIBRARY_ROOT, "library", "/library", 0),
    )
    await database.execute(
        "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
        " first_seen_at, last_seen_at) VALUES (?, ?, ?, NULL, ?, ?, 0, 0)",
        (f"loc-{asset_id}", asset_id, LIBRARY_ROOT, f"{asset_id}.mp4", f"{asset_id}.mp4"),
    )


async def make_tag(database: Database, name: str = "poolside") -> None:
    await database.execute(
        "INSERT INTO tags (id, name, created_at) VALUES (?, ?, ?)", (TAG, name, MADE_AT)
    )


async def tag_a_file(
    database: Database, asset_id: str, *, source: str | None, at: int | None
) -> None:
    await make_file(database, asset_id)
    await database.execute(
        "INSERT INTO asset_tags (asset_id, tag_id, source, decided_at) VALUES (?, ?, ?, ?)",
        (asset_id, TAG, source, at),
    )


async def make_site(database: Database, name: str = "Studio") -> None:
    await database.execute("INSERT INTO sites (id, name) VALUES (?, ?)", (SITE, name))


async def make_username(
    database: Database, username_id: str = USERNAME, *, name: str = "harlowquin", at: int = MADE_AT
) -> None:
    await database.execute(
        "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, ?, ?)",
        (username_id, SITE, name, at),
    )


async def file_a_file(
    database: Database, asset_id: str, *, source: str | None, at: int | None
) -> None:
    await make_file(database, asset_id)
    await database.execute(
        "INSERT INTO asset_usernames (asset_id, username_id, source, decided_at) VALUES (?, ?, ?, ?)",
        (asset_id, USERNAME, source, at),
    )


async def make_box(database: Database, name: str = "StashDB") -> None:
    await database.execute(
        "INSERT INTO stash_boxes (id, name, endpoint, created_at) VALUES (?, ?, ?, ?)",
        (BOX, name, "https://example.invalid/graphql", MADE_AT),
    )


async def link_tag(database: Database) -> None:
    await make_box(database)
    await database.execute(
        "INSERT INTO tag_stash_box_links (tag_id, box_id, remote_id, payload, fetched_at)"
        " VALUES (?, ?, 'remote', '{}', ?)",
        (TAG, BOX, LINKED_AT),
    )


async def link_site(database: Database) -> None:
    await make_box(database)
    await database.execute(
        "INSERT INTO site_stash_box_links (site_id, box_id, remote_id, payload, fetched_at)"
        " VALUES (?, ?, 'remote', '{}', ?)",
        (SITE, BOX, LINKED_AT),
    )


async def make_collection(database: Database, *, owner: str | None) -> None:
    await database.execute(
        "INSERT INTO collections (id, name, owner_id, created_at) VALUES (?, ?, ?, ?)",
        (COLLECTION, "Best of", owner, MADE_AT),
    )


async def make_photo_set(database: Database, *, origin: str = "manual") -> None:
    await database.execute(
        "INSERT INTO photo_sets (id, name, origin, created_at) VALUES (?, ?, ?, ?)",
        (PHOTO_SET, "Pool shoot", origin, MADE_AT),
    )


async def grant(
    database: Database, object_type: str, object_id: str, *, user_id: str, effect: str = "share"
) -> None:
    await database.execute(
        "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (f"g-{object_type}-{effect}", object_type, object_id, user_id, effect, SHARED_AT),
    )


async def only_admin(access: Repository, actors: Actors) -> Viewer:
    loaded = await access.load_viewer(actors.admin.id)
    assert loaded is not None
    return loaded


async def test_a_tag_with_one_of_everything_comes_back_oldest_first(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_tag(temp_db)
    await tag_a_file(temp_db, "01HX0000000000000000000710", source=None, at=PUT_AT)
    await link_tag(temp_db)
    await grant(temp_db, "tag", TAG, user_id=actors.guest.id)

    events = await history_of_tag(temp_db, await only_admin(access, actors), TAG)

    assert [(event.kind, event.at) for event in events] == [
        ("added", MADE_AT),
        ("tagged", PUT_AT),
        ("enriched", LINKED_AT),
        ("shared", SHARED_AT),
    ]
    assert events[0].what == "The Tag poolside was added to the library"
    assert events[1].what == "The Tag poolside was added to 01HX0000000000000000000710.mp4"
    assert (
        events[2].what == "StashDB was linked to the Tag poolside before Sift recorded the answer"
    )
    assert events[3].what.startswith("The Tag poolside was shared with guest ")


async def record_the_ask(database: Database, *, subject: str, local_id: str, applied: str) -> None:
    await database.execute(
        "INSERT INTO enrichment_runs (id, subject, local_id, box_id, at, automatic, applied)"
        " VALUES ('run-1', ?, ?, ?, ?, 0, ?)",
        (subject, local_id, BOX, LINKED_AT, applied),
    )


async def test_a_box_that_filled_a_tag_s_fields_in_names_them(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_tag(temp_db)
    await link_tag(temp_db)
    await record_the_ask(
        temp_db, subject="tag", local_id=TAG, applied='["description", "category"]'
    )

    events = await history_of_tag(temp_db, await only_admin(access, actors), TAG)

    assert (
        said_of(events) == "StashDB filled in the Tag poolside's category and description by hand"
    )


async def test_a_box_that_filled_a_site_s_fields_in_says_so_the_same_way(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_site(temp_db)
    await link_site(temp_db)
    await record_the_ask(temp_db, subject="site", local_id=SITE, applied='["details"]')

    events = await history_of_site(temp_db, await only_admin(access, actors), SITE)

    assert said_of(events) == "StashDB filled in the Site Studio's details by hand"


async def test_a_box_that_filled_nothing_in_says_so_rather_than_saying_nothing(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_tag(temp_db)
    await link_tag(temp_db)
    await record_the_ask(temp_db, subject="tag", local_id=TAG, applied="[]")

    events = await history_of_tag(temp_db, await only_admin(access, actors), TAG)

    assert (
        said_of(events)
        == "The Tag poolside was linked to StashDB, which had nothing new to fill in"
    )


async def test_a_tag_enriched_through_its_writer_draws_one_line_for_the_press(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_tag(temp_db)
    await link_tag(temp_db)
    landed = await TagWriter(TagService(temp_db, access)).write(
        TAG, {"aliases": ["seaside"]}, creating=False, actor=ActorOf.user(actors.admin.id)
    )
    boxes = StashBoxService(temp_db, SecretStore(temp_db), None)  # type: ignore[arg-type]
    await boxes.record_enrichment(
        Subject.TAG, TAG, BOX, automatic=False, applied=landed, pressed_by=actors.admin.id
    )

    events = await history_of_tag(temp_db, await only_admin(access, actors), TAG)

    assert [one.kind for one in events if one.kind in {"edited", "enriched"}] == ["enriched"]
    assert said_of(events).startswith("StashDB filled in the Tag poolside's aliases")


async def test_two_boxes_of_one_name_do_not_hide_each_other_s_line(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    other = "01HX0000000000000000000708"
    await make_tag(temp_db)
    await link_tag(temp_db)
    await temp_db.execute(
        "INSERT INTO stash_boxes (id, name, endpoint, created_at) VALUES (?, ?, ?, ?)",
        (other, "StashDB", "https://other.example.invalid/graphql", MADE_AT),
    )
    await temp_db.execute(
        "INSERT INTO tag_stash_box_links (tag_id, box_id, remote_id, payload, fetched_at)"
        " VALUES (?, ?, 'remote', '{}', ?)",
        (TAG, other, LINKED_AT),
    )
    boxes = StashBoxService(temp_db, SecretStore(temp_db), None)  # type: ignore[arg-type]
    await boxes.record_enrichment(
        Subject.TAG, TAG, BOX, automatic=False, applied=["description"], pressed_by=actors.admin.id
    )

    events = await history_of_tag(temp_db, await only_admin(access, actors), TAG)

    assert sorted(one.box_id or "" for one in events if one.kind == "enriched") == sorted(
        [BOX, other]
    )


async def test_a_second_ask_that_filled_nothing_says_it_checked(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_tag(temp_db)
    await link_tag(temp_db)
    moments = iter([LINKED_AT, LINKED_AT + A_DAY])
    boxes = StashBoxService(
        temp_db,
        SecretStore(temp_db),
        None,  # type: ignore[arg-type]
        clock=lambda: float(next(moments)),
    )
    for _ in range(2):
        await boxes.record_enrichment(
            Subject.TAG, TAG, BOX, automatic=False, pressed_by=actors.admin.id
        )

    events = await history_of_tag(temp_db, await only_admin(access, actors), TAG)

    assert [one.what for one in events if one.kind == "enriched"] == [
        "You linked the Tag poolside to StashDB",
        "You asked StashDB about the Tag poolside again and nothing was new",
    ]


def said_of(events: Sequence[Event]) -> str:
    said = [one.what for one in events if one.kind == "enriched"]
    assert len(said) == 1
    return said[0]


async def test_the_tag_names_itself_in_its_own_first_line(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_tag(temp_db)

    arrived = (await history_of_tag(temp_db, actors.admin, TAG))[0]

    assert [(one.kind, one.id, one.name) for one in arrived.links] == [("tag", TAG, "poolside")]


async def test_a_tag_that_is_not_there_has_no_history(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    assert await history_of_tag(temp_db, actors.admin, MISSING) == []


async def test_each_source_says_who_put_the_tag_on_and_which_of_the_three_ways(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_tag(temp_db)
    for index, source in enumerate((None, "stash_box", "something_later")):
        await tag_a_file(
            temp_db,
            f"01HX000000000000000000072{index}",
            source=source,
            at=PUT_AT + index * A_DAY,
        )

    said = {
        event.what: (event.actor, event.actor_name, event.via)
        for event in await history_of_tag(temp_db, actors.admin, TAG)
        if event.kind == "tagged"
    }

    assert said == {
        "The Tag poolside was added to 01HX0000000000000000000720.mp4": (
            Actor.SOMEBODY,
            None,
            None,
        ),
        "A stash-box added the Tag poolside to 01HX0000000000000000000721.mp4": (
            Actor.STASH_BOX,
            None,
            "stash",
        ),
        "Sift added the Tag poolside to 01HX0000000000000000000722.mp4": (Actor.SIFT, "Sift", None),
    }


async def test_files_put_on_one_day_are_one_line_and_not_one_line_each(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_tag(temp_db)
    for index in range(3):
        await tag_a_file(temp_db, f"01HX000000000000000000073{index}", source=None, at=PUT_AT)

    tagged = [
        one for one in await history_of_tag(temp_db, actors.admin, TAG) if one.kind == "tagged"
    ]

    assert [one.what for one in tagged] == ["The Tag poolside was added to 3 files"]


async def test_a_tag_put_on_before_the_moment_was_recorded_has_no_time(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_tag(temp_db)
    await tag_a_file(temp_db, "01HX0000000000000000000740", source=None, at=None)

    tagged = next(
        one for one in await history_of_tag(temp_db, actors.admin, TAG) if one.kind == "tagged"
    )

    assert tagged.at is None


async def test_a_library_with_no_stash_boxes_still_has_a_tag_history(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_tag(temp_db)
    for table in ("tag_stash_box_links", "site_stash_box_links"):
        await temp_db.execute(f"DROP TABLE {table}")  # nosemgrep: sift-no-string-built-sql

    assert [one.kind for one in await history_of_tag(temp_db, actors.admin, TAG)] == ["added"]


async def test_who_a_tag_was_kept_from_is_an_admins_to_read(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_tag(temp_db)
    await grant(temp_db, "tag", TAG, user_id=actors.guest.id, effect="restrict")

    admin = await history_of_tag(temp_db, await only_admin(access, actors), TAG)
    guest = await history_of_tag(temp_db, actors.guest, TAG)

    assert [one.kind for one in admin] == ["added", "shared"]
    assert admin[-1].what.startswith("The Tag poolside was kept private from guest ")
    assert [one.kind for one in guest] == ["added"]


async def test_a_site_with_no_moment_on_its_row_still_has_no_arrival_line(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_site(temp_db)
    await make_username(temp_db)

    events = await history_of_site(temp_db, actors.admin, SITE)

    assert [one.kind for one in events] == ["filed"]
    assert events[0].what == "The username harlowquin was added to Studio"


async def test_a_site_that_knows_when_it_appeared_says_so_and_says_who_made_it(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_site(temp_db)
    await temp_db.execute(
        "UPDATE sites SET created_at = ?, created_by_kind = 'sift' WHERE id = ?",
        (MADE_AT - 60, SITE),
    )
    await make_username(temp_db)

    events = await history_of_site(temp_db, actors.admin, SITE)

    assert [one.kind for one in events] == ["added", "filed"]
    assert events[0].what == "Sift added the Site Studio to the library"
    assert events[0].actor is Actor.SIFT


async def test_a_site_that_is_not_there_has_no_history(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    assert await history_of_site(temp_db, actors.admin, MISSING) == []


async def test_usernames_added_on_one_day_are_counted_together(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_site(temp_db)
    await make_username(temp_db, "01HX0000000000000000000750", name="one")
    await make_username(temp_db, "01HX0000000000000000000751", name="two")

    events = await history_of_site(temp_db, actors.admin, SITE)

    assert [one.what for one in events] == ["The usernames one and two were added to Studio"]


async def test_the_usernames_a_site_gained_are_named_and_each_is_the_way_to_who_it_is(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_site(temp_db)
    await temp_db.execute(
        "INSERT INTO people (id, name, created_at) VALUES ('01HX0000000000000000000790', ?, ?)",
        ("Neve Alder", MADE_AT),
    )
    for number in range(8):
        await make_username(temp_db, f"01HX00000000000000000007{60 + number}", name=f"name{number}")
    await temp_db.execute(
        "UPDATE usernames SET person_id = '01HX0000000000000000000790' WHERE name = 'name0'"
    )
    await make_username(temp_db, "01HX0000000000000000000770", name="")

    (line,) = await history_of_site(temp_db, actors.admin, SITE)

    assert line.what == (
        "The usernames name0, name1, name2, name3, name4 and 3 more were added to Studio"
    )
    shown = [one for one in line.pieces if one.kind == "username"]
    assert [one.text for one in shown] == [f"name{number}" for number in range(5)]
    assert shown[0].href == "/people/01HX0000000000000000000790"
    assert shown[1].href == "/browse?username=01HX0000000000000000000761"
    (rest,) = [one for one in line.pieces if one.rest]
    assert rest.text == "3 more"
    assert [one.text for one in rest.rest if one.kind == "username"] == ["name5", "name6", "name7"]
    assert line.detail == ()


async def test_a_site_whose_only_row_is_the_blank_one_says_no_username_was_added(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_site(temp_db)
    await make_username(temp_db, name="")

    assert await history_of_site(temp_db, actors.admin, SITE) == []


async def test_each_source_says_who_filed_files_under_the_site(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_site(temp_db)
    await make_username(temp_db)
    for index, source in enumerate((None, "stash_box", "folder", "something_later")):
        await file_a_file(
            temp_db,
            f"01HX000000000000000000076{index}",
            source=source,
            at=PUT_AT + index * A_DAY,
        )

    said = {
        event.what: (event.actor, event.actor_name, event.via)
        for event in await history_of_site(temp_db, actors.admin, SITE)
        if event.kind == "filed" and not any(one.kind == "username" for one in event.links)
    }

    assert said == {
        "01HX0000000000000000000760.mp4 was filed under Studio": (Actor.SOMEBODY, None, None),
        "A stash-box filed 01HX0000000000000000000761.mp4 under Studio": (
            Actor.STASH_BOX,
            None,
            "stash",
        ),
        "Sift filed 01HX0000000000000000000762.mp4 under Studio from folder names": (
            Actor.SIFT,
            "Sift",
            "folder",
        ),
        "Sift filed 01HX0000000000000000000763.mp4 under Studio": (Actor.SIFT, "Sift", None),
    }


async def test_a_site_carries_its_stash_box_link_and_its_sharing(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_site(temp_db)
    await link_site(temp_db)
    await grant(temp_db, "site", SITE, user_id=actors.guest.id)

    events = await history_of_site(temp_db, await only_admin(access, actors), SITE)

    assert [(one.kind, one.at, one.via) for one in events] == [
        ("enriched", LINKED_AT, "stash"),
        ("shared", SHARED_AT, None),
    ]
    guest = await history_of_site(temp_db, actors.guest, SITE)
    assert [one.kind for one in guest] == ["enriched"]


async def test_a_library_with_no_stash_boxes_still_has_a_site_history(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_site(temp_db)
    await make_username(temp_db)
    for table in ("tag_stash_box_links", "site_stash_box_links"):
        await temp_db.execute(f"DROP TABLE {table}")  # nosemgrep: sift-no-string-built-sql

    assert [one.kind for one in await history_of_site(temp_db, actors.admin, SITE)] == ["filed"]


async def test_a_shelf_says_it_was_made_and_by_you_when_it_was_yours(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_collection(temp_db, owner=actors.admin.id)

    events = await history_of_collection(temp_db, actors.admin, COLLECTION)

    assert [(one.kind, one.at, one.actor, one.what) for one in events] == [
        ("added", MADE_AT, Actor.YOU, "You created the Collection Best of")
    ]
    assert [(one.kind, one.id) for one in events[0].links] == [("collection", COLLECTION)]


async def test_a_shelf_somebody_else_made_names_nobody(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_collection(temp_db, owner=actors.admin.id)

    made = (await history_of_collection(temp_db, actors.guest, COLLECTION))[0]

    assert (made.actor, made.actor_name) == (Actor.ANOTHER_USER, None)


async def test_a_shelf_with_no_owner_at_all_names_nobody(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_collection(temp_db, owner=None)

    made = (await history_of_collection(temp_db, actors.admin, COLLECTION))[0]

    assert made.actor is Actor.SOMEBODY


async def test_a_file_whose_only_copy_is_missing_is_named_where_it_was_put_in_a_shelf(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    first, twin = "01HX0000000000000000000781", "01HX0000000000000000000782"
    await make_collection(temp_db, owner=actors.admin.id)
    for asset_id, name, status in ((first, "tide.mp4", "missing"), (twin, "twin.mp4", "present")):
        await make_file(temp_db, asset_id)
        await unname(temp_db, asset_id, name, status=status)
        await temp_db.execute(
            "INSERT INTO collection_items (collection_id, asset_id, added_at) VALUES (?, ?, ?)",
            (COLLECTION, asset_id, PUT_AT),
        )

    _made, added = await history_of_collection(temp_db, actors.admin, COLLECTION)

    assert added.what == "tide.mp4 and twin.mp4 were added to the Collection Best of"


async def test_a_shelf_that_is_not_there_has_no_history(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    assert await history_of_collection(temp_db, actors.admin, MISSING) == []


async def test_a_shelfs_sharing_is_an_admins_to_read(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_collection(temp_db, owner=actors.admin.id)
    await grant(temp_db, "collection", COLLECTION, user_id=actors.guest.id)

    admin = await history_of_collection(temp_db, await only_admin(access, actors), COLLECTION)
    guest = await history_of_collection(temp_db, actors.guest, COLLECTION)

    assert [one.kind for one in admin] == ["added", "shared"]
    assert [one.kind for one in guest] == ["added"]


@pytest.mark.parametrize(
    ("origin", "actor", "said"),
    [
        ("manual", Actor.SOMEBODY, "The Photo Set Pool shoot was created"),
        ("download", Actor.SIFT, "Sift created the Photo Set Pool shoot from a download"),
        ("folder", Actor.SIFT, "Sift created the Photo Set Pool shoot from a folder"),
        ("archive", Actor.SIFT, "Sift created the Photo Set Pool shoot from a .zip file"),
    ],
)
async def test_how_a_photo_set_was_made_is_the_first_line(
    temp_db: Database,
    access: Repository,
    actors: Actors,
    origin: str,
    actor: Actor,
    said: str,
) -> None:
    await make_photo_set(temp_db, origin=origin)

    made = (await history_of_photo_set(temp_db, actors.admin, PHOTO_SET))[0]

    assert (made.kind, made.at, made.actor, made.what) == ("added", MADE_AT, actor, said)
    assert made.actor_name == ("Sift" if actor is Actor.SIFT else None)


async def test_a_photo_set_made_from_a_folder_names_the_folder_where_it_may_be_seen(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_photo_set(temp_db, origin="folder")
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES ('root-s', 'L', '/l', 0)"
    )
    await temp_db.execute(
        "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
        " VALUES ('folder-beach', 'root-s', NULL, 'Beach days', 'Beach days')"
    )
    await temp_db.execute(
        "UPDATE photo_sets SET folder_id = 'folder-beach' WHERE id = ?", (PHOTO_SET,)
    )

    made = (await history_of_photo_set(temp_db, actors.admin, PHOTO_SET, access=access))[0]
    assert made.what == "Sift created the Photo Set Pool shoot from the folder Beach days"
    assert ("folder", "folder-beach", "Beach days", "/browse?in=folder-beach") in [
        (one.kind, one.id, one.name, one.href) for one in made.links
    ]

    unseen = (await history_of_photo_set(temp_db, actors.guest, PHOTO_SET, access=access))[0]
    assert unseen.what.endswith(" from a folder")

    await temp_db.execute("DELETE FROM folders WHERE id = 'folder-beach'")
    made = (await history_of_photo_set(temp_db, actors.admin, PHOTO_SET, access=access))[0]
    assert made.what == "Sift created the Photo Set Pool shoot from a folder"


async def test_a_photo_set_names_itself(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_photo_set(temp_db)

    made = (await history_of_photo_set(temp_db, actors.admin, PHOTO_SET))[0]

    assert [(one.kind, one.id, one.name) for one in made.links] == [
        ("photo_set", PHOTO_SET, "Pool shoot")
    ]


async def test_a_photo_set_that_is_not_there_has_no_history(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    assert await history_of_photo_set(temp_db, actors.admin, MISSING) == []


async def test_a_photo_sets_sharing_is_an_admins_to_read(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_photo_set(temp_db)
    await grant(temp_db, "photo_set", PHOTO_SET, user_id=actors.guest.id)

    admin = await history_of_photo_set(temp_db, await only_admin(access, actors), PHOTO_SET)
    guest = await history_of_photo_set(temp_db, actors.guest, PHOTO_SET)

    assert [one.kind for one in admin] == ["added", "shared"]
    assert [one.kind for one in guest] == ["added"]


async def test_the_cap_keeps_the_newest_so_a_long_thread_loses_its_beginning(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_tag(temp_db)
    for index in range(3):
        await tag_a_file(
            temp_db, f"01HX000000000000000000078{index}", source=None, at=PUT_AT + index * A_DAY
        )

    events = await history_of_tag(temp_db, actors.admin, TAG, limit=2)

    assert len(events) == 2
    assert events[-1].at == PUT_AT + 2 * A_DAY


async def test_a_limit_below_one_still_answers_with_something(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_tag(temp_db)

    assert len(await history_of_tag(temp_db, actors.admin, TAG, limit=0)) == 1


async def test_a_tags_count_is_the_way_to_the_files_it_counted(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_tag(temp_db)
    for asset_id in ("01HX0000000000000000000750", "01HX0000000000000000000751"):
        await tag_a_file(temp_db, asset_id, source=None, at=PUT_AT)

    put = next(
        one for one in await history_of_tag(temp_db, actors.admin, TAG) if one.kind == "tagged"
    )

    assert put.what == "The Tag poolside was added to 2 files"
    assert [(one.kind, one.name, one.href) for one in put.links] == [
        ("tag", "poolside", None),
        ("files", "2 files", f"/browse?tagged={TAG}~~2023-11-14"),
    ]


async def test_a_sites_count_is_the_way_to_what_is_filed_under_it(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_site(temp_db)
    await make_username(temp_db)
    for asset_id in ("01HX0000000000000000000751", "01HX0000000000000000000752"):
        await file_a_file(temp_db, asset_id, source=None, at=PUT_AT)

    filed = next(
        one
        for one in await history_of_site(temp_db, actors.admin, SITE)
        if one.kind == "filed" and any(link.kind == "files" for link in one.links)
    )

    assert filed.what == "2 files were filed under Studio"
    assert [(one.kind, one.href) for one in filed.links] == [
        ("files", f"/browse?filed={SITE}~~2023-11-14"),
        ("site", None),
    ]


async def test_a_tag_s_and_a_site_s_counts_say_only_the_files_the_reader_may_be_shown(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    shown, kept = "01HX0000000000000000000760", "01HX0000000000000000000761"
    await make_tag(temp_db)
    await tag_a_file(temp_db, shown, source=None, at=PUT_AT)
    await tag_a_file(temp_db, kept, source=None, at=PUT_AT + 1)
    await make_site(temp_db)
    await make_username(temp_db)
    for asset_id in (shown, kept):
        await temp_db.execute(
            "INSERT INTO asset_usernames (asset_id, username_id, source, decided_at)"
            " VALUES (?, ?, NULL, ?)",
            (asset_id, USERNAME, PUT_AT),
        )
    await make_username(temp_db, "01HX0000000000000000000707", name="quillmoss")
    await temp_db.execute(
        "INSERT INTO asset_usernames (asset_id, username_id, source, decided_at)"
        " VALUES (?, ?, NULL, ?)",
        (kept, "01HX0000000000000000000707", PUT_AT),
    )
    await grant(temp_db, "item", shown, user_id=actors.guest.id)

    def said(events: list[Event], kind: str) -> list[str]:
        return [
            one.what
            for one in events
            if one.kind == kind and any(link.kind == "asset" for link in one.links)
        ]

    assert said(await history_of_tag(temp_db, actors.guest, TAG), "tagged") == [
        f"The Tag poolside was added to {shown}.mp4"
    ]
    guest_site = await history_of_site(temp_db, actors.guest, SITE)
    assert said(guest_site, "filed") == [f"{shown}.mp4 was filed under Studio"]
    assert not [one for one in guest_site if "quillmoss" in one.what]
    admin_site = await history_of_site(temp_db, actors.admin, SITE)
    assert [one for one in admin_site if "quillmoss" in one.what]

    await hide(temp_db, "asset", kept, actors.admin.id)
    shut = await history_of_tag(temp_db, actors.admin, TAG)
    assert said(shut, "tagged") == [f"The Tag poolside was added to {shown}.mp4"]
    assert said(await history_of_site(temp_db, actors.admin, SITE), "filed") == [
        f"{shown}.mp4 was filed under Studio"
    ]


async def test_two_days_of_filings_open_two_different_walls(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_site(temp_db)
    await make_username(temp_db)
    for last in "12":
        one = f"01HX00000000000000000007{last}"
        await file_a_file(temp_db, f"{one}1", source="folder", at=PUT_AT)
        await file_a_file(temp_db, f"{one}2", source="folder", at=PUT_AT + A_DAY)
        await file_a_file(temp_db, f"{one}3", source=None, at=None)

    hrefs = sorted(
        link.href or ""
        for one in await history_of_site(temp_db, actors.admin, SITE)
        for link in one.links
        if link.kind == "files"
    )

    assert hrefs == sorted(
        [
            f"/browse?filed={SITE}~~",
            f"/browse?filed={SITE}~folder~2023-11-14",
            f"/browse?filed={SITE}~folder~2023-11-15",
        ]
    )


async def test_a_stash_box_line_names_its_box_in_the_address(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_tag(temp_db)
    await make_box(temp_db, name="fansdb mirror")
    for asset_id in ("01HX0000000000000000000771", "01HX0000000000000000000781"):
        await tag_a_file(temp_db, asset_id, source="stash_box", at=PUT_AT)
        await temp_db.execute(
            "INSERT INTO asset_stash_box_matches (asset_id, box_id, remote_id, payload, grade,"
            " state, found_at) VALUES (?, ?, 'remote', '{}', 'certain', 'applied', ?)",
            (asset_id, BOX, PUT_AT),
        )
    for asset_id in ("01HX0000000000000000000772", "01HX0000000000000000000782"):
        await tag_a_file(temp_db, asset_id, source="stash_box", at=PUT_AT)

    hrefs = sorted(
        link.href or ""
        for one in await history_of_tag(temp_db, actors.admin, TAG)
        for link in one.links
        if link.kind == "files"
    )

    assert hrefs == [
        f"/browse?tagged={TAG}~stash_box~2023-11-14",
        f"/browse?tagged={TAG}~stash_box~2023-11-14~fansdb%20mirror",
    ]
    said = sorted(one.what for one in await history_of_tag(temp_db, actors.admin, TAG))
    assert "fansdb mirror added the Tag poolside to 2 files" in said


def test_the_filing_box_is_the_history_box() -> None:
    import re

    from sift.kernel.access import constraints, history

    def folded(text: str) -> str:
        return re.sub(r"\s+", " ", text).strip()

    expression = folded(history.BOX_OF_A_ROW)
    assert folded(constraints._BOX_OF_THE_ROW) == expression
    for key in ("filed_under_box", "tagged_with_box", "named_as_box"):
        assert expression in folded(constraints.PREDICATES[key])


async def test_a_box_that_was_overruled_about_a_tag_says_which_field_was_kept(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_tag(temp_db)
    await make_box(temp_db)
    await temp_db.execute(
        "INSERT INTO stash_box_kept (subject, local_id, box_id, key, mine, theirs, decided_at)"
        " VALUES ('tag', ?, ?, 'description', 'mine', 'theirs', ?)",
        (TAG, BOX, LINKED_AT),
    )

    kept = next(
        one for one in await history_of_tag(temp_db, actors.admin, TAG) if one.kind == "kept_mine"
    )

    assert kept.what == "The Tag poolside's description, mine, was kept over StashDB's theirs"


async def test_a_receipt_about_a_tag_is_on_the_tag_s_thread_with_its_undo(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_tag(temp_db)
    await temp_db.execute(
        "INSERT INTO workbench_decisions (id, queue, user_id, title, detail, payload, decided_at)"
        " VALUES ('01HX0000000000000000000780', 'filenames', NULL, 'Tagged 12 files poolside',"
        " '', '', ?)",
        (PUT_AT,),
    )
    await temp_db.execute(
        "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id, name)"
        " VALUES ('01HX0000000000000000000780', 'tag', ?, 'poolside')",
        (TAG,),
    )

    decided = [
        one for one in await history_of_tag(temp_db, actors.admin, TAG) if one.kind == "decided"
    ]

    assert [one.what for one in decided] == ["Tagged 12 files poolside"]
    assert decided[0].undo is not None


async def test_a_receipt_s_undo_is_withheld_where_its_queue_can_never_take_one_back(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_tag(temp_db)
    await temp_db.execute(
        "INSERT INTO workbench_decisions (id, queue, user_id, title, detail, payload, decided_at)"
        " VALUES ('01HX0000000000000000000781', 'released', NULL, 'Released 3 copies', '', '', ?)",
        (PUT_AT,),
    )
    await temp_db.execute(
        "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id, name)"
        " VALUES ('01HX0000000000000000000781', 'tag', ?, 'poolside')",
        (TAG,),
    )

    decided = next(
        one
        for one in await history_of_tag(temp_db, actors.admin, TAG, final_queues=["released"])
        if one.kind == "decided"
    )

    assert decided.undo is None


async def test_a_merge_read_on_the_survivor_names_what_was_merged_in(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_tag(temp_db)
    other = "01HX0000000000000000000709"
    async with temp_db.write() as connection:
        await record_event(
            connection,
            actor=ActorOf.user(actors.admin.id),
            verb="merged",
            subject=LedgerSubject(kind="tag", id=other, name="seaside"),
            object=Object(kind="tag", id=TAG, name="poolside"),
        )

    events = await history_of_tag(temp_db, await only_admin(access, actors), TAG)

    merged = [one for one in events if "merged" in one.what]
    assert [one.what for one in merged] == ["You merged seaside into poolside"]


async def test_a_deleted_file_is_on_the_thread_of_a_person_it_was_on(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    person, clip = "01HX0000000000000000000720", "01HX0000000000000000000721"
    await temp_db.execute(
        "INSERT INTO people (id, name, created_at) VALUES (?, 'Ada Lumen', ?)", (person, MADE_AT)
    )
    async with temp_db.write() as connection:
        await record_event(
            connection,
            actor=ActorOf.user(actors.admin.id),
            verb="deleted",
            subject=[
                LedgerSubject(kind="asset", id=clip, name="beach-day.mp4"),
                LedgerSubject(kind="person", id=person, name="Ada Lumen"),
            ],
        )
    admin = await only_admin(access, actors)

    assert [one.verb for one in await events_of_entity(temp_db, admin, "person", person)] == [
        "deleted"
    ]
    lines = [
        one for one in await history_of_person(temp_db, admin, person) if one.kind == "deleted"
    ]
    assert len(lines) == 1
    assert "beach-day.mp4" in lines[0].what
    assert [(link.id, link.gone) for link in lines[0].links] == [
        (clip, True),
        (person, False),
    ]


async def test_a_tag_and_a_site_count_their_files_where_the_stash_box_tables_are_not(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_tag(temp_db)
    await make_site(temp_db)
    await make_username(temp_db)
    for index in range(3):
        await tag_a_file(temp_db, f"01HX000000000000000000075{index}", source=None, at=PUT_AT)
    await file_a_file(temp_db, "01HX0000000000000000000760", source=None, at=PUT_AT)
    await temp_db.execute("DROP TABLE asset_stash_box_matches")

    tagged = [one.what for one in await history_of_tag(temp_db, actors.admin, TAG)]
    filed = [one.what for one in await history_of_site(temp_db, actors.admin, SITE)]

    assert "The Tag poolside was added to 3 files" in tagged
    assert "01HX0000000000000000000760.mp4 was filed under Studio" in filed


SONG = "01HX0000000000000000000770"


async def make_song(
    database: Database, *, kind: str | None, via: str | None, user: str | None
) -> None:
    await database.execute(
        "INSERT INTO songs (id, name, created_at, created_by_kind, created_by_via,"
        " created_by_user_id) VALUES (?, 'Tidewater', ?, ?, ?, ?)",
        (SONG, MADE_AT, kind, via, user),
    )


async def name_song_on(
    database: Database, asset_id: str, *, source: str | None, at: int, came_from: str | None = None
) -> None:
    await make_file(database, asset_id)
    await database.execute(
        "UPDATE asset_locations SET filename = ? WHERE asset_id = ?",
        (f"{asset_id[-3:]}.mp4", asset_id),
    )
    await database.execute(
        "INSERT INTO song_files (asset_id, song_id, source, from_asset_id, added_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (asset_id, SONG, source, came_from, at),
    )


async def test_a_song_says_every_file_it_was_named_on_by_day_and_by_where_the_name_came_from(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_song(temp_db, kind="sift", via=VIA_MUSIC_LOOKUP, user=None)
    await name_song_on(temp_db, "01HX0000000000000000000781", source="acoustid", at=PUT_AT)
    await name_song_on(temp_db, "01HX0000000000000000000782", source="acoustid", at=PUT_AT + 9)
    await name_song_on(
        temp_db,
        "01HX0000000000000000000783",
        source="shared",
        at=PUT_AT + 20,
        came_from="01HX0000000000000000000781",
    )
    await name_song_on(temp_db, "01HX0000000000000000000784", source=None, at=PUT_AT + 30)
    await name_song_on(temp_db, "01HX0000000000000000000785", source="acoustid", at=PUT_AT + A_DAY)

    events = await history_of_song(temp_db, actors.admin, SONG)

    made, *named = events
    assert (made.kind, made.actor) == ("added", Actor.SIFT)
    assert made.what == "Sift created the Song Tidewater from AcoustID"
    assert [(one.actor, one.what, one.at) for one in named] == [
        (
            Actor.SIFT,
            "Sift named the Song Tidewater on 781.mp4 and 782.mp4 from AcoustID",
            PUT_AT + 9,
        ),
        (
            Actor.SIFT,
            "Sift named the Song Tidewater on 783.mp4, from the same music as 781.mp4",
            PUT_AT + 20,
        ),
        (Actor.SOMEBODY, "The Song Tidewater was named on 784.mp4", PUT_AT + 30),
        (Actor.SIFT, "Sift named the Song Tidewater on 785.mp4 from AcoustID", PUT_AT + A_DAY),
    ]
    assert all(one.detail == () for one in named)


async def unname(database: Database, asset_id: str, on_disk: str, *, status: str) -> None:
    await database.execute(
        "UPDATE assets SET title = NULL, original_filename = NULL WHERE id = ?", (asset_id,)
    )
    await database.execute(
        "UPDATE asset_locations SET filename = ?, status = ? WHERE asset_id = ?",
        (on_disk, status, asset_id),
    )


@pytest.mark.parametrize("status", ["present", "missing"])
async def test_a_file_named_only_on_the_disk_is_named_in_its_song_s_line(
    temp_db: Database, access: Repository, actors: Actors, status: str
) -> None:
    first, twin = "01HX0000000000000000000781", "01HX0000000000000000000782"
    await make_song(temp_db, kind="sift", via=VIA_MUSIC_LOOKUP, user=None)
    await name_song_on(temp_db, first, source="acoustid", at=PUT_AT)
    await name_song_on(temp_db, twin, source="shared", at=PUT_AT + 9, came_from=first)
    await unname(temp_db, first, "tide.mp4", status=status)
    await unname(temp_db, twin, "twin.mp4", status=status)

    _made, *named = await history_of_song(temp_db, actors.admin, SONG)

    assert [one.what for one in named] == [
        "Sift named the Song Tidewater on tide.mp4 from AcoustID",
        "Sift named the Song Tidewater on twin.mp4, from the same music as tide.mp4",
    ]


async def test_a_day_of_many_files_on_a_song_counts_them_and_opens_to_the_newest(
    temp_db: Database, access: Repository, actors: Actors, monkeypatch: pytest.MonkeyPatch
) -> None:
    looked_up: list[str] = []

    async def noted(database: Database, asset_ids: Sequence[str]) -> dict[str, str]:
        looked_up.extend(asset_ids)
        return await files_called(database, asset_ids)

    monkeypatch.setattr(history_members, "files_called", noted)
    await make_song(temp_db, kind="sift", via=VIA_MUSIC_LOOKUP, user=None)
    for index in range(101):
        await name_song_on(
            temp_db, f"01HX00000000000000000{index:05d}", source="acoustid", at=PUT_AT
        )
    for index in range(51):
        asset_id = f"01HX00000000000000001{index:05d}"
        await name_song_on(temp_db, asset_id, source="site", at=PUT_AT + A_DAY + index)

    _made, many, fewer = await history_of_song(temp_db, actors.admin, SONG)

    assert many.what == "Sift named the Song Tidewater on 101 files from AcoustID"
    [listed] = many.detail
    assert listed.words == "The newest 100 of 101 files"
    assert len(listed.links) == 100
    assert listed.links[0].id == "01HX0000000000000000000100"
    assert fewer.what == "Sift named the Song Tidewater on 51 files from the download pages"
    [all_of_them] = fewer.detail
    assert (all_of_them.words, len(all_of_them.links)) == ("51 files", 51)
    assert len(looked_up) == 100 + 51
    assert fewer.at == PUT_AT + A_DAY + 50


@pytest.mark.parametrize(
    ("kind", "is_you", "actor"),
    [("user", True, Actor.YOU), ("user", False, Actor.ANOTHER_USER), (None, False, Actor.SOMEBODY)],
)
async def test_a_song_somebody_made_says_you_only_to_the_user_who_made_it(
    temp_db: Database,
    access: Repository,
    actors: Actors,
    kind: str | None,
    is_you: bool,
    actor: Actor,
) -> None:
    maker = actors.admin.id if is_you else actors.guest.id
    await make_song(temp_db, kind=kind, via=None, user=maker if kind else None)

    [made] = await history_of_song(temp_db, actors.admin, SONG)

    assert made.actor is actor


async def test_a_song_that_is_not_there_has_no_history_and_one_without_the_record_has_its_arrival(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    assert await history_of_song(temp_db, actors.admin, MISSING) == []
    await make_song(temp_db, kind="sift", via=VIA_MUSIC_LOOKUP, user=None)
    await name_song_on(temp_db, "01HX0000000000000000000781", source="acoustid", at=PUT_AT)
    await without_the_record(temp_db)

    assert [one.kind for one in await history_of_song(temp_db, actors.admin, SONG)] == ["added"]
