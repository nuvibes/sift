# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast

import pytest

from sift.kernel.vocabulary import MOVE_QUEUE, RENAME_QUEUE
from sift.slices.insights import router as page
from sift.slices.insights import router_blocks as blocks
from sift.slices.insights import statements as st
from sift.slices.insights.models import Bar, BarPart, Calendar, Chart, DayValue
from sift.slices.insights.store import DayRow, count_day, day_bounds
from sift.slices.insights.tests.conftest import DAY, World, at

pytestmark = pytest.mark.integration

MINUTE = 60_000
HOUR = 60 * MINUTE
NEXT = DAY + timedelta(days=1)


def _by(rows: list[DayRow], metric: str) -> dict[str, tuple[int, int]]:
    return {row.key: (row.whole, row.hidden) for row in rows if row.metric == metric}


async def _count(world: World, day: date = DAY) -> list[DayRow]:
    return await count_day(world.db.fetch_all, world.user, day)


async def _an_ordinary_day(world: World) -> None:
    a = await world.add_file("video")
    b = await world.add_file("video")
    c = await world.add_file("image", length_ms=None, hidden=True)
    await world.sit(a, at(9, 50), 5 * MINUTE)
    await world.sit(b, at(11), 20_000)
    await world.sit(c, at(12), 0)
    await world.wall("evening", at(21, 30), at(23), arrangement="wall-one")
    for cell in (
        await world.add_file("video", length_ms=2 * HOUR),
        await world.add_file("video", length_ms=2 * HOUR),
    ):
        await world.sit(cell, at(21, 30), 90 * MINUTE, screen="theater", theater_session="evening")


async def test_time_viewed_is_the_views_and_the_wall_once(world: World) -> None:
    await _an_ordinary_day(world)
    counted = await _count(world)
    assert _by(counted, "viewed_ms") == {"": (95 * MINUTE, 0)}
    assert _by(counted, "viewed_ms:kind") == {"video": (5 * MINUTE, 0), "theater": (90 * MINUTE, 0)}
    assert _by(counted, "sittings") == {"": (3, 1)}
    assert _by(counted, "sittings:kind") == {"video": (1, 0), "image": (1, 1), "theater": (1, 0)}
    assert _by(counted, "files_viewed") == {"": (2, 1)}
    assert _by(counted, "theater_files") == {"wall-one": (2, 0)}
    assert _by(counted, "theater_ms:wall") == {"wall-one": (90 * MINUTE, 0)}


async def test_each_hour_holds_only_the_time_viewed_in_it(world: World) -> None:
    await _an_ordinary_day(world)
    counted = await _count(world)
    assert _by(counted, "viewed_ms:hour") == {
        "09": (5 * MINUTE, 0),
        "21": (30 * MINUTE, 0),
        "22": (60 * MINUTE, 0),
    }
    assert _by(counted, "viewed_ms:weekday") == {"2": (95 * MINUTE, 0)}


async def test_an_evening_past_midnight_is_shared_between_its_hours(world: World) -> None:
    film = await world.add_file("video", length_ms=4 * HOUR)
    await world.sit(film, at(23, 15), 150 * MINUTE)
    counted, after = await _count(world), await _count(world, NEXT)
    assert _by(counted, "viewed_ms:hour") == {"23": (45 * MINUTE, 0)}
    assert _by(after, "viewed_ms:hour") == {"00": (60 * MINUTE, 0), "01": (45 * MINUTE, 0)}
    assert _by(counted, "viewed_ms") == {"": (45 * MINUTE, 0)}
    assert _by(after, "viewed_ms") == {"": (105 * MINUTE, 0)}
    assert _by(counted, "sittings") == {"": (1, 0)} and "sittings" not in {r.metric for r in after}


async def test_the_times_somebody_sat_down_and_the_first_and_last(world: World) -> None:
    await _an_ordinary_day(world)
    counted = await _count(world)
    assert _by(counted, "pickups") == {"": (4, 1)}
    assert _by(counted, "earliest_start") == {"": (590, 0)}
    assert _by(counted, "latest_finish") == {"": (1290, 0)}


async def test_the_latest_finish_follows_the_evening_past_midnight(world: World) -> None:
    late = await world.add_file("video", length_ms=HOUR)
    await world.sit(late, at(23, 50), 10 * MINUTE)
    await world.sit(late, at(0, 10, NEXT), 20 * MINUTE)
    await world.sit(late, at(2, 0, NEXT), 20 * MINUTE)
    assert _by(await _count(world), "latest_finish") == {"": (1470, 0)}
    assert _by(await _count(world, NEXT), "earliest_start") == {"": (120, 0)}


async def _opinion(
    world: World, subject: str, kind: str, before: int | None, after: int | None, when: int
) -> None:
    await world.run(
        "INSERT INTO opinions (id, user_id, subject_kind, subject_id, kind, before, after, at)"
        " VALUES (lower(hex(randomblob(8))), ?, 'asset', ?, ?, ?, ?, ?)",
        (world.user, subject, kind, before, after, when),
    )


async def test_the_opinions_of_a_day(world: World) -> None:
    x = await world.add_file("video")
    y = await world.add_file("video", hidden=True)
    await _opinion(world, x, "rating", None, 3, at(10))
    await _opinion(world, x, "rating", 3, 4, at(11))
    await _opinion(world, y, "rating", None, 2, at(12))
    await _opinion(world, x, "favorite", 0, 1, at(10))
    await _opinion(world, x, "favorite", 1, 0, at(11))
    await _opinion(world, x, "favorite", 0, 1, at(12))
    await _opinion(world, x, "o", 0, 1, at(13))
    await _opinion(world, x, "o", 1, 2, at(14))
    await _opinion(world, x, "o", 2, 1, at(15))
    counted = await _count(world)
    assert _by(counted, "rated") == {"": (2, 1)}
    assert _by(counted, "rated:file") == {x: (1, 0), y: (1, 1)}
    assert _by(counted, "starred") == {"": (1, 0)}
    assert _by(counted, "o") == {"": (2, 0)}


async def test_a_file_rated_on_two_days_is_one_file_rated_that_week(world: World) -> None:
    x = await world.add_file("video")
    y = await world.add_file("video", hidden=True)
    await _opinion(world, x, "rating", None, 3, at(10))
    await _opinion(world, y, "rating", None, 5, at(10))
    await _opinion(world, x, "rating", 3, 4, at(10, 0, NEXT))
    await _opinion(world, x, "favorite", 0, 1, at(10))
    await _opinion(world, x, "favorite", 0, 1, at(10, 0, NEXT))
    rows = [*await _count(world), *await _count(world, NEXT)]
    week = page.Book.of(rows, locked=False)
    assert week.total("rated") == 3
    assert week.files("rated:file") == (2, 1)
    assert week.files("starred:file") == (1, 0)
    assert page.Book.of(rows, locked=True).files("rated:file") == (1, 0)
    assert week.files_figure("Rated", "rated:file").value == 2


async def _decision(
    world: World,
    queue: str,
    verb: str,
    *,
    undone: bool = False,
    files: tuple[str, ...] = (),
    payload: dict[str, Any] | None = None,
) -> None:
    decision = f"d-{world._id('d')}"
    await world.run(
        "INSERT INTO workbench_decisions (id, queue, user_id, title, detail, payload, decided_at,"
        " reversed_at, verb, actor_kind, actor_id) VALUES (?, ?, ?, 't', '', ?, ?, ?, ?, 'user', ?)",
        (
            decision,
            queue,
            world.user,
            json.dumps(payload or {}),
            at(15),
            at(16) if undone else None,
            verb,
            world.user,
        ),
    )
    for asset in files:
        await world.run(
            "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
            " VALUES (?, 'asset', ?)",
            (decision, asset),
        )


async def test_the_organizing_of_a_day(world: World) -> None:
    p = await world.add_file("video")
    q = await world.add_file("video", hidden=True)
    await _decision(world, "duplicates", "decided")
    await _decision(world, "duplicates", "decided")
    await _decision(world, "duplicates", "decided", undone=True)
    await _decision(world, RENAME_QUEUE, "renamed", files=(p,))
    await _decision(world, MOVE_QUEUE, "moved", files=(p,))
    await _decision(world, "ledger", "filed", files=(p, q))
    await _decision(world, "ledger", "filed", files=(p,))
    await _decision(
        world,
        "identified",
        "decided",
        payload={"act": "named-groups", "track_ids": ["a", "b", "c"]},
    )
    counted = await _count(world)
    assert _by(counted, "decided") == {"": (3, 0)}
    assert _by(counted, "decided:queue") == {"duplicates": (2, 0), "identified": (1, 0)}
    assert _by(counted, "faces_named") == {"": (3, 0)}
    assert _by(counted, "files_filed") == {"": (2, 1)}


async def test_what_sift_did_in_a_day(world: World) -> None:

    async def run(family: str, files: dict[str, Any], worker_ms: int, finished: bool) -> None:
        await world.run(
            "INSERT INTO work_runs (id, family, started_at, updated_at, finished_at, worker_ms,"
            " files) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                world._id("r"),
                family,
                at(10),
                at(10),
                at(11) if finished else None,
                worker_ms,
                json.dumps(files),
            ),
        )

    await run("fingerprint", {"video": {"n": 12, "bytes": 9}, "image": {"n": 3}}, 60_000, True)
    await run("fingerprint", {"video": {"n": 100}}, 5_000, False)
    await run("scan", {}, 30_000, True)
    face_file = await world.add_file("video")
    for when in (at(10), at(11), at(10, 0, NEXT)):
        await world.run(
            "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality,"
            " created_at) VALUES (?, ?, 0, 1, 1, 1.0, ?)",
            (world._id("f"), face_file, when * 1000),
        )
    counted = await _count(world)
    assert _by(counted, "fingerprints_made") == {"": (15, 0)}
    assert _by(counted, "work_ms:family") == {"fingerprint": (60_000, 0), "scan": (30_000, 0)}
    assert _by(counted, "faces_found") == {"": (2, 0)}


async def test_fingerprints_made_beside_other_work_are_counted_once_a_file(world: World) -> None:

    async def run(family: str, files: dict[str, Any], products: str) -> None:
        await world.run(
            "INSERT INTO work_runs (id, family, started_at, updated_at, finished_at, files,"
            " products) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (world._id("r"), family, at(10), at(10), at(11), json.dumps(files), products),
        )

    made = {"fingerprints": {"n": 12, "ms": 5}, "music": {"n": 9, "ms": 5}, "previews": {"n": 40}}
    await run("generate", {"video": {"n": 40}}, json.dumps(made))
    await run("generate", {"video": {"n": 7}}, json.dumps({"previews": {"n": 7}}))
    await run("generate", {"video": {"n": 5}}, "not a record")
    await run("fingerprint", {"video": {"n": 3}}, json.dumps({"fingerprints": {"n": 3}}))

    assert _by(await _count(world), "fingerprints_made") == {"": (15, 0)}


def test_two_families_activity_names_alike_are_one_row() -> None:
    rows = [
        DayRow(DAY.isoformat(), "work_ms:family", "retired-one", 3 * HOUR, 0),
        DayRow(DAY.isoformat(), "work_ms:family", "retired-two", 2 * HOUR, 0),
    ]
    period = st.period_of("day", DAY, DAY, None)
    block = blocks._machine(
        cast(Any, SimpleNamespace(book=page.Book.of(rows, locked=False), period=period))
    )
    assert [(row.piece.text, row.value) for row in block.lists[0].rows] == [("Other", 5 * HOUR)]


def test_a_period_starts_where_the_calendar_says() -> None:
    today = date(2026, 9, 29)
    week = st.period_of("week", date(2026, 3, 15), today, None)
    assert (week.start, week.end) == (date(2026, 3, 9), date(2026, 3, 15))
    month = st.period_of("month", date(2028, 2, 10), today, None)
    assert (month.start, month.end) == (date(2028, 2, 1), date(2028, 2, 29))
    year = st.period_of("year", date(2026, 6, 1), today, None)
    assert (year.start, year.end) == (date(2026, 1, 1), date(2026, 12, 31))


def test_every_day_is_bound_by_its_own_local_midnights() -> None:
    day = date(2026, 1, 1)
    while day.year == 2026:
        start, end = day_bounds(day)
        opened = datetime.fromtimestamp(start)
        assert (opened.date(), opened.hour, opened.minute) == (day, 0, 0)
        assert end == day_bounds(day + timedelta(days=1))[0]
        assert end - start in (23 * 3600, 24 * 3600, 25 * 3600)
        day += timedelta(days=1)


def test_a_daily_average_divides_by_the_days_sift_was_counting() -> None:
    september = st.period_of("month", date(2026, 9, 29), date(2026, 9, 29), None)
    assert blocks._days_counted(september, None) == 29
    assert blocks._days_counted(september, date(2026, 9, 22)) == 8
    assert blocks._days_counted(september, date(2025, 1, 1)) == 29


def test_a_headlines_parts_add_up_to_its_whole() -> None:
    march = st.period_of("month", date(2026, 3, 1), date(2026, 9, 29), None)
    parts = {
        "video": 384 * MINUTE,
        "image": 438 * MINUTE,
        "gif": 144 * MINUTE,
        "theater": 594 * MINUTE,
    }
    line = st.viewed(march, sum(parts.values()), parts)
    assert "".join(piece.text for piece in line) == (
        "You viewed 26 hours in March: 7 of videos, 7 of pictures, 2 of GIFs, 10 in Theater."
    )


def test_a_headline_under_two_hours_shares_out_its_minutes() -> None:
    march = st.period_of("month", date(2026, 3, 1), date(2026, 9, 29), None)
    parts = {"video": 3_030_000, "image": 2_070_000}
    line = st.viewed(march, 5_100_000, parts)
    assert "".join(piece.text for piece in line) == (
        "You viewed 1 hour 25 minutes in March: 51 minutes of videos, 34 minutes of pictures."
    )


def test_shares_add_up() -> None:
    assert st.shares_of([1, 1, 1], 10) == [4, 3, 3]
    assert st.shares_of([0, 0], 5) == [0, 0]
    assert sum(st.shares_of([7, 13, 29, 51], 97)) == 97


@pytest.mark.parametrize(
    ("ms", "words"),
    [
        (0, "0 min"),
        (59_000, "under a minute"),
        (90_000, "2 min"),
        (3_570_000, "1 h"),
        (72 * MINUTE, "1 h 12 min"),
        (25 * HOUR, "1 d 1 h"),
        (24 * HOUR, "1 d"),
    ],
)
def test_a_length_on_a_tile_is_the_short_form(ms: int, words: str) -> None:
    assert st.figure_said(ms, "ms") == words


def test_a_sentence_spells_the_same_length_out() -> None:
    assert st.duration(72 * MINUTE) == "1 hour 12 minutes"
    assert st.duration(41 * HOUR) == "41 hours"
    assert st.duration(20_000) == "less than a minute"


def test_a_count_past_a_hundred_thousand_is_about_the_nearest_thousand() -> None:
    assert (st.count(100_000), st.count(100_500), st.count(1_240)) == (
        "100,000",
        "about 101,000",
        "1,240",
    )


def test_every_bar_and_every_day_carries_its_words() -> None:
    chart = Chart(
        unit="ms",
        bars=[
            Bar(
                label="Mon",
                parts=[
                    BarPart(kind="video", value=72 * MINUTE),
                    BarPart(kind="theater", value=30 * MINUTE),
                ],
            )
        ],
    )
    assert [part.said for part in chart.bars[0].parts] == ["1 h 12 min", "30 min"]
    assert chart.bars[0].said == "1 h 42 min"
    calendar = Calendar(unit="ms", days=[DayValue(day=DAY.isoformat(), value=3 * HOUR)])
    assert calendar.days[0].said == "3 h"


def test_a_figures_trend_is_the_charts_bars() -> None:
    rows = [
        DayRow("2026-03-10", "sittings", "", 2, 0),
        DayRow("2026-03-13", "sittings", "", 5, 0),
        DayRow("2026-03-13", "viewed_ms:hour", "21", 3 * MINUTE, 0),
    ]
    book = page.Book.of(rows, locked=False)
    today = date(2026, 9, 29)
    week = st.period_of("week", date(2026, 3, 10), today, None)
    assert blocks._trend(week, book, "sittings") == [0, 2, 0, 0, 5, 0, 0]
    year = st.period_of("year", date(2026, 3, 10), today, None)
    assert blocks._trend(year, book, "sittings") == [0, 0, 7, 0, 0, 0, 0, 0, 0, 0, 0, 0]
    day = st.period_of("day", date(2026, 3, 13), today, None)
    assert blocks._trend(day, book, "sittings") == []
    assert blocks._trend(day, book, "viewed_ms")[21] == 3 * MINUTE
