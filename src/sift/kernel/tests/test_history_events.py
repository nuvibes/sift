# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Repository
from sift.kernel.access.history_events import (
    _OF_ASSET,
    _OF_ENTITY,
    _RECENT,
    Thing,
    events_of_asset,
    events_of_entity,
    events_recent,
    subjects_of,
)
from sift.kernel.access.history_names import said_now
from sift.kernel.access.viewer import Viewer
from sift.kernel.db import Database
from sift.kernel.ledger import Actor, Object, record_event
from sift.kernel.vocabulary import Subject
from sift.testing.fixtures import Actors, World, hide

pytestmark = pytest.mark.unit

_PERSON_NAME, _NAMED_TODAY = "Ilva Brennan", "person"


async def _event(database: Database, **named: object) -> str:
    async with database.write() as connection:
        return await record_event(connection, **named)  # type: ignore[arg-type]


def _unlocked(viewer: Viewer) -> Viewer:
    return Viewer(id=viewer.id, role=viewer.role, show_hidden=True, concealment=viewer.concealment)


async def test_a_file_s_own_events_come_back_newest_first(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    older = await _event(
        temp_db,
        actor=Actor.sift("folder"),
        verb="added",
        subject=Subject(kind="asset", id=world.solo, name="beach-walk.mp4"),
    )
    newer = await _event(
        temp_db,
        actor=Actor.user(actors.admin.id),
        verb="linked",
        subject=Subject(kind="asset", id=world.solo),
        object=Object(kind="person", id=world.person, name=_PERSON_NAME),
    )

    found = await events_of_asset(temp_db, actors.admin, world.solo)

    assert [one.id for one in found] == [newer, older]
    assert found[0].object is not None and found[0].object.name == _NAMED_TODAY
    assert found[1].verb == "added"


async def test_an_event_about_a_file_the_user_may_not_see_is_not_shown(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    await _event(
        temp_db,
        actor=Actor.sift("folder"),
        verb="added",
        subject=Subject(kind="asset", id=world.solo),
    )

    assert await events_of_asset(temp_db, actors.guest, world.solo) == []
    assert await events_of_asset(temp_db, actors.admin, world.solo) != []


async def test_a_concealed_file_s_events_are_gone_until_the_vault_is_open(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    await _event(
        temp_db,
        actor=Actor.sift("folder"),
        verb="added",
        subject=Subject(kind="asset", id=world.solo),
    )
    await hide(temp_db, "asset", world.solo, actors.admin.id)

    assert await events_of_asset(temp_db, actors.admin, world.solo) == []
    assert await events_of_asset(temp_db, _unlocked(actors.admin), world.solo) != []


async def test_an_event_naming_a_second_file_is_withheld_whole(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    await _event(
        temp_db,
        actor=Actor.user(actors.admin.id),
        verb="produced",
        subject=[
            Subject(kind="asset", id=world.solo),
            Subject(kind="asset", id=world.twin),
        ],
    )
    await hide(temp_db, "asset", world.twin, actors.admin.id)

    assert await events_of_asset(temp_db, actors.admin, world.solo) == []
    assert await events_of_asset(temp_db, _unlocked(actors.admin), world.solo) != []


async def test_an_event_whose_object_is_a_concealed_file_is_withheld_too(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    await _event(
        temp_db,
        actor=Actor.user(actors.admin.id),
        verb="produced",
        subject=Subject(kind="asset", id=world.solo),
        object=Object(kind="asset", id=world.twin, name="twin.mp4"),
    )
    await hide(temp_db, "asset", world.twin, actors.admin.id)

    assert await events_of_asset(temp_db, actors.admin, world.solo) == []


async def test_an_event_naming_no_file_at_all_is_shown(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    await _event(
        temp_db,
        actor=Actor.user(actors.admin.id),
        verb="renamed",
        subject=Subject(kind="person", id=world.person, name=_PERSON_NAME),
    )

    found = await events_of_entity(temp_db, actors.guest, "person", world.person)

    assert [one.verb for one in found] == ["renamed"]


async def test_an_entity_s_events_are_scoped_by_the_files_they_name(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    await _event(
        temp_db,
        actor=Actor.sift("faces"),
        verb="linked",
        subject=[
            Subject(kind="person", id=world.person, name=_PERSON_NAME),
            Subject(kind="asset", id=world.solo),
        ],
    )

    assert await events_of_entity(temp_db, actors.admin, "person", world.person) != []
    assert await events_of_entity(temp_db, actors.guest, "person", world.person) == []


async def test_a_merge_is_on_the_page_of_the_person_who_was_KEPT(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    await _event(
        temp_db,
        actor=Actor.user(actors.admin.id),
        verb="merged",
        subject=Subject(kind="person", id="went-away", name="Nuvella Brink"),
        object=Object(kind="person", id=world.person, name=_PERSON_NAME),
    )

    kept = await events_of_entity(temp_db, actors.admin, "person", world.person)

    assert [(one.verb, None if one.object is None else one.object.name) for one in kept] == [
        ("merged", _NAMED_TODAY)
    ]


async def test_a_file_chosen_as_a_cover_says_so_on_its_own_pane(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    await _event(
        temp_db,
        actor=Actor.user(actors.admin.id),
        verb="edited",
        subject=Subject(kind="person", id=world.person, name=_PERSON_NAME),
        object=Object(kind="asset", id=world.solo, name="beach-walk.mp4"),
    )

    assert [one.verb for one in await events_of_asset(temp_db, actors.admin, world.solo)] == [
        "edited"
    ]


async def test_an_event_naming_one_thing_twice_is_one_row(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    await _event(
        temp_db,
        actor=Actor.sift("faces"),
        verb="linked",
        subject=Subject(kind="asset", id=world.solo, name="beach-walk.mp4"),
        object=Object(kind="asset", id=world.solo, name="beach-walk.mp4"),
    )

    assert len(await events_of_asset(temp_db, actors.admin, world.solo)) == 1


async def test_the_whole_install_feed_filters_the_same_way_and_says_what_each_was_about(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    await _event(
        temp_db,
        actor=Actor.sift("folder"),
        verb="added",
        subject=Subject(kind="asset", id=world.solo, name="beach-walk.mp4"),
    )

    for_admin = await events_recent(temp_db, actors.admin)

    assert [one.verb for one in for_admin] == ["added"]
    assert for_admin[0].subjects == (Thing(kind="asset", id=world.solo, name="solo.mp4"),)
    assert await events_recent(temp_db, actors.guest) == []


@pytest.mark.parametrize(
    ("hidden_kind", "hidden", "named_kind", "named", "as_object"),
    [
        ("folder", "mid", "folder", "mid", False),
        ("folder", "top", "folder", "leaf", False),
        ("root", "root", "folder", "mid", False),
        ("folder", "mid", "folder", "mid", True),
        ("root", "root", "folder", "leaf", True),
    ],
)
async def test_an_event_naming_a_folder_in_hidden_is_gone_until_hidden_is_open(
    temp_db: Database,
    world: World,
    actors: Actors,
    hidden_kind: str,
    hidden: str,
    named_kind: str,
    named: str,
    as_object: bool,
) -> None:
    thing = str(getattr(world, named))
    await _event(
        temp_db,
        actor=Actor.user(actors.admin.id),
        verb="renamed",
        subject=Subject(kind="person", id=world.person, name=_PERSON_NAME)
        if as_object
        else Subject(kind=named_kind, id=thing, name="Sandbar Runways"),  # type: ignore[arg-type]
        object=Object(kind=named_kind, id=thing, name="Sandbar Runways") if as_object else None,  # type: ignore[arg-type]
    )
    assert len(await events_recent(temp_db, actors.admin)) == 1

    await hide(temp_db, hidden_kind, str(getattr(world, hidden)), actors.admin.id)

    assert await events_recent(temp_db, actors.admin) == []
    assert len(await events_recent(temp_db, _unlocked(actors.admin))) == 1


async def test_an_event_naming_a_folder_beside_one_in_hidden_stays(
    temp_db: Database, world: World, actors: Actors
) -> None:
    await _event(
        temp_db,
        actor=Actor.user(actors.admin.id),
        verb="renamed",
        subject=Subject(kind="folder", id=world.other, name="Sandbar Runways"),
    )
    await hide(temp_db, "folder", world.mid, actors.admin.id)

    assert len(await events_recent(temp_db, actors.admin)) == 1


async def test_a_deleted_file_s_events_stay_for_an_admin_and_for_nobody_else(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    await _event(
        temp_db,
        actor=Actor.user(actors.admin.id),
        verb="deleted",
        subject=Subject(kind="asset", id=world.solo, name="beach-walk.mp4"),
    )
    await temp_db.execute("DELETE FROM assets WHERE id = ?", (world.solo,))

    assert [one.verb for one in await events_recent(temp_db, actors.admin)] == ["deleted"]
    assert await events_recent(temp_db, actors.guest) == []


async def test_a_subject_is_named_now_and_a_gone_one_by_the_name_stored(
    temp_db: Database, world: World, actors: Actors
) -> None:
    event = await _event(
        temp_db,
        actor=Actor.user(actors.admin.id),
        verb="linked",
        subject=[
            Subject(kind="asset", id=world.solo, name="name-then.mp4"),
            Subject(kind="asset", id=world.twin, name="old-name.mp4"),
            Subject(kind="asset", id="01GONEGONEGONEGONEGONEGONE", name="went.mp4"),
            Subject(kind="asset", id="01GONEGONEGONEGONEGONEGON2", name="last-name.mp4"),
        ],
        object=Object(kind="person", id=world.person, name=_PERSON_NAME),
    )
    async with temp_db.write() as connection:
        await connection.execute(
            "UPDATE workbench_decision_subjects SET name = NULL"
            " WHERE decision_id = ? AND subject_id IN (?, '01GONEGONEGONEGONEGONEGONE')",
            (event, world.twin),
        )
        await connection.execute(
            "UPDATE assets SET title = 'new-name.mp4' WHERE id = ?", (world.twin,)
        )
        await connection.execute(
            "UPDATE assets SET title = 'name-today.mp4' WHERE id = ?", (world.solo,)
        )

    named = {one.id: one.name for one in (await subjects_of(temp_db, [event]))[event]}

    assert named == {
        world.solo: "name-today.mp4",
        world.twin: "new-name.mp4",
        "01GONEGONEGONEGONEGONEGONE": None,
        "01GONEGONEGONEGONEGONEGON2": "last-name.mp4",
    }


async def test_a_line_names_its_object_today_and_a_rename_keeps_the_names_of_its_time(
    temp_db: Database, world: World, actors: Actors
) -> None:
    linked = await _event(
        temp_db,
        actor=Actor.user(actors.admin.id),
        verb="linked",
        subject=Subject(kind="asset", id=world.solo, name="a.mp4"),
        object=Object(kind="person", id=world.person, name="Ilva Brennan"),
    )
    renamed = await _event(
        temp_db,
        actor=Actor.user(actors.admin.id),
        verb="renamed",
        subject=Subject(kind="person", id=world.person, name="Bryn Calloway"),
    )
    await temp_db.execute("UPDATE people SET name = 'Ada Lovelace' WHERE id = ?", (world.person,))

    lines = {one.id: one for one in await events_recent(temp_db, actors.admin)}

    person = lines[linked].object
    assert person is not None and person.name == "Ada Lovelace"
    assert [one.name for one in lines[renamed].subjects] == ["Bryn Calloway"]


@pytest.mark.parametrize(
    ("stored", "today", "said"),
    [("Trips/Beach", "Beach", "Trips/Beach"), ("Trips/Beach", "Coast", "Coast"), (None, "A", "A")],
)
def test_a_folder_keeps_its_stored_path_until_it_is_renamed(
    stored: str | None, today: str, said: str
) -> None:
    assert said_now("folder", stored, "f", {("folder", "f"): today}) == said


async def test_a_page_past_the_end_is_empty_rather_than_an_error(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    await _event(
        temp_db,
        actor=Actor.sift("folder"),
        verb="added",
        subject=Subject(kind="asset", id=world.solo),
    )

    assert await events_recent(temp_db, actors.admin, limit=10, offset=50) == []
    assert len(await events_recent(temp_db, actors.admin, limit=100_000)) == 1


def test_every_read_of_the_ledger_joins_the_stored_verdict() -> None:
    for name, statement in (
        ("of_asset", _OF_ASSET),
        ("of_entity", _OF_ENTITY),
        ("recent", _RECENT),
    ):
        assert "viewer_assets" in statement, f"{name} does not join the stored verdict"
        assert ":viewer" in statement, f"{name} does not bind the user asking"
        assert "concealed" in statement, f"{name} does not read the concealment flag"
