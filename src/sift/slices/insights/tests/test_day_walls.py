# SPDX-License-Identifier: AGPL-3.0-or-later
"""A day's Theater walls are read once and shared by every figure that counts them, and working a
day's hidden part out again counts only what Hidden can move."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from sift.slices.insights import store
from sift.slices.insights.metrics import FROM_WALLS, NEVER_HIDDEN, STATEMENTS
from sift.slices.insights.metrics_viewing import DAY_WALLS
from sift.slices.insights.store import count_day
from sift.slices.insights.tests.conftest import DAY, World, at
from sift.testing.steps import Counted

pytestmark = pytest.mark.integration

MINUTE = 60_000


async def _cells(world: World, count: int) -> None:
    """A wall whose cells each played two seconds: too short to be views, so the walls are all
    there is to count."""
    clip = await world.add_file("video")
    await world.wall("s-1", at(20), None)
    for n in range(count):
        await world.sit(clip, at(20) + n * 5, 2_000, screen="theater", theater_session="s-1")


def test_the_figures_that_share_the_walls() -> None:
    assert {
        "viewed_ms",
        "viewed_ms:kind",
        "viewed_ms:hour",
        "viewed_ms:weekday",
        "sittings",
        "sittings:kind",
        "theater_ms:wall",
    } == FROM_WALLS


async def test_a_days_walls_are_read_once_for_every_figure(world: World) -> None:
    await _cells(world, 300)
    alone = Counted(world.db.path)
    await count_day(alone.fetch_all, world.user, DAY, ["theater_ms:wall"])
    counted = Counted(world.db.path)
    rows = await count_day(counted.fetch_all, world.user, DAY, FROM_WALLS)
    assert {row.metric for row in rows} == FROM_WALLS
    assert counted.texts.count(DAY_WALLS) == 1
    walls = counted.each[counted.texts.index(DAY_WALLS)]
    # Seven figures cost the one reading of the plays and a share of it each, never a reading each.
    others = [
        steps for text, steps in zip(counted.texts, counted.each, strict=True) if ":walls" in text
    ]
    assert len(others) == len(FROM_WALLS)
    assert max(others) < walls / 2
    assert counted.steps < 3 * alone.steps


async def test_a_day_asked_nothing_about_theater_reads_no_walls(world: World) -> None:
    await _cells(world, 1)
    counted = Counted(world.db.path)
    await count_day(counted.fetch_all, world.user, DAY, ["files_viewed"])
    assert DAY_WALLS not in counted.texts


async def test_an_hours_figure_costs_the_hours_a_sitting_touched(world: World) -> None:
    clip = await world.add_file("image")
    for n in range(200):
        await world.sit(clip, at(9) + n * 60, 30_000)
    counted = Counted(world.db.path)
    rows = await count_day(
        counted.fetch_all, world.user, DAY, ["viewed_ms:hour", "viewed_ms:weekday"]
    )
    hours = {row.key: row.whole for row in rows if row.metric == "viewed_ms:hour"}
    assert hours == {"09": 60 * 30_000, "10": 60 * 30_000, "11": 60 * 30_000, "12": 20 * 30_000}
    hour, weekday = counted.each[-2:]
    assert hour < 4 * weekday


async def test_two_walls_one_hidden_keep_their_own_time_and_hours(world: World) -> None:
    """A wall shown 20:30 to 21:00 and again 21:30 to 22:15, 75 minutes; one all hidden 22:00 to
    22:20: 95 minutes in two sittings, 20 minutes and one sitting of them hidden."""
    shown = await world.add_file("video", length_ms=7_200_000)
    hidden = await world.add_file("video", length_ms=7_200_000, hidden=True)
    await world.wall("s-1", at(20, 30), None, "layout-1")
    await world.wall("s-2", at(22), None)
    for file, start, minutes, session in (
        (shown, at(20, 30), 30, "s-1"),
        (hidden, at(20, 40), 10, "s-1"),
        (shown, at(21, 30), 45, "s-1"),
        (hidden, at(22), 20, "s-2"),
    ):
        await world.sit(file, start, minutes * MINUTE, screen="theater", theater_session=session)
    rows = await count_day(world.db.fetch_all, world.user, DAY, FROM_WALLS)
    read = {(row.metric, row.key): (row.whole, row.hidden) for row in rows}
    whole = (95 * MINUTE, 20 * MINUTE)
    assert read == {
        ("viewed_ms", ""): whole,
        ("viewed_ms:kind", "theater"): whole,
        ("viewed_ms:weekday", str(DAY.weekday())): whole,
        ("sittings", ""): (2, 1),
        ("sittings:kind", "theater"): (2, 1),
        ("theater_ms:wall", "layout-1"): (75 * MINUTE, 0),
        ("theater_ms:wall", ""): (20 * MINUTE, 20 * MINUTE),
        ("viewed_ms:hour", "20"): (30 * MINUTE, 0),
        ("viewed_ms:hour", "21"): (30 * MINUTE, 0),
        ("viewed_ms:hour", "22"): (35 * MINUTE, 20 * MINUTE),
    }


def test_the_figures_nothing_hidden_moves() -> None:
    assert {
        "decided",
        "decided:queue",
        "faces_named",
        "faces_found",
        "fingerprints_made",
        "work_ms:family",
        "session_ms:session",
        "session_ms:device",
    } == NEVER_HIDDEN


async def test_a_moved_stamp_counts_only_what_hidden_can_move(world: World) -> None:
    clip = await world.add_file("video")
    await world.sit(clip, at(10), MINUTE)
    asked: list[Any] = []

    async def fetch(statement: Any, params: Any = ()) -> Any:
        asked.append(statement)
        return await world.db.fetch_all(statement, params)

    kept = [
        store.DayRow(DAY.isoformat(), "decided", "", 4, 0),
        store.DayRow(DAY.isoformat(), "viewed_ms", "", MINUTE, 0),
    ]
    await world.set_hidden(clip, True)
    assert await store.resplit(fetch, world.user, DAY, kept[:1]) == kept[:1]
    assert asked == []
    split = await store.resplit(fetch, world.user, DAY, kept)
    assert [(row.whole, row.hidden) for row in split] == [(4, 0), (MINUTE, MINUTE)]
    assert STATEMENTS["viewed_ms"] in asked and STATEMENTS["decided"] not in asked


async def test_a_wall_past_midnight_is_each_days_own_part(world: World) -> None:
    """A wall from 23:30 to 00:45 is 30 minutes and the sitting here, 45 minutes and none after."""
    clip = await world.add_file("video", length_ms=7_200_000)
    await world.wall("s-1", at(23, 30), None)
    await world.sit(clip, at(23, 30), 75 * MINUTE, screen="theater", theater_session="s-1")
    asked = ["viewed_ms:hour", "sittings"]
    first = await count_day(world.db.fetch_all, world.user, DAY, asked)
    after = await count_day(world.db.fetch_all, world.user, DAY + timedelta(days=1), asked)
    assert [(row.metric, row.key, row.whole) for row in first] == [
        ("sittings", "", 1),
        ("viewed_ms:hour", "23", 30 * MINUTE),
    ]
    assert [(row.metric, row.key, row.whole) for row in after] == [
        ("viewed_ms:hour", "00", 45 * MINUTE)
    ]
