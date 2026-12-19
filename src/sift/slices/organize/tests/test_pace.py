# SPDX-License-Identifier: AGPL-3.0-or-later
"""How many small files a move sends at once, found from how fast they go: one at first, wider only
while clearly faster, narrower when the target gets slower, remembered per storage. The clock is
fake and the files are numbers, so every window is exact."""

from __future__ import annotations

from pathlib import Path

import pytest

from sift.kernel import lanes
from sift.kernel.content.mounts import Storage
from sift.slices.organize import flight
from sift.slices.organize.flight import Pace, pace_for


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _paced(cap: int = flight.MOST_AT_ONCE) -> tuple[Pace, _Clock]:
    clock = _Clock()
    pace = Pace(cap=cap, clock=clock)
    pace.restart()
    return pace, clock


def _window(
    pace: Pace, clock: _Clock, rate: float, *, files: int = 16, seconds: float = 2.0
) -> int:
    """Files landing evenly over `seconds` at `rate` bytes a second; the width after."""
    for _ in range(files):
        clock.now += seconds / files
        pace.landed(int(rate * seconds / files))
    return pace.width


def test_a_target_faster_at_each_wider_width_settles_at_four() -> None:
    pace, clock = _paced()

    assert [_window(pace, clock, rate) for rate in (100e3, 200e3, 400e3, 400e3)] == [2, 4, 4, 4]


def test_the_width_never_passes_four() -> None:
    pace, clock = _paced(cap=flight.MOST_AT_ONCE)

    widths = [_window(pace, clock, rate) for rate in (1e5, 2e5, 4e5, 8e5, 16e5)]

    assert max(widths) == 4 == flight.MOST_AT_ONCE


def test_a_wider_width_less_than_15_percent_faster_is_given_up() -> None:
    pace, clock = _paced()
    assert _window(pace, clock, 100e3) == 2

    assert _window(pace, clock, 114e3) == 1


def test_a_wider_width_15_percent_faster_is_kept() -> None:
    pace, clock = _paced()
    assert _window(pace, clock, 100e3) == 2

    assert _window(pace, clock, 116e3) == 4, "two kept, and four tried next"


def test_after_a_width_given_up_wider_is_not_tried_again_for_five_minutes() -> None:
    pace, clock = _paced()
    _window(pace, clock, 100e3)
    _window(pace, clock, 100e3)

    assert _window(pace, clock, 100e3) == 1
    clock.now += flight.PROBE_EVERY - 10
    assert _window(pace, clock, 100e3) == 1
    clock.now += 10
    assert _window(pace, clock, 100e3) == 2


def test_a_target_that_gets_slower_than_the_width_below_steps_down() -> None:
    pace, clock = _paced()
    assert [_window(pace, clock, rate) for rate in (100e3, 200e3, 400e3)] == [2, 4, 4]

    assert _window(pace, clock, 150e3) == 2, "slower at four than two was"
    assert _window(pace, clock, 90e3) == 1, "slower at two than one was"
    assert _window(pace, clock, 100e3) == 1, "and wider waits its five minutes"


def test_a_window_needs_sixteen_files_and_two_seconds() -> None:
    pace, clock = _paced()

    assert _window(pace, clock, 100e3, files=15, seconds=3.0) == 1
    pace.restart()
    assert _window(pace, clock, 100e3, files=40, seconds=1.0) == 1
    pace.restart()
    assert _window(pace, clock, 100e3, files=16, seconds=2.0) == 2


def test_a_cap_of_three_climbs_by_two_then_three() -> None:
    pace, clock = _paced(cap=3)

    assert [_window(pace, clock, rate) for rate in (1e5, 2e5, 3e5, 3e5)] == [2, 3, 3, 3]
    assert pace.step(-1) == 2


@pytest.fixture
def storages(monkeypatch: pytest.MonkeyPatch) -> dict[str, int | None]:
    """Two storages by the first folder of a path, and what a person set for shares."""
    set_for: dict[str, int | None] = {"nas": None}
    monkeypatch.setattr(flight, "_SETTLED", {})
    monkeypatch.setattr(lanes, "storage_for", lambda path: Storage(key=path.parts[0], remote=True))
    monkeypatch.setattr(lanes, "set_for_share", lambda path: set_for.get(path.parts[0]))
    return set_for


def test_each_storage_keeps_the_width_its_moves_found(storages: dict[str, int | None]) -> None:
    nas = pace_for(Path("nas/x"))
    nas.width = 4

    assert pace_for(Path("nas/y")) is nas and nas.width == 4
    assert pace_for(Path("disk/x")).width == 1


def test_a_width_still_being_tried_when_a_move_ended_is_taken_back(
    storages: dict[str, int | None],
) -> None:
    nas = pace_for(Path("nas/x"))
    nas.width, nas.probing = 4, True

    assert pace_for(Path("nas/x")).width == 2 and not nas.probing


def test_a_number_set_for_shares_is_the_most_a_move_there_sends(
    storages: dict[str, int | None],
) -> None:
    nas = pace_for(Path("nas/x"))
    nas.width = 4
    storages["nas"] = 2

    assert pace_for(Path("nas/x")).width == 2
    clock = _Clock()
    nas.clock, nas.probe_after = clock, 0.0
    nas.restart()
    assert [_window(nas, clock, rate) for rate in (1e5, 2e5, 4e5)] == [2, 2, 2]
