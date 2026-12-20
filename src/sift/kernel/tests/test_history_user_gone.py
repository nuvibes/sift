# SPDX-License-Identifier: AGPL-3.0-or-later
"""An act whose User was removed while it ran is still written, as one done by a User since
removed: the line is true, and the work it records is not undone by a missing account."""

from __future__ import annotations

import pytest

import sift.slices.workbench.schema  # noqa: F401  (the events' own tables)
from sift.kernel.access import Role
from sift.kernel.db import Database
from sift.kernel.ledger import Actor, Object, record_event, record_press
from sift.kernel.vocabulary import Subject
from sift.testing.fixtures import World, create_user

pytestmark = pytest.mark.unit


async def test_an_event_and_a_press_by_a_user_removed_meanwhile_are_written_with_who_it_was(
    temp_db: Database, world: World
) -> None:
    gone = await create_user(temp_db, Role.ADMIN)
    await temp_db.execute("DELETE FROM users WHERE id = ?", (gone.id,))

    async with temp_db.write() as connection:
        event = await record_event(
            connection,
            actor=Actor.user(gone.id),
            verb="linked",
            subject=Subject(kind="asset", id=world.solo),
        )
        press = await record_press(
            connection,
            actor=Actor.user(gone.id),
            verb="linked",
            files=[world.solo],
            object=Object(kind="person", id=world.person),
        )

    rows = await temp_db.fetch_all(
        "SELECT id, user_id, actor_id FROM workbench_decisions ORDER BY id"
    )
    assert {row["id"]: (row["user_id"], row["actor_id"]) for row in rows} == {
        event: (None, gone.id),
        press: (None, gone.id),
    }
