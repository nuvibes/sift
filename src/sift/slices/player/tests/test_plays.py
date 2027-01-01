# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from typing import Any

import pytest

from sift.kernel.access import Repository
from sift.kernel.db import Database
from sift.slices.player.plays import Place, plays_of_asset, record_play
from sift.testing.fixtures import Actors, World

pytestmark = pytest.mark.unit


async def _rows(database: Database) -> list[dict[str, object]]:
    found = await database.fetch_all("SELECT * FROM plays ORDER BY id")
    return [dict(row) for row in found]


def _within_a_second(row: Any, seconds_before: int) -> bool:
    return abs(int(str(row["started_at"])) - (int(str(row["made_at"])) - seconds_before)) <= 1


async def test_a_sitting_is_kept_whole(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    await record_play(
        temp_db,
        user_id=actors.admin.id,
        asset_id=world.solo,
        watch_ms=42_000,
        already_reported_ms=None,
        position_ms=41_500,
        heat={3: 1200, 1: 800},
    )

    (row,) = await _rows(temp_db)
    assert row["user_id"] == actors.admin.id and row["asset_id"] == world.solo
    assert row["duration_ms"] == 42_000
    assert row["ended_at_ms"] == 41_500
    assert json.loads(str(row["heat"])) == {"1": 800, "3": 1200}
    assert _within_a_second(row, 42)


async def test_a_sitting_records_the_length_of_its_file(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    await record_play(
        temp_db,
        user_id=actors.admin.id,
        asset_id=world.solo,
        watch_ms=5_000,
        already_reported_ms=None,
        position_ms=None,
        heat={},
        length_ms=754_000,
    )

    (row,) = await _rows(temp_db)
    assert row["length_ms"] == 754_000


async def test_no_replay_map_is_not_an_empty_one(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    await record_play(
        temp_db,
        user_id=actors.admin.id,
        asset_id=world.solo,
        watch_ms=1_000,
        already_reported_ms=None,
        position_ms=None,
        heat={},
    )

    (row,) = await _rows(temp_db)
    assert row["heat"] is None and row["ended_at_ms"] is None


async def test_the_second_piece_of_a_sitting_counts_back_over_the_whole_of_it(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    await record_play(
        temp_db,
        user_id=actors.admin.id,
        asset_id=world.solo,
        watch_ms=30_000,
        already_reported_ms=None,
        position_ms=30_000,
        heat={},
    )
    await record_play(
        temp_db,
        user_id=actors.admin.id,
        asset_id=world.solo,
        watch_ms=20_000,
        already_reported_ms=30_000,
        position_ms=50_000,
        heat={},
    )

    first, second = await _rows(temp_db)
    assert _within_a_second(first, 30)
    assert _within_a_second(second, 50)
    assert first["duration_ms"] == 30_000 and second["duration_ms"] == 20_000


async def test_what_a_file_has_been_watched_is_three_numbers(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    for milliseconds in (10_000, 5_000):
        await record_play(
            temp_db,
            user_id=actors.admin.id,
            asset_id=world.solo,
            watch_ms=milliseconds,
            already_reported_ms=None,
            position_ms=None,
            heat={},
        )
    await record_play(
        temp_db,
        user_id=actors.guest.id,
        asset_id=world.solo,
        watch_ms=99_000,
        already_reported_ms=None,
        position_ms=None,
        heat={},
    )

    watched = await plays_of_asset(temp_db, actors.admin.id, world.solo)

    assert watched.sittings == 2
    assert watched.watched_ms == 15_000
    assert watched.last_at is not None


async def test_a_file_nobody_has_watched_answers_nothing_rather_than_no_row(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    watched = await plays_of_asset(temp_db, actors.admin.id, world.twin)

    assert watched == type(watched)(sittings=0, watched_ms=0, last_at=None)


async def test_a_sitting_outlives_the_file_it_measured(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    await record_play(
        temp_db,
        user_id=actors.admin.id,
        asset_id=world.solo,
        watch_ms=1_000,
        already_reported_ms=None,
        position_ms=None,
        heat={},
    )

    await temp_db.execute("DELETE FROM assets WHERE id = ?", (world.solo,))

    (row,) = await _rows(temp_db)
    assert row["asset_id"] == world.solo and row["duration_ms"] == 1_000


async def test_two_pieces_of_one_sitting_are_one_row(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    for watch_ms, already, position, heat in (
        (30_000, None, 30_000, {1: 9_000}),
        (20_000, 30_000, 50_000, {1: 1_000, 4: 5_000}),
    ):
        await record_play(
            temp_db,
            user_id=actors.admin.id,
            asset_id=world.solo,
            watch_ms=watch_ms,
            already_reported_ms=already,
            position_ms=position,
            heat=heat,
            sitting="one-sitting",
            seeks=2,
        )

    (row,) = await _rows(temp_db)
    assert row["duration_ms"] == 50_000 and row["ended_at_ms"] == 50_000
    assert row["seeks"] == 4
    assert json.loads(str(row["heat"])) == {"1": 10_000, "4": 5_000}
    assert _within_a_second(row, 30)


@pytest.mark.parametrize("stored", ["not json", "[1, 2]", '{"one": 5}'])
async def test_a_stored_replay_map_nobody_can_read_costs_the_map_and_not_the_sitting(
    temp_db: Database, access: Repository, world: World, actors: Actors, stored: str
) -> None:
    for watch_ms, already, heat in ((30_000, None, {1: 9_000}), (20_000, 30_000, {4: 5_000})):
        await record_play(
            temp_db,
            user_id=actors.admin.id,
            asset_id=world.solo,
            watch_ms=watch_ms,
            already_reported_ms=already,
            position_ms=watch_ms,
            heat=heat,
            sitting="one-sitting",
        )
        if already is None:
            async with temp_db.write() as connection:
                await connection.execute("UPDATE plays SET heat = ?", (stored,))

    (row,) = await _rows(temp_db)
    assert row["duration_ms"] == 50_000
    assert json.loads(str(row["heat"])) == {"4": 5_000}


async def test_a_picture_is_one_sitting_and_not_two(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    await record_play(
        temp_db,
        user_id=actors.admin.id,
        asset_id=world.solo,
        watch_ms=0,
        already_reported_ms=None,
        position_ms=0,
        heat={},
        sitting="a-look",
    )
    await record_play(
        temp_db,
        user_id=actors.admin.id,
        asset_id=world.solo,
        watch_ms=4_000,
        already_reported_ms=0,
        position_ms=0,
        heat={},
        sitting="a-look",
    )

    (row,) = await _rows(temp_db)
    assert row["duration_ms"] == 4_000
    watched = await plays_of_asset(temp_db, actors.admin.id, world.solo)
    assert watched.sittings == 1 and watched.watched_ms == 4_000


async def test_two_sittings_with_one_file_stay_two_rows(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    for name in ("first-look", "second-look"):
        await record_play(
            temp_db,
            user_id=actors.admin.id,
            asset_id=world.solo,
            watch_ms=5_000,
            already_reported_ms=None,
            position_ms=5_000,
            heat={},
            sitting=name,
        )

    assert len(await _rows(temp_db)) == 2


async def test_a_report_with_no_sitting_writes_its_own_row(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    for _ in range(2):
        await record_play(
            temp_db,
            user_id=actors.admin.id,
            asset_id=world.solo,
            watch_ms=1_000,
            already_reported_ms=None,
            position_ms=None,
            heat={},
        )

    rows = await _rows(temp_db)
    assert len(rows) == 2 and all(row["sitting"] is None for row in rows)


async def test_where_a_sitting_happened_is_written_by_its_first_piece(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    first = Place(
        screen="theater",
        opened_from=None,
        kind="image",
        loop_id=None,
        kept_filter_id=None,
        theater_session="an-evening-wall",
    )
    later = Place(screen="panel", opened_from="search", kind="video", loop_id="a-loop")
    for watch_ms, already, place in ((0, None, first), (6_000, 0, later)):
        await record_play(
            temp_db,
            user_id=actors.admin.id,
            asset_id=world.solo,
            watch_ms=watch_ms,
            already_reported_ms=already,
            position_ms=0,
            heat={},
            sitting="one-look",
            place=place,
        )

    (row,) = await _rows(temp_db)
    assert (row["screen"], row["kind"], row["theater_session"]) == (
        "theater",
        "image",
        "an-evening-wall",
    )
    assert row["opened_from"] is None and row["loop_id"] is None
    assert row["duration_ms"] == 6_000


async def test_a_report_that_says_nothing_about_where_stores_nothing(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    await record_play(
        temp_db,
        user_id=actors.admin.id,
        asset_id=world.solo,
        watch_ms=1_000,
        already_reported_ms=None,
        position_ms=None,
        heat={},
    )

    (row,) = await _rows(temp_db)
    for column in ("screen", "opened_from", "kind", "loop_id", "kept_filter_id", "theater_session"):
        assert row[column] is None, column
