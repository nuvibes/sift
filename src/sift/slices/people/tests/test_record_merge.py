# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.kernel.access import Repository
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor
from sift.slices.people.service import PeopleService

pytestmark = pytest.mark.anyio


@pytest.fixture
async def service(temp_db: Database, access: Repository) -> PeopleService:
    await temp_db.initialize_schema()
    return PeopleService(temp_db, access)


async def _a_person(temp_db: Database) -> str:
    person = new_id()
    await temp_db.execute(
        "INSERT INTO people (id, name, notes, birth_date, country, created_at)"
        " VALUES (?, 'Jane', 'a note', '1990-01-01', 'US', 0)",
        (person,),
    )
    return person


async def _a_site(temp_db: Database) -> str:
    site = new_id()
    await temp_db.execute(
        "INSERT INTO sites (id, name, kind, notes) VALUES (?, 'SomeSite', 'site', 'a note')",
        (site,),
    )
    return site


async def test_a_persons_record_is_written_a_field_at_a_time(
    service: PeopleService, temp_db: Database
) -> None:
    person = await _a_person(temp_db)

    assert (
        await service.merge_person_record(
            person, columns={"birth_date": "1991-02-02"}, actor=Actor.sift("stash")
        )
        is True
    )

    held = await service.person_record(person)
    assert held["birth_date"] == "1991-02-02"
    assert held["country"] == "US", "a field the write did not name is left exactly as it was"


async def test_a_persons_name_and_notes_are_left_alone_unless_they_are_named(
    service: PeopleService, temp_db: Database
) -> None:
    person = await _a_person(temp_db)

    await service.merge_person_record(person, columns={"country": "GB"}, actor=Actor.sift("stash"))

    row = await temp_db.fetch_one("SELECT name, notes FROM people WHERE id = ?", (person,))
    assert row is not None
    assert (row["name"], row["notes"]) == ("Jane", "a note")


async def test_a_persons_name_is_written_when_it_is_named(
    service: PeopleService, temp_db: Database
) -> None:
    person = await _a_person(temp_db)

    await service.merge_person_record(
        person, name="Jane Doe", details="another note", actor=Actor.sift("stash")
    )

    row = await temp_db.fetch_one("SELECT name, notes FROM people WHERE id = ?", (person,))
    assert row is not None
    assert (row["name"], row["notes"]) == ("Jane Doe", "another note")


async def test_a_sites_record_is_written_a_field_at_a_time(
    service: PeopleService, temp_db: Database
) -> None:
    site = await _a_site(temp_db)

    assert (
        await service.merge_site_record(site, details="A better note.", actor=Actor.sift("stash"))
        is True
    )

    row = await temp_db.fetch_one("SELECT name, kind, notes FROM sites WHERE id = ?", (site,))
    assert row is not None
    assert row["notes"] == "A better note."
    assert (row["name"], row["kind"]) == ("SomeSite", "site"), "what it did not name is untouched"


async def test_merging_onto_something_that_is_not_there_says_so_rather_than_raising(
    service: PeopleService,
) -> None:
    gone = new_id()

    assert (
        await service.merge_person_record(
            gone, columns={"country": "US"}, actor=Actor.sift("stash")
        )
        is False
    )
    assert (
        await service.merge_site_record(gone, details="a note", actor=Actor.sift("stash")) is False
    )
