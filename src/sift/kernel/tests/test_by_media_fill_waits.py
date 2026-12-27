# SPDX-License-Identifier: AGPL-3.0-or-later
"""The counts filled after start wait while a share's counts are owed past its press, so no page
is counted against a grant still being decided; a fill that fails stops where its last write put
it, and a stop of the server is not swallowed."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from structlog.testing import capture_logs

from sift.kernel.access import Repository, visibility
from sift.kernel.access import visibility_by_media as bm
from sift.kernel.db import Connection, Database
from sift.testing.fixtures import Actors, World
from sift.testing.logs import uncached_log

_OWED = "INSERT INTO visibility_owed (asset_id, user_id, concealed, owed) VALUES (?, ?, 0, 1)"
_UNFILL = "UPDATE visibility_by_media SET upto = '', done = 0"
_HELD = "SELECT upto, done FROM visibility_by_media"


async def _held(database: Database) -> tuple[str, int]:
    (row,) = await database.fetch_all(_HELD)
    return str(row["upto"]), int(row["done"])


async def test_a_library_with_no_marker_owes_no_fill(temp_db: Database) -> None:
    assert await temp_db.fetch_all(bm.BY_MEDIA.sql(bm._HOLDS)) == []
    assert await bm.fill_owed(temp_db) is False


async def test_a_write_to_a_library_with_no_such_set_lands_and_asks_no_fill(
    temp_db: Database, access: Repository
) -> None:
    """A library from before a set was kept: the question a write asks of it has no table to ask."""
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
            # A share pressed just before: its counts owed, folded when this write ends.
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
