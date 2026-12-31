# SPDX-License-Identifier: AGPL-3.0-or-later
"""What still holds a person, a username, a Site or a tag, asked a page at a time.

One list answers for every door that lets such a row go; a page is asked in one statement per
table that may hold, whatever its size, and a grant holds a person as it holds a Site or a tag.
"""

from __future__ import annotations

import pytest

# Imported for their side effect: the tables the faces, the ledger and the downloads keep, which
# hold people and Sites.
import sift.slices.download.schema
import sift.slices.faces.schema
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Role
from sift.kernel.access.catalog import held_among, holds_nothing_on, remove_shells_on, tables_here
from sift.kernel.access.catalog.holding import POINTING_AT, SHELL_TABLES, first_holding
from sift.kernel.db import Database
from sift.testing.fixtures import World, create_user

pytestmark = pytest.mark.anyio


async def _run(db: Database, sql: str, *rows: tuple[object, ...]) -> None:
    async with db.write() as connection:
        for row in rows or ((),):
            await connection.execute(sql, row)


async def _people(db: Database, *ids: str) -> None:
    await _run(
        db,
        "INSERT INTO people (id, name, name_sort, created_at, created_by_kind)"
        " VALUES (?, ?, ?, 1, 'box')",
        *((one, one, one) for one in ids),
    )


async def _held(db: Database, kind: str, ids: list[str], **kwargs: object) -> frozenset[str]:
    async with db.write() as connection:
        return await held_among(connection, kind, ids, **kwargs)  # type: ignore[arg-type]


async def test_a_grant_on_a_person_holds_her(temp_db: Database, world: World) -> None:
    _ = world
    await _people(temp_db, "p-shared")
    async with temp_db.write() as connection:
        assert await holds_nothing_on(connection, "person", "p-shared")
    guest = await create_user(temp_db, Role.GUEST)
    await _run(
        temp_db,
        "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
        " VALUES ('g-p', 'person', 'p-shared', ?, 'share', 1)",
        (guest.id,),
    )
    async with temp_db.write() as connection:
        assert not await holds_nothing_on(connection, "person", "p-shared")


async def test_a_page_is_asked_in_one_statement_per_table_whatever_its_size(
    temp_db: Database, world: World
) -> None:
    many = [f"p-{at:03}" for at in range(120)]
    await _people(temp_db, *many)
    await _run(
        temp_db,
        "INSERT INTO asset_people (asset_id, person_id, source) VALUES (?, ?, 'manual')",
        (world.loose, "p-007"),
    )
    asked: list[int] = []
    for size in (1, 120):
        async with temp_db.write() as connection:
            here = await tables_here(connection)
            before = int(getattr(connection, "statements", 0))
            held = await held_among(connection, "person", many[:size], here=here)
            asked.append(int(getattr(connection, "statements", 0)) - before)
        assert held == ({"p-007"} if size > 7 else set())
    assert asked[0] == asked[1], "the statements do not grow with the page"
    assert asked[0] <= len(POINTING_AT[SHELL_TABLES["person"]]) + 3


async def test_what_a_caller_made_goes_with_it_and_an_act_it_names_is_not_one(
    temp_db: Database, world: World
) -> None:
    _ = world
    await _people(temp_db, "p-faced", "p-deleted", "p-objected")
    await _run(
        temp_db,
        "INSERT INTO face_references (id, person_id, crop_digest, embedding, quality, origin,"
        " recognizer, created_at) VALUES ('f-1', 'p-faced', 'd', x'00', 0.9, 'confirmed', 'r', 1)",
    )
    await _run(
        temp_db,
        "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at,"
        " actor_kind, verb, object_kind, object_id) VALUES (?, 'q', 't', 'd', '{}', 1, 'user', ?,"
        " 'person', ?)",
        ("d-1", "deleted", None),
        ("d-2", "linked", "p-objected"),
    )
    await _run(
        temp_db,
        "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
        " VALUES ('d-1', 'person', 'p-deleted')",
    )
    every = ["p-faced", "p-deleted", "p-objected"]
    assert await _held(temp_db, "person", every) == set(every)
    assert await _held(
        temp_db,
        "person",
        every,
        goes_with=frozenset({"face_references"}),
        not_acts=frozenset({"deleted"}),
    ) == {"p-objected"}
    assert await _held(temp_db, "person", []) == frozenset()


async def test_a_page_of_sites_goes_with_its_nameless_rows(temp_db: Database, world: World) -> None:
    _ = world
    await _run(
        temp_db,
        "INSERT INTO sites (id, name, name_sort, created_at) VALUES (?, ?, ?, 1)",
        ("s-1", "Clipyard", "clipyard"),
        ("s-2", "Northlight", "northlight"),
    )
    await _run(
        temp_db,
        "INSERT INTO usernames (id, site_id, name, name_sort, created_at) VALUES (?, ?, '', '', 1)",
        ("u-1", "s-1"),
        ("u-2", "s-2"),
    )
    assert await _held(temp_db, "site", ["s-1", "s-2"]) == frozenset()
    async with temp_db.write() as connection:
        assert await remove_shells_on(connection, "site", ["s-1", "s-gone"]) == 1
        assert await remove_shells_on(connection, "site", []) == 0
    left = await temp_db.fetch_all("SELECT id FROM usernames WHERE id LIKE 'u-%' ORDER BY id", ())
    assert [row["id"] for row in left] == ["u-2"]


async def test_what_holds_first_is_asked_only_of_the_tables_this_library_has(
    temp_db: Database, world: World
) -> None:
    """A library from before a table was added lacks it; the first that is here and holds is named."""
    _ = world
    await _run(temp_db, "DROP TABLE downloads")
    await _people(temp_db, "p-shared")
    guest = await create_user(temp_db, Role.GUEST)
    await _run(
        temp_db,
        "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
        " VALUES ('g-p', 'person', 'p-shared', ?, 'share', 1)",
        (guest.id,),
    )
    async with temp_db.write() as connection:
        assert "downloads" not in await tables_here(connection)
        first = ("downloads", "acl_grants")
        assert await first_holding(connection, "person", "p-shared", first=first) == (
            "acl_grants",
            1,
        )


async def test_a_library_with_no_record_is_asked_by_its_tables_alone(
    temp_db: Database, world: World
) -> None:
    _ = world
    await _people(temp_db, "p-acted")
    await _run(
        temp_db,
        "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at, verb,"
        " actor_kind, actor_id, object_kind, object_id, object_name)"
        " VALUES ('d1', 'ledger', '', '', '{}', 1, 'renamed', 'user', 'u1', 'person', 'p-acted', 'x')",
    )
    async with temp_db.write() as connection:
        here = await tables_here(connection)
    assert await _held(temp_db, "person", ["p-acted"], here=here) == {"p-acted"}
    without = here - {"workbench_decisions"}
    assert await _held(temp_db, "person", ["p-acted"], here=without) == frozenset()
