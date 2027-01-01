# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Sequence

import pytest

from sift.kernel.access import Repository, Role, Viewer, index_assets
from sift.kernel.access.sentences import username_opens
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor
from sift.kernel.workbench import ASSET
from sift.slices.people.queue import PREVIEW, UsernameQueue, join_receipt
from sift.slices.people.service import PeopleService
from sift.slices.workbench.store import Store as WorkbenchStore
from sift.testing.fixtures import World, create_user

pytestmark = pytest.mark.anyio


@pytest.fixture
async def admin(temp_db: Database, access: Repository) -> Viewer:
    await temp_db.initialize_schema()
    return await create_user(temp_db, Role.ADMIN)


@pytest.fixture
async def queue(temp_db: Database, access: Repository, admin: Viewer) -> UsernameQueue:
    return UsernameQueue(PeopleService(temp_db, access), access, touched=_nothing)


async def _nothing(asset_ids: Sequence[str]) -> None: ...


async def _a_username(temp_db: Database, name: str = "esmewrenfield") -> str:
    site_id, username_id = new_id(), new_id()
    await temp_db.execute(
        "INSERT INTO sites (id, name) VALUES (?, ?) ON CONFLICT(name) DO NOTHING",
        (site_id, "SomeSite"),
    )
    await temp_db.execute(
        "INSERT INTO usernames (id, site_id, name, created_at)"
        " VALUES (?, (SELECT id FROM sites WHERE name = 'SomeSite'), ?, 0)",
        (username_id, name),
    )
    return username_id


async def _a_person(temp_db: Database, name: str = "Neve") -> str:
    person = new_id()
    await temp_db.execute(
        "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)", (person, name)
    )
    return person


async def _already_answered(temp_db: Database, username_id: str) -> None:
    person = await _a_person(temp_db, "Someone Already Here")
    await temp_db.execute("UPDATE usernames SET person_id = ? WHERE id = ?", (person, username_id))


async def _visible(
    temp_db: Database, username_id: str, asset_id: str, *, decided_at: int | None = None
) -> None:
    await temp_db.execute(
        "INSERT INTO asset_usernames (asset_id, username_id, decided_at) VALUES (?, ?, ?)"
        " ON CONFLICT(asset_id, username_id) DO NOTHING",
        (asset_id, username_id, decided_at),
    )


async def test_a_library_that_was_scanned_rather_than_downloaded_is_offered_no_panel(
    queue: UsernameQueue,
) -> None:
    assert await queue.available() is False


async def test_a_library_that_has_answered_every_username_keeps_its_panel_at_zero(
    queue: UsernameQueue, temp_db: Database, admin: Viewer
) -> None:
    username = await _a_username(temp_db)
    person = await _a_person(temp_db)
    await temp_db.execute("UPDATE usernames SET person_id = ? WHERE id = ?", (person, username))

    assert await queue.available() is True
    assert (await queue.survey(admin)).count == 0


async def test_the_card_counts_only_the_usernames_nobody_has_answered_for(
    queue: UsernameQueue, temp_db: Database, admin: Viewer, world: World
) -> None:
    await _already_answered(temp_db, str(world.username))
    waiting = await _a_username(temp_db, "esmewrenfield")
    answered = await _a_username(temp_db, "somebodyelse")
    for one in (waiting, answered):
        await _visible(temp_db, one, str(world.solo))
    person = await _a_person(temp_db)
    await temp_db.execute("UPDATE usernames SET person_id = ? WHERE id = ?", (person, answered))

    survey = await queue.survey(admin)

    assert survey.name == "usernames"
    assert survey.title == "Usernames to assign"
    assert survey.count == 1


async def test_a_username_with_no_files_under_it_is_not_waiting(
    queue: UsernameQueue, access: Repository, temp_db: Database, admin: Viewer, world: World
) -> None:
    await _already_answered(temp_db, str(world.username))
    empty = await _a_username(temp_db, "emptyname")
    held = await _a_username(temp_db, "esmewrenfield")
    await _visible(temp_db, held, str(world.solo))

    survey = await queue.survey(admin)
    wall = await access.list_usernames(admin, limit=10, unattached=True)
    everything = await access.list_usernames(admin, limit=10)

    assert survey.count == 1
    assert [one.id for one in wall.items] == [held]
    assert wall.total == 1
    assert empty in {one.id for one in everything.items}


async def test_the_picture_is_the_newest_file_filed_under_the_username(
    queue: UsernameQueue, temp_db: Database, admin: Viewer, world: World
) -> None:
    await _already_answered(temp_db, str(world.username))
    username = await _a_username(temp_db, "esmewrenfield")
    await _visible(temp_db, username, str(world.solo), decided_at=100)
    await _visible(temp_db, username, str(world.twin), decided_at=300)
    await _visible(temp_db, username, str(world.loose), decided_at=200)

    survey = await queue.survey(admin)

    assert [(one.kind, one.id, one.href) for one in survey.preview] == [
        (ASSET, str(world.twin), username_opens(username, None))
    ]


async def test_a_card_draws_no_more_stills_than_it_has_room_for(
    queue: UsernameQueue, temp_db: Database, admin: Viewer, world: World
) -> None:
    solo = str(world.solo)
    await _visible(temp_db, str(world.username), solo)
    for index in range(PREVIEW + 2):
        await _visible(temp_db, await _a_username(temp_db, f"name{index}"), solo)

    survey = await queue.survey(admin)

    assert len(survey.preview) == PREVIEW
    assert {one.id for one in survey.preview} == {solo}


async def test_no_picture_is_read_for_a_viewer_who_may_see_nothing_under_the_username(
    access: Repository, temp_db: Database, admin: Viewer, world: World
) -> None:
    username = await _a_username(temp_db, "esmewrenfield")
    await _visible(temp_db, username, str(world.solo), decided_at=100)
    guest = await create_user(temp_db, Role.GUEST)

    assert await access.newest_under_usernames(admin, [username]) == {username: str(world.solo)}
    assert await access.newest_under_usernames(guest, [username]) == {}
    assert await access.newest_under_usernames(admin, ["not an id"]) == {}


async def test_a_queue_with_nothing_waiting_counts_nothing_and_draws_nothing(
    queue: UsernameQueue, temp_db: Database, admin: Viewer
) -> None:
    username = await _a_username(temp_db)
    person = await _a_person(temp_db)
    await temp_db.execute("UPDATE usernames SET person_id = ? WHERE id = ?", (person, username))

    survey = await queue.survey(admin)

    assert survey.count == 0
    assert survey.preview == ()


async def test_one_decision_draws_the_newest_file_under_its_username(
    queue: UsernameQueue, temp_db: Database, admin: Viewer, world: World
) -> None:
    username = await _a_username(temp_db, "esmewrenfield")
    await _visible(temp_db, username, str(world.solo), decided_at=100)
    await _visible(temp_db, username, str(world.twin), decided_at=50)
    person = await _a_person(temp_db)
    await temp_db.execute("UPDATE usernames SET person_id = ? WHERE id = ?", (person, username))

    pictures = await queue.pictures_of(admin, json.dumps({"username_id": username}))

    assert [(one.id, one.href) for one in pictures] == [(str(world.solo), f"/people/{person}")]


def test_no_link_this_area_builds_names_a_page_of_the_username_s_own() -> None:
    assert username_opens("acc", None) == "/browse?username=acc"
    assert username_opens("acc", "someone") == "/people/someone"


async def test_a_decision_about_a_username_with_nothing_filed_under_it_draws_nothing(
    queue: UsernameQueue, temp_db: Database, admin: Viewer
) -> None:
    username = await _a_username(temp_db, "esmewrenfield")

    pictures = await queue.pictures_of(admin, json.dumps({"username_id": username}))

    assert pictures == ()


async def test_a_decision_naming_a_username_that_is_gone_draws_nothing(
    queue: UsernameQueue,
    admin: Viewer,
) -> None:
    pictures = await queue.pictures_of(admin, json.dumps({"username_id": new_id()}))

    assert pictures == ()


async def test_a_record_that_cannot_be_read_draws_nothing_rather_than_failing(
    queue: UsernameQueue,
    admin: Viewer,
) -> None:
    for payload in ("not json", json.dumps(["a list"]), json.dumps({})):
        assert await queue.pictures_of(admin, payload) == ()


async def test_an_undo_takes_the_join_off_and_leaves_the_person(
    queue: UsernameQueue, temp_db: Database, admin: Viewer
) -> None:
    username = await _a_username(temp_db)
    person = await _a_person(temp_db)
    await temp_db.execute("UPDATE usernames SET person_id = ? WHERE id = ?", (person, username))

    assert await queue.reverse(admin, "r1", json.dumps({"username_id": username})) is True

    row = await temp_db.fetch_one("SELECT person_id FROM usernames WHERE id = ?", (username,))
    assert row is not None and row["person_id"] is None
    assert await temp_db.fetch_one("SELECT id FROM people WHERE id = ?", (person,)) is not None


async def test_an_undo_of_a_record_that_cannot_be_read_takes_nothing_off(
    queue: UsernameQueue,
    admin: Viewer,
) -> None:
    for payload in ("not json", json.dumps({}), json.dumps({"username_id": new_id()})):
        assert await queue.reverse(admin, "r1", payload) is False


async def _joined(
    temp_db: Database, access: Repository, admin: Viewer, world: World
) -> tuple[UsernameQueue, str, str, list[list[str]]]:
    username = await _a_username(temp_db, "esmewrenfield")
    person = await _a_person(temp_db, "Neve Arbor")
    await _visible(temp_db, username, str(world.solo))
    await temp_db.execute(
        "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (str(world.twin), person)
    )
    told: list[list[str]] = []

    async def reindex(asset_ids: Sequence[str]) -> None:
        told.append(sorted(asset_ids))
        await index_assets(temp_db, asset_ids=list(asset_ids))

    service = PeopleService(temp_db, access)
    queue = UsernameQueue(service, access, touched=reindex)
    await service.attach_username(
        username,
        person_id=person,
        actor=Actor.user(admin.id),
        receipt=join_receipt(WorkbenchStore(temp_db), admin.id),
    )
    joined = [
        *await service.assets_of_username(username),
        *await service.assets_of_person(person),
    ]
    await reindex(list(dict.fromkeys(joined)))
    return queue, username, person, told


async def _the_receipt(temp_db: Database) -> tuple[str, str]:
    row = await temp_db.fetch_one(
        "SELECT id, payload FROM workbench_decisions WHERE queue = 'usernames'"
    )
    assert row is not None
    return str(row["id"]), str(row["payload"])


async def _found_by_person_for(temp_db: Database, word: str) -> set[str]:
    rows = await temp_db.fetch_all("SELECT asset_id, people FROM assets_fts")
    return {str(row["asset_id"]) for row in rows if word in str(row["people"])}


async def test_an_undo_takes_off_everything_the_join_wrote(
    temp_db: Database, access: Repository, admin: Viewer, world: World
) -> None:
    queue, username, person, told = await _joined(temp_db, access, admin, world)
    assert await _found_by_person_for(temp_db, "esmewrenfield") == {
        str(world.solo),
        str(world.twin),
    }
    receipt, payload = await _the_receipt(temp_db)

    assert await queue.reverse(admin, receipt, payload) is True

    row = await temp_db.fetch_one("SELECT person_id FROM usernames WHERE id = ?", (username,))
    assert row is not None and row["person_id"] is None
    filed = await temp_db.fetch_one(
        "SELECT 1 FROM asset_people WHERE asset_id = ? AND person_id = ?", (str(world.solo), person)
    )
    assert filed is None
    aliases = await temp_db.fetch_all(
        "SELECT alias FROM people_aliases WHERE person_id = ?", (person,)
    )
    assert aliases == []
    assert told[-1] == told[0] == sorted([str(world.solo), str(world.twin)])
    assert await _found_by_person_for(temp_db, "esmewrenfield") == set()
    verbs = await temp_db.fetch_all(
        "SELECT verb FROM workbench_decisions WHERE verb IN ('unlinked', 'removed') ORDER BY verb"
    )
    assert [str(one["verb"]) for one in verbs] == ["removed", "unlinked"]
    page = await access.list_usernames(admin, limit=10, unattached=True)
    assert username in {one.id for one in page.items}


async def test_an_alias_the_person_had_before_the_join_survives_its_undo(
    temp_db: Database, access: Repository, admin: Viewer, world: World
) -> None:
    username = await _a_username(temp_db, "esmewrenfield")
    person = await _a_person(temp_db, "Neve Arbor")
    await temp_db.execute(
        "INSERT INTO people_aliases (id, person_id, alias) VALUES (?, ?, ?)",
        (new_id(), person, "EsmeWrenfield"),
    )
    await _visible(temp_db, username, str(world.solo))
    service = PeopleService(temp_db, access)
    queue = UsernameQueue(service, access, touched=_nothing)
    await service.attach_username(
        username,
        person_id=person,
        actor=Actor.user(admin.id),
        receipt=join_receipt(WorkbenchStore(temp_db), admin.id),
    )
    receipt, payload = await _the_receipt(temp_db)
    assert json.loads(payload)["alias_id"] is None

    assert await queue.reverse(admin, receipt, payload) is True

    aliases = await temp_db.fetch_all(
        "SELECT alias FROM people_aliases WHERE person_id = ?", (person,)
    )
    assert [str(one["alias"]) for one in aliases] == ["EsmeWrenfield"]


async def test_it_says_how_many_people_already_go_by_each_spelling(
    temp_db: Database, access: Repository, admin: Viewer, world: World
) -> None:
    ambiguous = await _a_username(temp_db, "neve")
    await _a_person(temp_db, "Neve")
    await _a_person(temp_db, "neve")
    unknown = await _a_username(temp_db, "nobodyatall")
    await _visible(temp_db, ambiguous, str(world.solo))
    await _visible(temp_db, unknown, str(world.solo))

    page = await access.list_usernames(admin, limit=10, unattached=True, name_candidates=True)
    by_id = {one.id: one for one in page.items}

    assert by_id[ambiguous].name_candidates == 2
    assert by_id[unknown].name_candidates == 0


async def test_an_alias_counts_as_going_by_it(
    temp_db: Database, access: Repository, admin: Viewer, world: World
) -> None:
    username = await _a_username(temp_db, "nev")
    person = await _a_person(temp_db, "Neve Arb")
    await temp_db.execute(
        "INSERT INTO people_aliases (person_id, alias) VALUES (?, ?)", (person, "nev")
    )
    await _visible(temp_db, username, str(world.solo))

    page = await access.list_usernames(admin, limit=10, unattached=True, name_candidates=True)

    assert {one.id: one.name_candidates for one in page.items}[username] == 1


async def test_nobody_who_did_not_ask_pays_for_the_question(
    temp_db: Database, access: Repository, admin: Viewer, world: World
) -> None:
    username = await _a_username(temp_db, "neve")
    await _a_person(temp_db, "Neve")
    await _visible(temp_db, username, str(world.solo))

    default = await access.list_usernames(admin, limit=10, unattached=True)
    by_id = await access.visible_username(admin, username)

    assert {one.id: one.name_candidates for one in default.items}[username] == 0
    assert by_id is not None and by_id.name_candidates == 0
