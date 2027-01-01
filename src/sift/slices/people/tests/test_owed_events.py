# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Repository
from sift.kernel.access.history_events import (
    LedgerEvent,
    events_of_asset,
    events_of_entity,
    events_recent,
)
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor, Object
from sift.kernel.vocabulary import VIA_STASH
from sift.slices.people.service import PeopleService
from sift.testing.fixtures import Actors, World

pytestmark = pytest.mark.anyio

A_PERSON = "Ilva Brennan"
A_SITE = "Larkspur"


@pytest.fixture
async def service(temp_db: Database, access: Repository) -> PeopleService:
    await temp_db.initialize_schema()
    return PeopleService(temp_db, access)


async def _a_person(temp_db: Database, name: str = A_PERSON) -> str:
    person = new_id()
    await temp_db.execute(
        "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)", (person, name)
    )
    return person


async def _a_site(temp_db: Database, name: str = A_SITE) -> str:
    site = new_id()
    await temp_db.execute("INSERT INTO sites (id, name) VALUES (?, ?)", (site, name))
    return site


async def _a_username(temp_db: Database, site_id: str, name: str = "harlowquin") -> str:
    username = new_id()
    await temp_db.execute(
        "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, ?, 0)",
        (username, site_id, name),
    )
    return username


async def _about(temp_db: Database, actors: Actors, kind: str, entity_id: str) -> list[LedgerEvent]:
    return await events_of_entity(temp_db, actors.admin, kind, entity_id)  # type: ignore[arg-type]


def _said(events: list[LedgerEvent]) -> list[tuple[str | None, str | None]]:
    return [(one.verb, one.subjects[0].name if one.subjects else None) for one in events]


async def test_an_alias_removed_says_which_name_went(
    service: PeopleService, temp_db: Database, actors: Actors
) -> None:
    person = await _a_person(temp_db)
    alias = await service.add_alias(person, "Ilva B")

    assert await service.remove_alias(person, alias.id, actor=Actor.user(actors.admin.id))

    (event,) = await _about(temp_db, actors, "person", person)
    assert event.verb == "removed"
    assert '"alias": "Ilva B"' in event.payload


async def test_a_link_removed_says_which_address_went(
    service: PeopleService, temp_db: Database, actors: Actors
) -> None:
    person = await _a_person(temp_db)
    link = await service.add_link(person, "https://example.test/ilva")
    assert link is not None

    assert await service.remove_link(person, link.id, actor=Actor.user(actors.admin.id))

    (event,) = await _about(temp_db, actors, "person", person)
    assert event.verb == "unlinked"
    assert "https://example.test/ilva" in event.payload


async def test_a_file_taken_off_a_username_names_the_username(
    service: PeopleService,
    temp_db: Database,
    access: Repository,
    world: World,
    actors: Actors,
) -> None:
    site = await _a_site(temp_db)
    username = await _a_username(temp_db, site)
    await temp_db.execute(
        "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)", (world.solo, username)
    )

    assert await service.unfile_from_username(
        world.solo, username, actor=Actor.user(actors.admin.id)
    )

    (event,) = await events_of_asset(temp_db, actors.admin, world.solo)
    assert (event.verb, event.object) is not None
    assert event.verb == "unlinked"
    assert event.object is not None and event.object.name == "harlowquin"


async def test_taking_a_file_off_a_username_it_is_not_on_records_nothing(
    service: PeopleService,
    temp_db: Database,
    access: Repository,
    world: World,
    actors: Actors,
) -> None:
    site = await _a_site(temp_db)
    username = await _a_username(temp_db, site)

    assert not await service.unfile_from_username(
        world.solo, username, actor=Actor.user(actors.admin.id)
    )
    assert await events_of_asset(temp_db, actors.admin, world.solo) == []


async def test_a_username_detached_names_the_person_it_was_joined_to(
    service: PeopleService, temp_db: Database, actors: Actors
) -> None:
    person = await _a_person(temp_db)
    site = await _a_site(temp_db)
    username = await _a_username(temp_db, site)
    await service.attach_username(
        username, person_id=person, as_alias=False, actor=Actor.user(actors.admin.id)
    )

    assert await service.detach_username(username, actor=Actor.user(actors.admin.id))

    events = await _about(temp_db, actors, "username", username)
    assert [one.verb for one in events] == ["unlinked", "linked"]
    assert all(one.object is not None and one.object.name == A_PERSON for one in events)


async def test_a_username_joined_and_taken_off_is_on_the_persons_own_thread(
    service: PeopleService, temp_db: Database, actors: Actors
) -> None:
    person = await _a_person(temp_db)
    site = await _a_site(temp_db)
    username = await _a_username(temp_db, site)

    await service.attach_username(
        username, person_id=person, as_alias=False, actor=Actor.user(actors.admin.id)
    )
    await service.detach_username(username, actor=Actor.user(actors.admin.id))

    on_their_thread = await _about(temp_db, actors, "person", person)
    assert sorted(one.verb or "" for one in on_their_thread) == ["linked", "unlinked"]
    assert all(one.object is not None and one.object.id == person for one in on_their_thread)


async def test_a_sites_addresses_saved_whole_say_what_it_ended_up_with(
    service: PeopleService, temp_db: Database, actors: Actors
) -> None:
    site = await _a_site(temp_db)

    await service.set_site_links(
        site, ["https://larkspur.test", "https://mirror.test"], actor=Actor.user(actors.admin.id)
    )

    (event,) = await _about(temp_db, actors, "site", site)
    assert event.verb == "edited"
    assert "https://mirror.test" in event.payload


async def test_a_sites_record_saved_whole_says_what_it_ended_up_with(
    service: PeopleService, temp_db: Database, actors: Actors
) -> None:
    site = await _a_site(temp_db)

    await service.set_site_record(
        site, aliases=["Larkspur Studios"], parent=None, actor=Actor.user(actors.admin.id)
    )

    (event,) = await _about(temp_db, actors, "site", site)
    assert event.verb == "edited"
    assert "Larkspur Studios" in event.payload


async def test_a_sites_record_save_names_only_what_moved(
    service: PeopleService, temp_db: Database, actors: Actors
) -> None:
    site = await _a_site(temp_db)
    admin = Actor.user(actors.admin.id)

    await service.set_site_record(site, aliases=["Larkspur Studios"], parent=None, actor=admin)
    await service.set_site_record(site, aliases=["Larkspur Studios"], parent=None, actor=admin)

    (event,) = await _about(temp_db, actors, "site", site)
    assert json.loads(event.payload) == {"aliases": ["Larkspur Studios"]}


async def test_a_sites_details_saved_leave_a_line(
    service: PeopleService, temp_db: Database, actors: Actors
) -> None:
    site = await _a_site(temp_db)

    assert await service.update_site_details(site, "a note", actor=Actor.user(actors.admin.id))

    assert _said(await events_recent(temp_db, actors.admin)) == [("edited", A_SITE)]


async def test_a_record_filled_from_a_box_leaves_the_event_to_the_run(
    service: PeopleService, temp_db: Database, actors: Actors
) -> None:
    person = await _a_person(temp_db)

    assert await service.merge_person_record(person, details="From a box", actor=Actor.box("b1"))

    assert [one.verb for one in await _about(temp_db, actors, "person", person)] == []


async def test_a_sites_record_filled_from_a_box_leaves_the_event_to_the_run(
    service: PeopleService, temp_db: Database, actors: Actors
) -> None:
    site = await _a_site(temp_db)

    assert await service.merge_site_record(site, details="From a box", actor=Actor.box("b1"))

    assert [one.verb for one in await _about(temp_db, actors, "site", site)] == []


async def test_a_persons_cover_names_the_picture_it_was_set_to(
    service: PeopleService,
    temp_db: Database,
    access: Repository,
    world: World,
    actors: Actors,
) -> None:
    person = await _a_person(temp_db)

    assert await service.set_person_cover(person, world.solo, actor=Actor.user(actors.admin.id))

    (event,) = await _about(temp_db, actors, "person", person)
    assert event.verb == "edited"
    assert event.object is not None and event.object.id == world.solo


async def test_a_persons_cover_is_on_the_PICTURES_own_pane_too(
    service: PeopleService,
    temp_db: Database,
    access: Repository,
    world: World,
    actors: Actors,
) -> None:
    person = await _a_person(temp_db)

    await service.set_person_cover(person, world.solo, actor=Actor.user(actors.admin.id))

    assert [one.verb for one in await events_of_asset(temp_db, actors.admin, world.solo)] == [
        "edited"
    ]


async def test_a_cover_cleared_names_no_picture(
    service: PeopleService, temp_db: Database, actors: Actors
) -> None:
    person = await _a_person(temp_db)

    await service.set_person_cover(person, None, actor=Actor.user(actors.admin.id))

    (event,) = await _about(temp_db, actors, "person", person)
    assert event.object is None
    assert json.loads(event.payload) == {"cover": "none"}


async def test_a_picture_sent_in_as_a_cover_says_so(
    service: PeopleService, temp_db: Database, actors: Actors
) -> None:
    person = await _a_person(temp_db)

    await service.set_person_cover(person, None, None, "upload-1", actor=Actor.sift(VIA_STASH))

    (event,) = await _about(temp_db, actors, "person", person)
    assert event.object is None
    assert json.loads(event.payload) == {"cover": "picture"}


async def test_a_picture_a_box_supplied_names_the_box(
    service: PeopleService, temp_db: Database, actors: Actors
) -> None:
    person = await _a_person(temp_db)
    site = await _a_site(temp_db)

    await service.set_person_cover(
        person,
        None,
        None,
        "upload-1",
        actor=Actor.user(actors.admin.id),
        box=Object(kind="box", id="b1", name="Boxone"),
    )
    await service.set_site_cover(
        site, None, None, "upload-2", actor=Actor.sift(VIA_STASH), box=Object(kind="box", id="b1")
    )

    (event,) = await _about(temp_db, actors, "person", person)
    assert (event.actor_kind, event.actor_id) == ("user", actors.admin.id)
    assert json.loads(event.payload) == {"cover": "picture", "box": "Boxone", "box_id": "b1"}
    (on_site,) = await _about(temp_db, actors, "site", site)
    assert json.loads(on_site.payload) == {"cover": "picture", "box_id": "b1"}


async def test_a_sites_cover_names_the_picture_it_was_set_to(
    service: PeopleService,
    temp_db: Database,
    access: Repository,
    world: World,
    actors: Actors,
) -> None:
    site = await _a_site(temp_db)

    assert await service.set_site_cover(site, world.solo, actor=Actor.user(actors.admin.id))

    (event,) = await _about(temp_db, actors, "site", site)
    assert event.verb == "edited"
    assert event.object is not None and event.object.id == world.solo


async def _thought(database: Database, subject_id: str) -> list[tuple[str, str, object, object]]:
    rows = await database.fetch_all(
        "SELECT subject_kind, kind, before, after FROM opinions WHERE subject_id = ? ORDER BY id",
        (subject_id,),
    )
    return [
        (str(row["subject_kind"]), str(row["kind"]), row["before"], row["after"]) for row in rows
    ]


async def test_hearting_a_person_says_what_the_heart_was(
    service: PeopleService, temp_db: Database, actors: Actors
) -> None:
    person = await _a_person(temp_db)

    await service.set_person_favorite(person, actors.admin.id, True)
    await service.set_person_favorite(person, actors.admin.id, False)

    assert await _thought(temp_db, person) == [
        ("person", "favorite", None, 1),
        ("person", "favorite", 1, 0),
    ]


async def test_rating_a_person_says_what_the_stars_were(
    service: PeopleService, temp_db: Database, actors: Actors
) -> None:
    person = await _a_person(temp_db)

    await service.set_person_rating(person, actors.admin.id, 7)
    await service.set_person_rating(person, actors.admin.id, 9)
    await service.set_person_rating(person, actors.admin.id, None)

    assert await _thought(temp_db, person) == [
        ("person", "rating", None, 7),
        ("person", "rating", 7, 9),
        ("person", "rating", 9, None),
    ]


async def test_hiding_somebody_and_bringing_them_back_both_leave_a_row(
    service: PeopleService, temp_db: Database, actors: Actors
) -> None:
    person = await _a_person(temp_db)

    await service.set_person_vault(actors.admin, person, vault=True)
    await service.set_person_vault(actors.admin, person, vault=False)

    assert await _thought(temp_db, person) == [
        ("person", "hide", None, 1),
        ("person", "hide", 1, 0),
    ]


async def test_saving_a_persons_record_is_not_a_decision_about_hiding_them(
    service: PeopleService, temp_db: Database, actors: Actors
) -> None:
    person = await _a_person(temp_db)

    await service.update_person(actors.admin, person, A_PERSON, vault=False, notes=None)

    assert await _thought(temp_db, person) == []


async def test_saving_a_persons_record_names_the_fields_the_save_moved(
    service: PeopleService, temp_db: Database, actors: Actors
) -> None:
    person = await _a_person(temp_db)
    await service.update_person(
        actors.admin, person, A_PERSON, vault=False, notes="typed", record={"country": "UA"}
    )
    await service.update_person(
        actors.admin, person, A_PERSON, vault=False, notes="typed", record={"country": "UA"}
    )

    edits = [one for one in await _about(temp_db, actors, "person", person) if one.verb == "edited"]

    assert [json.loads(one.payload) if one.payload else None for one in edits] == [
        None,
        {"fields": [{"field": "country"}, {"field": "details"}]},
    ]


async def test_hearting_a_site_says_what_the_heart_was(
    service: PeopleService, temp_db: Database, actors: Actors
) -> None:
    site = await _a_site(temp_db)

    await service.set_site_favorite(site, actors.admin.id, True)

    assert await _thought(temp_db, site) == [("site", "favorite", None, 1)]


async def test_rating_a_site_says_what_the_stars_were(
    service: PeopleService, temp_db: Database, actors: Actors
) -> None:
    site = await _a_site(temp_db)

    await service.set_site_rating(site, actors.admin.id, 4)
    await service.set_site_rating(site, actors.admin.id, 6)

    assert await _thought(temp_db, site) == [
        ("site", "rating", None, 4),
        ("site", "rating", 4, 6),
    ]


async def test_hiding_a_site_and_bringing_it_back_both_leave_a_row(
    service: PeopleService, temp_db: Database, actors: Actors
) -> None:
    site = await _a_site(temp_db)

    assert await service.set_site_vault(actors.admin, site, vault=True) is True
    assert await service.set_site_vault(actors.admin, site, vault=False) is True

    assert await _thought(temp_db, site) == [
        ("site", "hide", None, 1),
        ("site", "hide", 1, 0),
    ]


async def test_one_users_opinion_of_a_person_is_not_anothers(
    service: PeopleService, temp_db: Database, actors: Actors
) -> None:
    person = await _a_person(temp_db)

    await service.set_person_favorite(person, actors.admin.id, True)
    await service.set_person_favorite(person, actors.guest.id, True)

    rows = await temp_db.fetch_all(
        "SELECT user_id FROM opinions WHERE subject_id = ? ORDER BY id", (person,)
    )
    assert [str(row["user_id"]) for row in rows] == [actors.admin.id, actors.guest.id]


async def test_what_is_done_to_a_person_or_site_that_is_not_there_answers_false_and_says_nothing(
    service: PeopleService, temp_db: Database, actors: Actors
) -> None:
    gone = new_id()
    by = Actor.user(actors.admin.id)

    assert not await service.delete_person(actors.admin, gone)
    assert not await service.delete_site(actors.admin, gone)
    assert not await service.set_person_cover(gone, None, actor=by)
    assert not await service.set_site_cover(gone, None, actor=by)
    assert not await service.update_site_details(gone, "a note", actor=by)

    assert await events_recent(temp_db, actors.admin) == []


async def test_asking_for_the_facts_of_no_usernames_reads_nothing(service: PeopleService) -> None:
    assert await service.username_facts([]) == {}


def test_a_write_by_a_pass_of_sifts_tells_nobody_extra() -> None:
    from sift.kernel.audience import NOBODY, Audience
    from sift.slices.people.service import _and_the_actor

    assert _and_the_actor(NOBODY, Actor.user("acct-1")).users == frozenset({"acct-1"})
    told = Audience.of_user("acct-2")
    assert _and_the_actor(told, Actor.sift("folder")) == told
