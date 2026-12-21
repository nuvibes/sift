# SPDX-License-Identifier: AGPL-3.0-or-later
"""A visit's length is its time in Sift: its pages' time in front and its views over a page, never
how long the window stayed open."""

from __future__ import annotations

from datetime import date, timedelta

from sift.slices.insights import metrics_sessions, metrics_use
from sift.slices.insights.capture import SESSION_GAP_MS
from sift.slices.insights.store import count_day
from sift.slices.insights.tests.conftest import DAY, World, at

_MIN = 60_000
PHONE = "device-phone"


async def _visit(
    world: World,
    began: int,
    ended: int,
    pages: list[tuple[int, int]],
    *,
    device: str = PHONE,
    kind: str = "phone",
) -> str:
    """A visit from `began` to `ended` (seconds), each page as `(opened, front_ms)`."""
    sitting = world._id("s")
    await world.run(
        "INSERT INTO app_sessions (id, user_id, device_id, client_kind, started_at_ms, last_at_ms)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (sitting, world.user, device, kind, began * 1000, ended * 1000),
    )
    for opened, front in pages:
        await world.run(
            "INSERT INTO page_visits (id, user_id, app_session_id, place, ref, hidden,"
            " opened_at_ms, last_at_ms, front_ms, device_id, client_kind)"
            " VALUES (?, ?, ?, 'wall', 'library', 0, ?, ?, ?, ?, ?)",
            (world._id("v"), world.user, sitting, opened * 1000, ended * 1000, front, device, kind),
        )
    return sitting


async def _view(
    world: World,
    started: int,
    watched_ms: int,
    *,
    screen: str = "panel",
    device: str | None = PHONE,
    length_ms: int = 600_000,
) -> str:
    film = await world.add_file(length_ms=length_ms)
    play = await world.sit(film, started, watched_ms, screen=screen)
    await world.run("UPDATE plays SET device_id = ? WHERE id = ?", (device, play))
    return play


async def _figures(world: World, day: date = DAY) -> dict[tuple[str, str], int]:
    return {
        (row.metric, row.key): row.whole
        for row in await count_day(
            world.db.fetch_all, world.user, day, ["session_ms:session", "session_ms:device"]
        )
    }


async def test_a_page_hidden_most_of_the_visit_counts_only_its_time_in_front(
    world: World,
) -> None:
    visit = await _visit(world, at(9), at(19), [(at(9), 20 * _MIN)])
    assert await _figures(world) == {
        ("session_ms:session", visit): 20 * _MIN,
        ("session_ms:device", "phone"): 20 * _MIN,
    }


async def test_a_film_over_the_page_counts_and_so_does_one_begun_within_the_gap(
    world: World,
) -> None:
    # The page stops reporting where the film covers it, at 9:05.
    visit = await _visit(world, at(9), at(9, 5), [(at(9), 5 * _MIN)])
    await _view(world, at(9, 5), 20 * _MIN, length_ms=20 * _MIN)
    await _view(world, at(9, 30), 10 * _MIN)
    await _view(world, at(9, 5) + SESSION_GAP_MS // 1000 + 60, 10 * _MIN)
    assert (await _figures(world))[("session_ms:session", visit)] == 35 * _MIN


async def test_a_view_in_the_corner_or_in_theater_is_in_the_pages_time_already(
    world: World,
) -> None:
    visit = await _visit(world, at(9), at(10), [(at(9), 60 * _MIN)])
    await _view(world, at(9, 10), 10 * _MIN, screen="corner")
    await _view(world, at(9, 30), 10 * _MIN, screen="theater")
    assert await _figures(world) == {
        ("session_ms:session", visit): 60 * _MIN,
        ("session_ms:device", "phone"): 60 * _MIN,
    }


async def test_a_view_on_another_device_by_another_user_or_on_no_device_is_not_counted(
    world: World,
) -> None:
    visit = await _visit(world, at(9), at(10), [(at(9), 30 * _MIN)])
    await _view(world, at(9, 10), 10 * _MIN, device="device-computer")
    await _view(world, at(9, 20), 10 * _MIN, device=None)
    other = await world.add_user("u-other")
    # Two Users signed in on one browser share its device: theirs is the visit begun last.
    await world.run(
        "INSERT INTO app_sessions (id, user_id, device_id, client_kind, started_at_ms, last_at_ms)"
        " VALUES ('s-other', ?, ?, 'phone', ?, ?)",
        (other, PHONE, at(9, 5) * 1000, at(10) * 1000),
    )
    await _view(world, at(9, 50), 5 * _MIN)
    film = await world.add_file()
    await world.run(
        "INSERT INTO plays (id, user_id, asset_id, started_at, duration_ms, made_at, kind,"
        " length_ms, screen, device_id)"
        " VALUES ('p-other', ?, ?, ?, 600000, ?, 'video', 600000, 'panel', ?)",
        (other, film, at(9, 30), at(9, 40), PHONE),
    )
    assert await _figures(world) == {
        ("session_ms:session", visit): 35 * _MIN,
        ("session_ms:device", "phone"): 35 * _MIN,
    }


async def test_a_visit_past_midnight_files_each_page_on_its_day_and_cuts_a_film_there(
    world: World,
) -> None:
    after = DAY + timedelta(days=1)
    visit = await _visit(
        world, at(23), at(1, 0, after), [(at(23), 30 * _MIN), (at(0, 30, after), 20 * _MIN)]
    )
    await _view(world, at(23, 40), 40 * _MIN, length_ms=40 * _MIN)
    assert (await _figures(world))[("session_ms:session", visit)] == 50 * _MIN
    assert (await _figures(world, after))[("session_ms:session", visit)] == 40 * _MIN


async def test_the_time_on_each_kind_of_device_is_the_sum_of_its_visits(world: World) -> None:
    # The view at 13:30 is within the gap of both: it is the one begun last's.
    early = await _visit(world, at(8), at(13), [(at(8), 10 * _MIN), (at(9), 5 * _MIN)])
    late = await _visit(world, at(13, 10), at(14), [(at(13, 10), 7 * _MIN)])
    await _view(world, at(13, 30), 10 * _MIN)
    await _visit(
        world, at(9), at(10), [(at(9), 4 * _MIN)], device="device-computer", kind="computer"
    )
    await _visit(world, at(15), at(16), [(at(15), 3 * _MIN)], device="d-x", kind="unknown")
    figures = await _figures(world)
    visits = sum(value for (metric, _), value in figures.items() if metric == "session_ms:session")
    devices = {
        key: value for (metric, key), value in figures.items() if metric != "session_ms:session"
    }
    assert devices == {"phone": 32 * _MIN, "computer": 4 * _MIN}
    assert (figures[("session_ms:session", early)], figures[("session_ms:session", late)]) == (
        15 * _MIN,
        17 * _MIN,
    )
    assert visits == sum(devices.values()) + 3 * _MIN


def test_the_gap_in_the_statements_is_the_capture_gap() -> None:
    for sql in (metrics_sessions.SESSION_MS_SESSION, metrics_use.DEVICE_MS):
        assert f"* 1000 - {SESSION_GAP_MS}\n" in sql
