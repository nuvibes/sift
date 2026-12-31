# SPDX-License-Identifier: AGPL-3.0-or-later
"""The four blocks about using Sift: what each metric counts, whose it is, that no screen is named
by what it was about, and what each card says on a season of varied use, a single day and none."""

from __future__ import annotations

import json
import random
from datetime import date, timedelta

import pytest

from sift.slices.insights import metrics_use, use_voice
from sift.slices.insights.models import InsightsBlock
from sift.slices.insights.router_blocks import Book
from sift.slices.insights.router_use import OPENED_FROM, SCREENS, USE_METRICS, use_blocks
from sift.slices.insights.statements import Period
from sift.slices.insights.store import DayRow, count_day
from sift.slices.insights.tests.conftest import DAY, World, at

_MIN = 60_000
PERSON = "01JABCDEFGHJKMNPQRSTVWXYZ0"


async def _visit(
    world: World,
    started: int,
    minutes: int,
    kind: str,
    pages: list[tuple[str, str, int]],
    *,
    user: str | None = None,
    hidden: bool = False,
) -> str:
    """A visit to Sift of `minutes`, on a device of `kind`, with each page `(place, ref, front)`."""
    who = user or world.user
    sitting = world._id("s")
    began_ms, last_ms = started * 1000, started * 1000 + minutes * _MIN
    await world.run(
        "INSERT INTO app_sessions (id, user_id, device_id, client_kind, started_at_ms, last_at_ms)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (sitting, who, "device-" + kind, kind, began_ms, last_ms),
    )
    for n, (place, ref, front) in enumerate(pages):
        await world.run(
            "INSERT INTO page_visits (id, user_id, app_session_id, place, ref, hidden,"
            " opened_at_ms, last_at_ms, front_ms, device_id, client_kind)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (world._id("v"), who, sitting, place, ref, int(hidden), began_ms + n, last_ms,
             front, "device-" + kind, kind),
        )  # fmt: skip
    return sitting


async def _open(world: World, asset: str, started: int, place: str) -> None:
    play = await world.sit(asset, started, 600_000)
    await world.run("UPDATE plays SET opened_from = ? WHERE id = ?", (place, play))


async def _rows(world: World, first: date, last: date) -> list[DayRow]:
    rows: list[DayRow] = []
    day = first
    while day <= last:
        rows += await count_day(world.db.fetch_all, world.user, day)
        day += timedelta(days=1)
    return rows


def _said(blocks: list[InsightsBlock]) -> dict[str, tuple[str, str, str, str]]:
    """Each block as the card draws it: headline, heavy number's label and figure, context."""
    out = {}
    for block in blocks:
        data = block.model_dump(by_alias=True)
        if not data["floor_reached"]:
            out[data["id"]] = ("", "", "", "".join(p["text"] for p in data["statements"][0]))
            continue
        voice = data["voices"][0]
        figure = data["figures"][0]
        out[data["id"]] = (
            "".join(p["text"] for p in voice["headline"]),
            figure["label"],
            figure["said"],
            "".join(p["text"] for p in voice["context"]),
        )
    return out


def _period(span: str, start: date, end: date) -> Period:
    return Period(span=span, start=start, end=end, today=end)


# --- each metric ---------------------------------------------------------------------------


async def test_each_metric_counts_its_own_kind_of_thing(world: World) -> None:
    film = await world.add_file()
    await _visit(
        world, at(9), 40, "phone", [("wall", "library", 20 * _MIN), ("person", PERSON, 5 * _MIN)]
    )
    await _visit(world, at(20), 10, "computer", [("settings", "privacy", 3 * _MIN)])
    await _open(world, film, at(9, 5), "library")
    await _open(world, film, at(9, 30), "person")
    await _open(world, film, at(9, 50), "library")
    rows = {
        (row.metric, row.key): row.whole
        for row in await count_day(world.db.fetch_all, world.user, DAY)
    }
    assert rows[("sittings:opened_from", "library")] == 2
    assert rows[("sittings:opened_from", "person")] == 1
    assert rows[("session_ms:device", "phone")] == 25 * _MIN
    assert rows[("session_ms:device", "computer")] == 3 * _MIN
    assert rows[("front_ms:screen", "wall:library")] == 20 * _MIN
    assert rows[("front_ms:screen", "person")] == 5 * _MIN
    assert rows[("front_ms:screen", "settings")] == 3 * _MIN


async def test_a_screen_is_keyed_by_its_kind_and_no_id_is_read_or_shown(world: World) -> None:
    await _visit(
        world, at(9), 30, "phone", [("person", PERSON, 9 * _MIN), ("wall", "hidden", 9 * _MIN)]
    )
    await _visit(world, at(12), 30, "phone", [("wall", PERSON, 9 * _MIN)])
    rows = await count_day(world.db.fetch_all, world.user, DAY)
    keys = {row.key for row in rows if row.metric == "front_ms:screen"}
    assert keys == {"person"}, (
        "a person's page by its kind; the Hidden wall and a stray word not at all"
    )
    blocks = use_blocks(_period("day", DAY, DAY), Book.of(rows, locked=False))
    assert PERSON not in json.dumps([block.model_dump() for block in blocks])
    assert _said(blocks)["screens"][:3] == ("All on People", "People", "9 min")


def test_a_screen_sift_no_longer_has_is_not_named(world: World) -> None:
    day = DAY.isoformat()
    rows = [
        DayRow(day, "front_ms:screen", "wall:bygone", 30 * _MIN, 0),
        DayRow(day, "front_ms:screen", "person", 9 * _MIN, 0),
    ]
    screens = use_blocks(_period("day", DAY, DAY), Book.of(rows, locked=False))[-1]
    assert [(row.piece.text, row.value) for row in screens.lists[0].rows] == [("People", 9 * _MIN)]
    assert "bygone" not in screens.model_dump_json()


def test_the_walls_the_statement_names_are_the_walls_the_module_lists() -> None:
    for wall in metrics_use.WALLS:
        assert f"'{wall}'" in metrics_use.SCREEN_MS
        assert f"wall:{wall}" in SCREENS
    for place in metrics_use.PAGES:
        assert f"'{place}'" in metrics_use.SCREEN_MS
        assert place in SCREENS
    assert "'hidden'" not in metrics_use.SCREEN_MS
    assert set(OPENED_FROM.values()) - {"hidden"} <= set(SCREENS)


async def test_another_users_visits_and_views_are_never_counted(world: World) -> None:
    other = await world.add_user("u-other")
    film = await world.add_file()
    await _visit(world, at(9), 30, "tablet", [("wall", "favorites", 9 * _MIN)], user=other)
    await world.run(
        "INSERT INTO plays (id, user_id, asset_id, started_at, duration_ms, made_at, kind,"
        " length_ms, opened_from) VALUES ('p-other', ?, ?, ?, 600000, ?, 'video', 600000, 'loops')",
        (other, film, at(9), at(9) + 600),
    )
    mine = await count_day(world.db.fetch_all, world.user, DAY)
    assert [row for row in mine if row.metric in USE_METRICS] == []
    blocks = use_blocks(_period("day", DAY, DAY), Book.of(mine, locked=True))
    assert all(not block.floor_reached for block in blocks)


async def test_what_is_hidden_is_left_out_while_locked(world: World) -> None:
    hidden = await world.add_file(hidden=True)
    plain = await world.add_file()
    await _open(world, hidden, at(9), "hidden")
    await _open(world, plain, at(10), "library")
    await _visit(world, at(9), 30, "phone", [("person", PERSON, 9 * _MIN)], hidden=True)
    await _visit(world, at(11), 30, "phone", [("wall", "loops", 2 * _MIN)])
    rows = await count_day(world.db.fetch_all, world.user, DAY)
    locked = _said(use_blocks(_period("day", DAY, DAY), Book.of(rows, locked=True)))
    unlocked = _said(use_blocks(_period("day", DAY, DAY), Book.of(rows, locked=False)))
    assert locked["opened_from"][0] == "From Browse"
    assert locked["screens"][0] == "All on Loops"
    assert unlocked["screens"][0] == "Mostly People"

    def listed(locked: bool) -> list[str]:
        (_, opened, *_) = use_blocks(_period("day", DAY, DAY), Book.of(rows, locked=locked))
        return [row.piece.text for row in opened.lists[0].rows]

    assert listed(locked=False) == ["Browse", "Hidden"]
    assert listed(locked=True) == ["Browse"]


# --- the cards on real shapes ---------------------------------------------------------------

SEASON_START = date(2026, 1, 1)
SEASON_END = SEASON_START + timedelta(days=89)


async def _season(world: World) -> None:
    """Ninety days: gaps, short and long visits on three kinds of device, files opened from five
    places and time on eight screens. Fixed, so each card's words are known."""
    rng = random.Random(90)
    files = [await world.add_file() for _ in range(6)]
    places = ["library"] * 6 + ["person"] * 3 + ["favorites"] * 2 + ["search", "tag"]
    screens = [("wall", "library"), ("person", PERSON), ("wall", "favorites"), ("tag", "t"),
               ("settings", "general"), ("insights", ""), ("wall", "loops"), ("organize", "faces")]  # fmt: skip
    for offset in range(90):
        day = SEASON_START + timedelta(days=offset)
        if rng.random() < 0.2:
            continue
        for _ in range(rng.choice([1, 1, 2, 2, 3])):
            hour = rng.randint(7, 22)
            minutes = rng.choice([3, 8, 12, 20, 35, 70])
            kind = rng.choice(["phone", "phone", "computer", "app"])
            pages = [(*rng.choice(screens), rng.randint(1, max(1, minutes // 2)) * _MIN)
                     for _ in range(rng.randint(1, 4))]  # fmt: skip
            await _visit(world, at(hour, 0, day), minutes, kind, pages)
            await _open(world, rng.choice(files), at(hour, 1, day), rng.choice(places))


async def test_on_a_season_each_card_says_its_pattern(world: World) -> None:
    await _season(world)
    rows = await _rows(world, SEASON_START, SEASON_END)
    said = _said(use_blocks(_period("all", SEASON_START, SEASON_END), Book.of(rows, locked=True)))
    assert said == {
        "use_visits": (
            "You keep coming back",
            "Usual session",
            "10 min",
            "You had 132 sessions in 70 days, about 10 minutes each.",
        ),
        "opened_from": (
            "Mostly from Browse",
            "Opened from Browse",
            "62 views",
            "62 of your 132 views started from this screen.",
        ),
        "devices": (
            "Split between devices",
            "Phone",
            "19 h 47 min",
            "You spent 20 hours on your phone and 7 hours on a computer.",
        ),
        "screens": (
            "Settings and Organize, neck and neck",
            "Settings",
            "4 h 57 min",
            "You spent about 5 hours on each.",
        ),
    }


async def test_one_day_and_an_empty_period(world: World) -> None:
    await _season(world)
    one = SEASON_START + timedelta(days=1)
    rows = await _rows(world, one, one)
    said = _said(use_blocks(_period("day", one, one), Book.of(rows, locked=True)))
    assert said == {
        "use_visits": (
            "One session",
            "Your session",
            "5 min",
            "You spent 5 minutes in Sift.",
        ),
        "opened_from": (
            "From Browse",
            "Opened from Browse",
            "1 view",
            "You opened one file from this screen.",
        ),
        "devices": (
            "All on the Sift app",
            "Sift app",
            "5 min",
            "You spent 5 minutes in Sift on one kind of device.",
        ),
        "screens": (
            "All on Favorites",
            "Favorites",
            "5 min",
            "You spent 5 minutes on Favorites.",
        ),
    }
    empty = _said(
        use_blocks(_period("week", date(2025, 6, 2), date(2025, 6, 8)), Book.of([], locked=True))
    )
    assert set(empty.values()) == {
        ("", "", "", "There isn't enough activity in this period to show yet.")
    }


async def test_a_day_has_no_calendar_and_a_week_has_one_a_day(world: World) -> None:
    await _visit(world, at(9), 20, "phone", [("wall", "library", _MIN)])
    rows = await count_day(world.db.fetch_all, world.user, DAY)
    (day_block, *_) = use_blocks(_period("day", DAY, DAY), Book.of(rows, locked=True))
    assert day_block.calendar is None
    week = use_blocks(
        _period("week", DAY - timedelta(days=2), DAY + timedelta(days=4)),
        Book.of(rows, locked=True),
    )
    assert week[0].calendar is not None
    assert [one.value for one in week[0].calendar.days] == [0, 0, 1, 0, 0, 0, 0]


# --- the rules ------------------------------------------------------------------------------


def _days(*counts: int) -> dict[date, int]:
    return {DAY + timedelta(days=n): count for n, count in enumerate(counts) if count}


@pytest.mark.parametrize(
    ("lengths", "per_day", "rule"),
    [
        ([12 * _MIN], _days(1), "one"),
        ([40 * _MIN, 50 * _MIN], _days(1, 1), "long_stays"),
        ([2 * _MIN, 3 * _MIN, 4 * _MIN], _days(1, 1, 1), "quick"),
        ([10 * _MIN] * 8, _days(1, 1, 6), "busiest"),
        ([10 * _MIN] * 4, _days(2, 2), "steady"),
        ([10 * _MIN, 12 * _MIN], _days(2), "one_day"),
    ],
)
def test_each_visits_rule_has_its_figures(
    lengths: list[int], per_day: dict[date, int], rule: str
) -> None:
    voiced = use_voice.visits(lengths, per_day, 7)
    assert voiced is not None and voiced.rule == rule


def test_one_visit_is_never_a_usual_and_a_busy_day_says_its_weekday_or_date() -> None:
    one = use_voice.visits([12 * _MIN], _days(1), 1)
    assert one is not None and "usual" not in (one.headline + one.context).lower()
    busy = use_voice.visits([10 * _MIN] * 8, _days(1, 1, 6), 7)
    assert (
        busy is not None and busy.headline == f"{(DAY + timedelta(days=2)):%A} was your busiest day"
    )
    dated = use_voice.visits([10 * _MIN] * 8, _days(1, 1, 6), 30)
    assert dated is not None and dated.headline == "March 13 was your busiest day"
    assert use_voice.visits([], {}, 7) is None


@pytest.mark.parametrize(
    ("views", "rule", "headline"),
    [
        ({"Browse": 1}, "one", "From Browse"),
        ({"Browse": 6, "People": 3}, "home", "Browse is where you start"),
        (
            {"Browse": 3, "People": 3, "Tags": 2, "Search": 2, "Loops": 2},
            "all_over",
            "All over your library",
        ),
        ({"Browse": 4, "People": 3, "Tags": 2}, "mostly", "Mostly from Browse"),
    ],
)
def test_each_opened_from_rule(views: dict[str, int], rule: str, headline: str) -> None:
    voiced = use_voice.opened_from(views)
    assert voiced is not None and (voiced.rule, voiced.headline) == (rule, headline)


@pytest.mark.parametrize(
    ("time_on", "rule", "headline"),
    [
        ({"phone": 30 * _MIN}, "only", "All on your phone"),
        ({"phone": 80 * _MIN, "computer": 20 * _MIN}, "mostly", "Mostly on your phone"),
        ({"phone": 50 * _MIN, "app": 40 * _MIN}, "split", "Split between devices"),
    ],
)
def test_each_devices_rule(time_on: dict[str, int], rule: str, headline: str) -> None:
    voiced = use_voice.devices(time_on)
    assert voiced is not None and (voiced.rule, voiced.headline) == (rule, headline)
    assert use_voice.devices({"unknown": 5 * _MIN}) is None


@pytest.mark.parametrize(
    ("time_on", "rule", "headline"),
    [
        ({"People": 9 * _MIN}, "only", "All on People"),
        ({"Browse": 30 * _MIN, "People": 10 * _MIN}, "home", "Mostly Browse"),
        (
            {"Browse": 30 * _MIN, "People": 20 * _MIN, "Tags": 20 * _MIN},
            "most",
            "Most of your time on Browse",
        ),
        (
            {"Browse": 30 * _MIN, "People": 28 * _MIN, "Tags": 20 * _MIN},
            "even",
            "Browse and People, neck and neck",
        ),
    ],
)
def test_each_screens_rule(time_on: dict[str, int], rule: str, headline: str) -> None:
    voiced = use_voice.screens(time_on)
    assert voiced is not None and (voiced.rule, voiced.headline) == (rule, headline)
    assert use_voice.screens({}) is None


# --- the schema step ------------------------------------------------------------------------


async def test_version_nine_adds_up_again_from_the_first_recorded_visit(world: World) -> None:
    from sift.slices.insights import schema

    await world.run(
        "INSERT INTO insight_progress (user_id, added_up_to) VALUES (?, ?)",
        (world.user, "2026-03-20"),
    )
    await _visit(world, at(9), 30, "phone", [("wall", "library", _MIN)])
    async with world.db.write() as connection:
        await schema.initialize(connection, 8)
    row = await world.db.fetch_one("SELECT dirty_from, dirty_mark FROM insight_progress")
    assert row is not None and (row["dirty_from"], row["dirty_mark"]) == (DAY.isoformat(), 1)


async def test_version_ten_adds_up_again_so_a_visit_is_its_time_in_sift(world: World) -> None:
    """A library at version 9 holds days whose visits were counted by their span."""
    from sift.slices.insights import schema

    await world.run(
        "INSERT INTO insight_progress (user_id, added_up_to) VALUES (?, ?)",
        (world.user, "2026-03-20"),
    )
    await _visit(world, at(9), 30, "phone", [("wall", "library", _MIN)])
    async with world.db.write() as connection:
        await schema.initialize(connection, 9)
    row = await world.db.fetch_one("SELECT dirty_from, dirty_mark FROM insight_progress")
    assert row is not None and (row["dirty_from"], row["dirty_mark"]) == (DAY.isoformat(), 1)
