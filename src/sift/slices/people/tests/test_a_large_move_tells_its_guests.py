# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Site saved out of one shared with guests, its files taken a page a write: the write that
records it tells whoever is still shown the Site, and does not sum what the pages left owed."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager

import pytest

from sift.kernel import changes
from sift.kernel.access import Role, Viewer
from sift.kernel.audience import Audience
from sift.kernel.changes import About, ChangeBus
from sift.kernel.db import Connection, Database
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor
from sift.kernel.tests.test_visibility_moved_recorded import _GRANT, library
from sift.kernel.tests.test_visibility_withdrawing import (
    _FIVE,
    Moving,
    _filed,
    _guests,
    moving,
    small_pages,
)
from sift.slices.people.service import PeopleService

__all__ = ["library", "moving", "small_pages"]

pytestmark = [pytest.mark.integration]


class Heard(ChangeBus):
    """A bus that keeps who each library change was told to."""

    def __init__(self) -> None:
        super().__init__()
        self.told: list[Audience] = []

    def publish(self, audience: Audience, about: About, *, picture: bool = False) -> None:
        if about is About.LIBRARY:
            self.told.append(audience)
        super().publish(audience, about, picture=picture)


@pytest.fixture
def bus() -> Iterator[Heard]:
    listening = Heard()
    changes.listens(listening)
    yield listening
    changes.listens(None)


async def _still_shown(one: Moving) -> frozenset[str]:
    rows = await one.database.fetch_all("SELECT id FROM users WHERE role != 'admin'")
    shown = set()
    for row in rows:
        theirs = await one.database.fetch_all(
            "SELECT asset_id FROM viewer_assets WHERE user_id = ?", (str(row["id"]),)
        )
        if {str(each["asset_id"]) for each in theirs} & one.files:
            shown.add(str(row["id"]))
    return frozenset(shown)


def _steps_of_each_write(database: Database, monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """What each write from here on costs, in hundreds of steps."""
    written, costs = Database.write, []

    @asynccontextmanager
    async def counted(self: Database) -> AsyncIterator[Connection]:
        async with written(self) as connection:
            costs.append(0)

            def tick() -> int:
                costs[-1] += 1
                return 0

            await connection.set_progress_handler(tick, 100)
            yield connection
        await connection.set_progress_handler(lambda: 0, 0)

    monkeypatch.setattr(Database, "write", counted)
    return costs


async def test_a_large_save_tells_who_could_see_the_site_and_sums_nothing_owed(
    moving: Moving, bus: Heard, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = moving.database
    # One is shown the Site by itself, and one only a file that is not of it.
    (shown,) = await _guests(database, "site", moving.site, 1)
    (stranger,) = await _guests(database, "item", await _a_file_elsewhere(moving), 1)
    sockets = {one.id: bus.subscribe(one.id) for one in (*moving.guests, shown, stranger)}
    service = PeopleService(database, moving.access)
    bus.told.clear()

    with monkeypatch.context() as patched:
        costs = _steps_of_each_write(database, patched)
        await service.set_site_record(
            moving.site, aliases=[], parent=None, actor=Actor.sift("folder")
        )

    owed = await database.fetch_one("SELECT COUNT(*) AS n FROM visibility_owed WHERE owed = 1")
    assert owed is not None and owed["n"] == len(moving.files) * _FIVE
    # About 30 a pair owed; summing them is about 800.
    assert costs[-1] * 100 / owed["n"] < 120, costs[-1] * 100 / owed["n"]
    still = await _still_shown(moving)
    assert shown.id in still and not still & {one.id for one in (*moving.guests, stranger)}
    assert bus.told[-1].every_admin and bus.told[-1].users == still
    # Each who lost it was told by the last page of the take.
    assert {one for one, socket in sockets.items() if socket.take(as_admin=False)} == {
        shown.id,
        *(guest.id for guest in moving.guests),
    }


async def _a_file_elsewhere(one: Moving) -> str:
    rows = await one.database.fetch_all("SELECT id FROM assets ORDER BY id DESC LIMIT 1")
    assert str(rows[0]["id"]) not in one.files
    return str(rows[0]["id"])


async def test_a_site_deleted_while_a_guest_is_owed_tells_that_guest_who_is_still_shown_it(
    moving: Moving, bus: Heard
) -> None:
    database, kept = moving.database, moving.guests[0]
    await database.execute(_GRANT, (new_id(), "item", min(moving.files), kept.id))
    (stranger,) = await _guests(database, "item", await _a_file_elsewhere(moving), 1)
    service = PeopleService(database, moving.access)
    await service.set_site_record(moving.site, aliases=[], parent=None, actor=Actor.sift("folder"))
    await _filed(database)
    assert kept.id in await _still_shown(moving)
    assert await database.fetch_all("SELECT 1 FROM visibility_owing WHERE user_id = ?", (kept.id,))
    sockets = [bus.subscribe(one.id) for one in (kept, stranger)]
    admin = await database.fetch_one("SELECT id FROM users WHERE role = 'admin'")
    assert admin is not None

    assert await service.delete_site(Viewer(id=str(admin["id"]), role=Role.ADMIN), moving.site)

    assert [one.take(as_admin=False).about for one in sockets] == [(About.LIBRARY,), ()]
