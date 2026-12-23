# SPDX-License-Identifier: AGPL-3.0-or-later
"""A person's page asks who may see a judgement of the newest alone: older ones cost no more."""

from __future__ import annotations

from typing import Any, cast

import pytest

from sift.kernel.access import Repository, Viewer, history_person
from sift.kernel.access.history_person import history_of_person
from sift.kernel.access.viewer import Effect, ObjectType
from sift.kernel.db import Database
from sift.kernel.tests.test_history_person import (
    DECIDED_AT,
    PERSON,
    decide_about,
    make_file,
    make_person,
)
from sift.testing.fixtures import Actors
from sift.testing.steps import Counted

pytestmark = pytest.mark.anyio

_KEPT = 4
_SHOWN = "01HX0000000000000000000801"
_UNSHOWN = "01HX0000000000000000000802"


async def _judged(database: Database, asset_id: str, numbers: range) -> None:
    """Judgements of the person and one file, the higher number the newer."""
    for number in numbers:
        decision = f"01HX000000000000000001{number:04d}"
        await decide_about(database, by=None, decision_id=decision)
        await database.execute(
            "UPDATE workbench_decisions SET decided_at = ? WHERE id = ?",
            (DECIDED_AT + number, decision),
        )
        await database.execute(
            "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
            " VALUES (?, 'asset', ?)",
            (decision, asset_id),
        )


async def _told(database: Database, viewer: Viewer) -> tuple[list[int], list[int]]:
    """When each judgement drawn was made, and the steps of each read asking who may see one."""
    counted = Counted(database.path)
    try:
        events = await history_of_person(cast(Any, counted), viewer, PERSON, limit=_KEPT)
        asked = [
            steps
            for steps, text in zip(counted.each, counted.texts, strict=True)
            if text == history_person._DECIDED
        ]
        return [int(one.at or 0) - DECIDED_AT for one in events if one.kind == "decided"], asked
    finally:
        counted.connection.close()


async def test_older_judgements_are_not_asked_who_may_see_them(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await make_file(temp_db, _SHOWN)
    await _judged(temp_db, _SHOWN, range(80, 90))
    few = await _told(temp_db, actors.admin)
    await _judged(temp_db, _SHOWN, range(20, 80))
    many = await _told(temp_db, actors.admin)

    assert few[0] == many[0] == [86, 87, 88, 89]
    assert len(few[1]) == 1 and few[1] == many[1]


async def test_a_viewer_told_of_older_judgements_alone_is_told_them_in_few_reads(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await make_file(temp_db, _SHOWN)
    await make_file(temp_db, _UNSHOWN)
    await access.grant(ObjectType.ITEM, _SHOWN, actors.guest.id, Effect.SHARE)
    await _judged(temp_db, _SHOWN, range(20, 26))
    await _judged(temp_db, _UNSHOWN, range(26, 80))

    told, asked = await _told(temp_db, actors.guest)

    assert told == [22, 23, 24, 25]
    # Sixty judgements in stretches of 4, 8, 16 and 32.
    assert len(asked) == 4


async def test_judgements_of_one_second_are_told_in_the_order_they_were_written(
    temp_db: Database, actors: Actors
) -> None:
    await make_person(temp_db)
    for number in range(3):
        await decide_about(
            temp_db, by=None, title=f"Judgement {number}", decision_id=f"01HX{number:022d}"
        )
    events = await history_of_person(temp_db, actors.admin, PERSON, limit=3)
    assert [one.what for one in events if one.kind == "decided"] == [
        "Judgement 0",
        "Judgement 1",
        "Judgement 2",
    ]
