# SPDX-License-Identifier: AGPL-3.0-or-later
"""What History may take back, and a press written a page at a time onto one act."""

from __future__ import annotations

import json

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Repository
from sift.kernel.db import Database
from sift.kernel.ledger import (
    BEFORE_KEPT,
    Actor,
    Object,
    Renamed,
    record_event,
    record_press,
    rename_to_take_back,
    taken_back,
    taken_back_sort,
)
from sift.kernel.vocabulary import Subject
from sift.testing.fixtures import Actors, World

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("kind", "verb", "payload", "object_kind", "sort"),
    [
        ("tag", "renamed", "", None, "renamed"),
        ("person", "renamed", "", None, None),
        ("tag", "linked", "", "tag", None),
        ("photo_set", "linked", "", "photo_set", "files"),
        ("photo_set", "unlinked", "", "photo_set", "files"),
        ("photo_set", "linked", "", "person", None),
        ("photo_set", "deleted", "", None, None),
        ("photo_set", "edited", "not json", None, None),
        ("photo_set", "edited", "", None, None),
        ("photo_set", "edited", "[1]", None, None),
        ("photo_set", "edited", json.dumps({"field": "notes"}), None, None),
        ("photo_set", "edited", json.dumps({"field": "notes", BEFORE_KEPT: True}), None, "notes"),
        ("photo_set", "edited", json.dumps({"field": "cover", BEFORE_KEPT: True}), None, "cover"),
    ],
)
def test_each_act_falls_in_the_sort_history_takes_back(
    kind: str, verb: str, payload: str, object_kind: str | None, sort: str | None
) -> None:
    assert taken_back_sort(kind, verb, payload, object_kind) == sort


async def _renamed(database: Database, actors: Actors, world: World, payload: str) -> str:
    async with database.write() as connection:
        return await record_event(
            connection,
            actor=Actor.user(actors.admin.id),
            verb="renamed",
            subject=Subject(kind="tag", id=world.tag, name="Dusk"),
            payload=payload,
        )


async def _take_back(database: Database, kind: str, event_id: str) -> Renamed | None:
    async with database.write() as connection:
        return await rename_to_take_back(connection, kind, event_id)


async def test_only_the_newest_standing_rename_is_taken_back(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    older = await _renamed(temp_db, actors, world, json.dumps({"before": "Dawn"}))
    assert await _take_back(temp_db, "tag", older) == Renamed(world.tag, "Dawn", "Dusk")
    assert await _take_back(temp_db, "person", older) is None
    assert await _take_back(temp_db, "tag", "no-such-act") is None

    newer = await _renamed(temp_db, actors, world, json.dumps({"before": "Noon"}))
    assert await _take_back(temp_db, "tag", older) is None
    assert await _take_back(temp_db, "tag", newer) == Renamed(world.tag, "Noon", "Dusk")

    async with temp_db.write() as connection:
        await taken_back(connection, newer)
    assert await _take_back(temp_db, "tag", newer) is None
    row = await temp_db.fetch_one(
        "SELECT reversed_at FROM workbench_decisions WHERE id = ?", (newer,)
    )
    assert row is not None and row["reversed_at"] is not None


@pytest.mark.parametrize("payload", ["not json", "[1]", json.dumps({"before": 3}), "{}"])
async def test_a_rename_that_did_not_keep_its_old_name_is_not_taken_back(
    temp_db: Database, access: Repository, world: World, actors: Actors, payload: str
) -> None:
    event = await _renamed(temp_db, actors, world, payload)
    assert await _take_back(temp_db, "tag", event) is None


async def test_a_second_page_of_a_press_lands_on_the_first_pages_act(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    actor = Actor.user(actors.admin.id)
    tag = Object(kind="tag", id=world.tag, name="Dusk")
    async with temp_db.write() as connection:
        first = await record_press(
            connection, actor=actor, verb="linked", files=[world.solo], object=tag
        )
        again = await record_press(
            connection, actor=actor, verb="linked", files=[world.twin], object=tag, into=first
        )
        # An act of another verb is not this press's: the page starts its own.
        other = await record_press(
            connection, actor=actor, verb="unlinked", files=[world.loose], object=tag, into=first
        )

    assert again == first and other != first
    row = await temp_db.fetch_one("SELECT touched FROM workbench_decisions WHERE id = ?", (first,))
    assert row is not None and row["touched"] == 2
    rows = await temp_db.fetch_all(
        "SELECT subject_id FROM workbench_decision_subjects WHERE decision_id = ?", (first,)
    )
    assert {str(one["subject_id"]) for one in rows} == {world.solo, world.twin}
