# SPDX-License-Identifier: AGPL-3.0-or-later
"""What newly reaches a guest through a share above it is written down as its count crosses nought,
asked for once, and handed over whole once no page is left."""

from __future__ import annotations

from sift.kernel.access import (
    Effect,
    ObjectType,
    Repository,
    tables_held,
    visibility,
    visibility_arrivals,
    visibility_refill,
)
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors, World

_NAMES = "SELECT name FROM sqlite_master WHERE name LIKE 'vis\\_arrivals\\_%' ESCAPE '\\'"


async def _person(database: Database, name: str, file: str) -> str:
    person = new_id()
    await database.execute(
        "INSERT INTO people (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
        (person, name, name.lower()),
    )
    await database.execute(
        "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (file, person)
    )
    return person


async def _take(database: Database) -> list[tuple[str, str, str]] | None:
    async with database.write() as connection:
        return await visibility_arrivals.take(connection)


async def test_what_arrives_is_asked_for_once_and_taken_whole(
    temp_db: Database, access: Repository, actors: Actors, world: World
) -> None:
    await visibility_refill.remember(temp_db)
    asked: list[int] = []
    visibility_arrivals.when_waiting(temp_db, lambda: asked.append(1))
    await access.grant(ObjectType.FOLDER, world.top, actors.guest.id, Effect.SHARE)
    assert asked == [] and await _take(temp_db) == []

    juno = await _person(temp_db, "Juno Pellerin", world.twin)
    await temp_db.execute("UPDATE people SET notes = 'x' WHERE id = ?", (juno,))
    assert asked == [1], "a later write that brings nothing does not ask again"

    # A start asks again for what still waits.
    async with temp_db.write() as connection:
        await visibility_arrivals.ask_again(connection)
    assert asked == [1, 1]

    # Nothing is taken while a page is left, and nothing is lost by the wait.
    await temp_db.execute("INSERT INTO visibility_refill (user_id) VALUES (?)", (actors.admin.id,))
    assert await _take(temp_db) is None
    await temp_db.execute("DELETE FROM visibility_refill")
    assert await _take(temp_db) == [(actors.guest.id, "person", juno)]
    assert await _take(temp_db) == []


async def _merge(database: Database, losing: str, keeping: str) -> None:
    """What a merge of two people does to the links: the files change hands, the one going goes."""
    async with database.write() as connection:
        await connection.execute(
            "UPDATE OR IGNORE asset_people SET person_id = ? WHERE person_id = ?", (keeping, losing)
        )
        await connection.execute("DELETE FROM asset_people WHERE person_id = ?", (losing,))
        await connection.execute("DELETE FROM people WHERE id = ?", (losing,))


async def test_a_merge_while_an_arrival_waits_tells_the_kept_one_once_and_never_the_gone_one(
    temp_db: Database, access: Repository, actors: Actors, world: World
) -> None:
    """No merge follows this table: the counts a merge moves cross the one going out and the one
    kept in by their own triggers, and only a thing still shown is handed over."""
    await visibility_refill.remember(temp_db)
    await access.grant(ObjectType.FOLDER, world.top, actors.guest.id, Effect.SHARE)
    guest = actors.guest.id

    # The kept one is new to the guest: told once, in place of the one that went.
    gone = await _person(temp_db, "Juno Pellerin", world.twin)
    kept = new_id()
    await temp_db.execute(
        "INSERT INTO people (id, name, name_sort, created_at) VALUES (?, 'Juno P', 'juno p', 0)",
        (kept,),
    )
    await _merge(temp_db, gone, kept)
    assert await _take(temp_db) == [(guest, "person", kept)]

    # The kept one was told already: the one going, still waiting, is told to nobody.
    waiting = await _person(temp_db, "Juno Pellerin again", world.twin)
    await _merge(temp_db, waiting, kept)
    assert await _take(temp_db) == []
    assert await temp_db.fetch_all("SELECT 1 FROM viewer_arrivals") == []


async def test_a_library_at_version_45_gains_the_tables_and_the_triggers(
    temp_db: Database, access: Repository, actors: Actors, world: World
) -> None:
    async with temp_db.write() as connection:
        for (name,) in await connection.execute_fetchall(_NAMES):
            await connection.execute(f"DROP TRIGGER {name}")  # nosemgrep: sift-no-string-built-sql
        await connection.execute("DROP TABLE viewer_arrivals")
        tables_held.forget(connection)
        # A library without the table is left alone by a start.
        await visibility_arrivals.ask_again(connection)
    assert await temp_db.fetch_all(_NAMES) == []

    async with temp_db.write() as connection:
        await visibility.record_what_arrives(connection)
        await visibility.record_what_arrives(connection)
        tables_held.forget(connection)

    await access.grant(ObjectType.FOLDER, world.top, actors.guest.id, Effect.SHARE)
    juno = await _person(temp_db, "Juno Pellerin", world.twin)
    assert await _take(temp_db) == [(actors.guest.id, "person", juno)]
