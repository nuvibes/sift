# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from structlog.testing import capture_logs

from sift.kernel.access import Repository, visibility, visibility_refill, visibility_settled
from sift.kernel.access import visibility_by_media as bm
from sift.kernel.db import Connection, Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors, World
from sift.testing.logs import uncached_log

_OWED = "INSERT INTO visibility_owed (asset_id, user_id, concealed, owed) VALUES (?, ?, 0, 1)"
_UNFILL = "UPDATE visibility_by_media SET upto = '', done = 0"
_HELD = "SELECT upto, done FROM visibility_by_media"


async def _held(database: Database) -> tuple[str, int]:
    (row,) = await database.fetch_all(_HELD)
    return str(row["upto"]), int(row["done"])


async def test_a_library_with_no_marker_owes_no_fill_and_no_check(temp_db: Database) -> None:
    assert await temp_db.fetch_all(bm.BY_MEDIA.sql(bm._HOLDS)) == []
    assert await bm.fill_owed(temp_db) is False
    assert await bm.check_owed(temp_db) is False


async def test_a_write_to_a_library_with_no_such_set_lands_and_asks_no_fill(
    temp_db: Database, access: Repository
) -> None:
    async with temp_db.write() as connection:
        await connection.execute("DROP TABLE visibility_by_column")
        await connection.execute("CREATE TABLE landed (one INTEGER)")

    assert await temp_db.fetch_all("SELECT 1 FROM sqlite_master WHERE name = 'landed'")
    assert temp_db not in bm._ASKED


async def test_counts_already_whole_fill_nothing(
    access: Repository, world: World, temp_db: Database
) -> None:
    assert await _held(temp_db) == ("", 1)
    async with temp_db.write() as connection:
        assert await bm.fill_page(connection) is False
    assert await bm.fill_owed(temp_db) is False


async def test_a_page_waits_while_a_shares_counts_are_owed(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await temp_db.execute(_UNFILL)
    assert await bm.fill_owed(temp_db) is True
    async with temp_db.write() as connection:
        await connection.execute(_OWED, (world.solo, actors.guest.id))
        assert await bm.fill_page(connection) is None
    assert await _held(temp_db) == ("", 0)


async def test_the_background_fill_waits_for_the_owed_counts_then_finishes(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await temp_db.execute(_UNFILL)
    answers: list[bool | None] = []
    fill_page = bm.fill_page

    async def folded_after_one_wait(
        connection: Connection, limit: int = bm.FILL_PAGE, fill: bm.Fill = bm.BY_MEDIA
    ) -> bool | None:
        assert len(answers) < 5, "the fill never stopped waiting"
        if not answers:
            await connection.execute(_OWED, (world.solo, actors.guest.id))
        more = await fill_page(connection, limit, fill)
        answers.append(more)
        return more

    monkeypatch.setattr(bm, "fill_page", folded_after_one_wait)
    monkeypatch.setattr(bm, "OWED_PAUSE_SECONDS", 0)
    await bm.fill_in_background(temp_db)

    assert answers[0] is None and answers[-1] is False and True in answers
    assert (await _held(temp_db))[1] == 1
    assert await bm.fill_owed(temp_db) is False


async def test_a_fill_that_fails_stops_where_it_was_and_says_so(
    access: Repository, world: World, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    await temp_db.execute(_UNFILL)

    async def broken(*_args: object) -> bool | None:
        raise RuntimeError("disk gone")

    monkeypatch.setattr(bm, "fill_page", broken)
    uncached_log(monkeypatch, bm)
    with capture_logs() as logs:
        await bm.fill_in_background(temp_db)

    assert [line["event"] for line in logs if line["log_level"] == "error"] == [
        "visibility.by_media_fill_stopped"
    ]
    assert await _held(temp_db) == ("", 0)


async def test_a_stop_of_the_server_is_not_swallowed(
    access: Repository, world: World, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    await temp_db.execute(_UNFILL)

    async def stopped(*_args: object) -> bool | None:
        raise asyncio.CancelledError

    monkeypatch.setattr(bm, "fill_page", stopped)
    with pytest.raises(asyncio.CancelledError):
        await bm.fill_in_background(temp_db)


async def test_a_page_counts_nothing_on_top_of_a_stale_sets_rows(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(bm, "RUN_FILLS", False)
    await temp_db.execute(bm.COLUMN_STALED)
    rows = "SELECT * FROM viewer_entity_counts ORDER BY user_id, kind, object_id"
    before = [tuple(row) for row in await temp_db.fetch_all(rows)]
    assert before
    async with temp_db.write() as connection:
        assert await bm.fill_page(connection, fill=bm.BY_COLUMN) is True
    held = await temp_db.fetch_one(bm.BY_COLUMN.sql(bm._HELD))
    assert held is not None and (held["upto"], held["done"]) == (bm.STALE, 0)
    assert [tuple(row) for row in await temp_db.fetch_all(rows)] == before


async def test_a_drop_another_run_finished_first_takes_nothing_it_has_counted_since(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(bm, "RUN_FILLS", False)
    await temp_db.execute(bm.COLUMN_STALED)
    fetch_all = temp_db.fetch_all
    others: list[str] = []

    async def after_the_other_run(sql: str, *values: Any, **named: Any) -> Any:
        if sql == bm._EVERY_USER and not others:
            others.append(sql)
            await bm.fill_in_background(temp_db)
        return await fetch_all(sql, *values, **named)

    monkeypatch.setattr(temp_db, "fetch_all", after_the_other_run)
    await bm._drop_stale(temp_db, bm.BY_COLUMN)

    assert others
    held = await temp_db.fetch_one(bm.BY_COLUMN.sql(bm._HELD))
    assert held is not None and held["done"] == 1
    async with temp_db.write() as connection:
        assert await visibility.differences(connection) == []


async def _filed(database: Database, world: World, many: int) -> list[tuple[str]]:
    files = [new_id() for _ in range(many)]
    async with database.write() as connection:
        await connection.execute("UPDATE people SET country = 'GB' WHERE id = ?", (world.person,))
        await connection.executemany(
            "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
            " VALUES (?, ?, 1, 'video', 0)",
            [(one, one) for one in files],
        )
        await connection.executemany(
            "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
            " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, 'a.mp4', 0, 0)",
            [(new_id(), one, world.root, world.leaf, one) for one in files],
        )
        await connection.executemany(
            "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)",
            [(one, world.person) for one in files],
        )
        await connection.executemany(
            "INSERT INTO photo_set_items (photo_set_id, asset_id) VALUES (?, ?)",
            [(world.photo_set, one) for one in files],
        )
    return [(one,) for one in files]


async def _counted_out(database: Database) -> None:
    while await visibility_refill.next_page(database):
        pass


_PRESSES = {
    "a folder renamed after a person came off files": (
        "DELETE FROM asset_people WHERE asset_id = ?",
        "UPDATE folders SET name = 'Renamed' WHERE id = :other",
    ),
    "a Photo Set renamed after files left another": (
        "DELETE FROM photo_set_items WHERE asset_id = ?",
        "UPDATE photo_sets SET name = 'Renamed' WHERE id = :photo_set",
    ),
}


@pytest.mark.parametrize("press", _PRESSES)
async def test_a_set_made_stale_while_a_press_is_counted_is_dropped_after_it(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
    press: str,
) -> None:
    monkeypatch.setattr(bm, "RUN_FILLS", False)
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    taken, renamed = _PRESSES[press]
    files = await _filed(temp_db, world, visibility_settled.LEFT_FROM)
    await _counted_out(temp_db)
    async with temp_db.write() as connection:
        assert await visibility.differences(connection) == []
        await connection.executemany(taken, files)
    assert await temp_db.fetch_all(visibility_settled.ANY_FILE_OWED)
    await temp_db.execute(renamed, {"other": world.other, "photo_set": world.photo_set})

    for fill in bm.STALED_BY_A_NAME:
        await bm._drop_stale(temp_db, fill)
        async with temp_db.write() as connection:
            assert await bm.fill_page(connection, fill=fill) in (None, False)
    await _counted_out(temp_db)
    await bm.fill_in_background(temp_db)

    assert await bm.fill_owed(temp_db) is False
    async with temp_db.write() as connection:
        assert await visibility.differences(connection) == []


_KEPT_OF = (
    "SELECT DISTINCT user_id FROM viewer_entity_counts"
    " WHERE kind IN (SELECT value FROM json_each(?))"
)
_RECORDED_OF = (
    "SELECT kind FROM visibility_members WHERE kind IN (SELECT value FROM json_each(?)) LIMIT 1"
)


@pytest.mark.parametrize("press", _PRESSES)
async def test_a_press_between_two_users_of_a_drop_records_nothing_of_what_is_dropped(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
    press: str,
) -> None:
    monkeypatch.setattr(bm, "RUN_FILLS", False)
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    taken, renamed = _PRESSES[press]
    files = await _filed(temp_db, world, visibility_settled.LEFT_FROM)
    await temp_db.execute(
        "INSERT INTO acl_grants (id, object_type, subject_user_id, effect, created_at)"
        " VALUES (?, 'global', ?, 'share', 0)",
        (new_id(), actors.guest.id),
    )
    await _counted_out(temp_db)
    await temp_db.execute(renamed, {"other": world.other, "photo_set": world.photo_set})
    (fill, *_rest) = [
        one for one in bm.STALED_BY_A_NAME if await temp_db.fetch_all(one.sql(bm._STALE_NOW))
    ]
    kinds = (json.dumps(list(fill.sources)),)
    assert len(await temp_db.fetch_all(_KEPT_OF, kinds)) == 2
    write = temp_db.write
    pressed: list[str] = []

    @asynccontextmanager
    async def then_the_press() -> AsyncIterator[Connection]:
        async with write() as connection:
            yield connection
        if not pressed and len(await temp_db.fetch_all(_KEPT_OF, kinds)) == 1:
            pressed.append(press)
            async with write() as connection:
                await connection.executemany(taken, files)
            assert await temp_db.fetch_all(visibility_settled.ANY_FILE_OWED)
            assert await temp_db.fetch_all("SELECT 1 FROM visibility_members LIMIT 1")
            assert await temp_db.fetch_all(_RECORDED_OF, kinds) == []

    with monkeypatch.context() as between:
        between.setattr(temp_db, "write", then_the_press)
        await bm._drop_stale(temp_db, fill)
    assert pressed == [press]
    assert await temp_db.fetch_all(_KEPT_OF, kinds) == []
    await _counted_out(temp_db)
    await bm.fill_in_background(temp_db)

    async with temp_db.write() as connection:
        assert await visibility.differences(connection) == []


@pytest.mark.parametrize("fill", bm.CHECKED_ONCE, ids=lambda one: one.marker)
async def test_a_library_of_version_fifty_seven_recounts_what_is_kept_by_a_name_once(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
    fill: bm.Fill,
) -> None:
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    monkeypatch.setattr(bm, "RUN_FILLS", False)
    await _filed(temp_db, world, 3)
    await _counted_out(temp_db)
    async with temp_db.write() as connection:
        changed = await connection.execute(
            "UPDATE viewer_entity_counts SET permitted = permitted + 1"
            " WHERE kind IN (SELECT value FROM json_each(?))",
            (json.dumps(list(fill.sources)),),
        )
        assert changed.rowcount > 0
        assert await visibility.differences(connection) != []
        await visibility.initialize(connection, 57)
    assert await bm._sets_to_check(temp_db) == [bm.BY_COLUMN, *bm.CHECKED_ONCE]

    await bm.check_columns(temp_db)

    assert await bm.fill_owed(temp_db) is False
    async with temp_db.write() as connection:
        assert await visibility.differences(connection) == []
    assert await bm._sets_to_check(temp_db) == [bm.BY_COLUMN]
