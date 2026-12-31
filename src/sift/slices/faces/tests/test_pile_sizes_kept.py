# SPDX-License-Identifier: AGPL-3.0-or-later
"""The groups waiting, kept per user by status and by size, equal the same rows worked out fresh
from the stored counts after every kind of write, and the walls read off them answer as the
reads over the stored counts do, for an admin, an admin whose vault holds a file back, and a
guest."""

from __future__ import annotations

import pytest

from sift.kernel.access import Role, Viewer
from sift.kernel.access.repository.read_waiting import _PAGES, _PILES_COUNTED
from sift.kernel.config import Settings
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.test_columns_of_kinds import _steps
from sift.slices.faces.schema import _to_version_60
from sift.slices.faces.schema_waiting import SEEN_NOW, SIZES_NOW, keep_seen_triggers
from sift.slices.faces.schema_weak import RECOGNIZER
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import Store
from sift.slices.faces.tests.conftest import make_person
from sift.slices.faces.tests.test_groups_may_be import (  # noqa: F401 (fixtures, by name)
    admin,
    clip,
    group,
    library,
    toward,
)
from sift.testing.fixtures import create_user
from sift.testing.library import hidden_row

pytestmark = pytest.mark.integration

_KEPT_SEEN = "SELECT user_id, pile_id, status, open, shut, weak FROM face_pile_seen"
_KEPT_SIZES = "SELECT user_id, status, revealed, seen, piles FROM face_pile_sizes"

#: The tables put back as version 59 left them: no mark, and none of what reads it.
_BACK_TO_59 = (
    "DROP TRIGGER face_pile_seen_weak",
    "DROP TRIGGER face_pile_count_added",
    "DROP TRIGGER face_pile_count_moved",
    "DROP INDEX ix_face_pile_seen_open",
    "DROP INDEX ix_face_pile_seen_shut",
    "ALTER TABLE face_pile_seen DROP COLUMN weak",
    "ALTER TABLE face_piles DROP COLUMN mostly_weak",
)

#: The bounds the review list reads its walls by: everything, over the floor, under it.
_BOUNDS = ((1, 0), (3, 0), (1, 2), (2, 4))


async def _rows(database: Database, sql: str) -> list[tuple[object, ...]]:
    return sorted(tuple(row) for row in await database.fetch_all(sql))


async def _agree(service: FaceService, database: Database, viewers: list[Viewer]) -> None:
    """Kept equals fresh, and each wall read off the kept rows equals the read it replaces."""
    assert await _rows(database, _KEPT_SEEN) == await _rows(database, SEEN_NOW)
    assert await _rows(database, _KEPT_SIZES) == await _rows(database, SIZES_NOW)
    access = service._repository
    for viewer in viewers:
        for status in ("open", "ignored"):
            for floor, ceiling in _BOUNDS:
                for offset in (0, 1):
                    kept = await access.waiting_pile_page(
                        viewer, status, limit=2, offset=offset, floor=floor, ceiling=ceiling
                    )
                    fresh = await access.waiting_piles(
                        viewer, status, limit=2, offset=offset, floor=floor, ceiling=ceiling
                    )
                    if not fresh[0]:
                        # The old read's total rides on its rows, so a page past the end says 0.
                        fresh = (
                            fresh[0],
                            await access.waiting_pile_count(
                                viewer, status, floor=floor, ceiling=ceiling
                            ),
                        )
                    assert kept == fresh
                piles = await database.fetch_all("SELECT id FROM face_piles")
                for pile in [str(row["id"]) for row in piles] + [new_id()]:
                    assert await access.waiting_pile_place(
                        viewer, status, pile, floor=floor, ceiling=ceiling
                    ) == await access.waiting_pile_position(
                        viewer, status, pile, floor=floor, ceiling=ceiling
                    )


async def test_the_kept_walls_follow_every_write(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
) -> None:
    guest = await create_user(temp_db, Role.GUEST)
    viewers = [admin, guest]
    await _agree(service, temp_db, viewers)
    made = []
    for faces in (2, 3, 5, 5):
        made.append(
            await group(temp_db, store, service, clip.asset.id, toward(a0=0.1), faces, settings)
        )
    await _agree(service, temp_db, viewers)
    # A face named, a face moved to another group, a group set aside and back, a group gone.
    ada = await make_person(temp_db, "Ada Lovelace")
    await temp_db.execute("UPDATE face_tracks SET person_id = ? WHERE id = ?", (ada, made[1][1][0]))
    await _agree(service, temp_db, viewers)
    await temp_db.execute(
        "UPDATE face_tracks SET pile_id = ? WHERE id = ?", (made[0][0], made[2][1][0])
    )
    await _agree(service, temp_db, viewers)
    await temp_db.execute("UPDATE face_piles SET status = 'ignored' WHERE id = ?", (made[3][0],))
    await _agree(service, temp_db, viewers)
    await temp_db.execute("UPDATE face_piles SET status = 'open' WHERE id = ?", (made[3][0],))
    await temp_db.execute("DELETE FROM face_piles WHERE id = ?", (made[2][0],))
    await _agree(service, temp_db, viewers)
    # The vault holding the file back from the admin.
    statement, parameters = hidden_row("asset", clip.asset.id, admin.id)
    await temp_db.execute(statement, parameters)
    await _agree(service, temp_db, viewers)
    await temp_db.execute("DELETE FROM users WHERE id = ?", (guest.id,))
    await _agree(service, temp_db, [admin])


async def _of(temp_db: Database, pile_id: str, *, strength: float, recognizer: str) -> None:
    """The recognizer's answers to a group's faces, `strength` long, from `recognizer`."""
    await temp_db.execute(
        "UPDATE face_piles SET recognizer = ?, size ="
        " (SELECT COUNT(*) FROM face_tracks WHERE pile_id = face_piles.id) WHERE id = ?",
        (recognizer, pile_id),
    )
    await temp_db.execute(
        "UPDATE face_detections SET strength = ?"
        " WHERE track_id IN (SELECT id FROM face_tracks WHERE pile_id = ?)",
        (strength, pile_id),
    )


async def test_the_groups_that_are_mostly_not_faces_come_last(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
) -> None:
    """Last on every wall and at the same place by either read, still there and still counted; a
    small group, one of another model and one never measured keep their places."""
    guest = await create_user(temp_db, Role.GUEST)
    sizes = {"weak": 14, "weaker": 12, "faces": 11, "unmeasured": 10, "other": 10, "small": 9}
    made = {
        name: (await group(temp_db, store, service, clip.asset.id, toward(a0=0.1), many, settings))
        for name, many in sizes.items()
    }
    for name in made:
        await _of(
            temp_db,
            made[name][0],
            strength={"faces": 22.0, "unmeasured": 0.0}.get(name, 9.0),
            recognizer="another" if name == "other" else RECOGNIZER,
        )
    before = await service._repository.waiting_pile_page(admin, "open", limit=10, offset=0)

    assert await store.weigh_piles([made["faces"][0]]) == 0
    assert await store.weigh_piles() == 2
    assert await store.weigh_piles() == 0

    page, total = await service._repository.waiting_pile_page(admin, "open", limit=10, offset=0)
    assert (sorted(page), total) == (sorted(before[0]), before[1])
    assert page[0][0] == made["faces"][0]
    assert [pile for pile, _seen in page[-2:]] == [made["weak"][0], made["weaker"][0]]
    assert await _rows(temp_db, _KEPT_SEEN) == await _rows(temp_db, SEEN_NOW)
    await _agree(service, temp_db, [admin, guest])

    # Named down to too few faces to say, it is one of the others again.
    ada = await make_person(temp_db, "Ada Lovelace")
    for track in made["weaker"][1][:4]:
        await temp_db.execute("UPDATE face_tracks SET person_id = ? WHERE id = ?", (ada, track))
    assert await store.weigh_piles([made["weaker"][0]]) == 1
    await _agree(service, temp_db, [admin, guest])


async def test_a_library_of_the_version_before_takes_the_order_at_the_update(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
) -> None:
    weak = await group(temp_db, store, service, clip.asset.id, toward(a0=0.1), 12, settings)
    await group(temp_db, store, service, clip.asset.id, toward(a0=0.1), 11, settings)
    await _of(temp_db, weak[0], strength=9.0, recognizer=RECOGNIZER)
    for statement in _BACK_TO_59:
        await temp_db.execute(statement)
    async with temp_db.write() as connection:
        await _to_version_60(connection)
    page, _total = await service._repository.waiting_pile_page(admin, "open", limit=10, offset=0)
    assert [seen for _pile, seen in page] == [11, 12]
    await _agree(service, temp_db, [admin])


async def test_a_trigger_dropped_is_put_back_and_the_rows_worked_out_again(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
) -> None:
    await temp_db.execute("DROP TRIGGER face_pile_count_added")
    await group(temp_db, store, service, clip.asset.id, toward(a0=0.1), 3, settings)
    assert await _rows(temp_db, _KEPT_SEEN) != await _rows(temp_db, SEEN_NOW)
    async with temp_db.write() as connection:
        await keep_seen_triggers(connection)
    await _agree(service, temp_db, [admin])


async def test_a_page_of_groups_and_its_total_cost_the_same_however_many_groups_wait(
    service: FaceService, temp_db: Database
) -> None:
    """The page walks the kept rows' index from the top and stops at its last row; the total sums
    one row per size. Neither reads every group."""
    bound: dict[str, object] = {
        "viewer": "u",
        "reveal": 1,
        "pile_status": "open",
        "pile_floor": 2,
        "pile_ceiling": 30,
    }
    steps: list[tuple[int, int]] = []
    for many in (60, 600):
        await temp_db.execute("DELETE FROM face_pile_seen")
        for at in range(many):
            await temp_db.execute(
                "INSERT INTO face_pile_seen (user_id, pile_id, status, open, shut)"
                " VALUES ('u', ?, 'open', ?, ?)",
                (f"p{at:05}", 1 + at % 40, 1 + at % 40),
            )
        steps.append(
            (
                await _steps(temp_db.path, _PAGES[(1, True)], {**bound, "limit": 24, "offset": 0}),
                await _steps(temp_db.path, _PILES_COUNTED, bound),
            )
        )

    assert steps[0] == steps[1], steps
