# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from pathlib import Path

import pytest

from sift.kernel.settings_registry import Setting, get_registered
from sift.slices.player.router import LOOP_MODE_KEY
from sift.slices.player.router_sittings import MOST_THEATER_CELLS
from sift.slices.theater import END_BEHAVIOURS, LAYOUT_CELLS, LAYOUT_KEY
from sift.slices.theater.service import MOST_CELLS

pytestmark = [pytest.mark.gate, pytest.mark.unit]

_CLIENT = Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib"
_LAYOUTS = _CLIENT / "theater" / "layouts.ts"
_LOOP_MODES = _CLIENT / "player" / "loop-modes.ts"
_CELL = _CLIENT / "theater" / "cell.svelte.ts"

_CELL_FALLBACK = re.compile(
    r"isLoopMode\(saved\.end_behaviour\)\s*\?\s*saved\.end_behaviour\s*:\s*'([a-z_]+)'"
)

_ENTRY = re.compile(r"id:\s*'([a-z_]+)'")
_SLOT = re.compile(r"\bat\(")

_LABEL = re.compile(r"label:\s*'([^']+)'")

_MOST = re.compile(r"export const MOST_CELLS = (\d+);")

_LOOP_MODE_UNION = re.compile(r"export type LoopMode =([^;]+);")


def _drawn_layouts() -> dict[str, int]:
    whole = _LAYOUTS.read_text()

    opens = whole.index("export const LAYOUTS")
    source = whole[opens : whole.index("\n];", opens)]

    starts = [(match.group(1), match.start()) for match in _ENTRY.finditer(source)]
    assert starts, "no layouts were found in the client: this gate is reading the wrong shape"

    found: dict[str, int] = {}
    for at, (name, begins) in enumerate(starts):
        ends = starts[at + 1][1] if at + 1 < len(starts) else len(source)
        found[name] = len(_SLOT.findall(source[begins:ends]))

    assert all(found.values()), f"a preset was read as holding no cells at all: {found}"
    return found


_RETIRED = {"stacked_three", "one_above_two", "two_above_one"}


def test_every_preset_the_browser_offers_is_one_the_server_accepts() -> None:
    assert set(_drawn_layouts()) <= set(LAYOUT_CELLS)


def test_each_preset_holds_the_same_number_of_cells_on_both_sides() -> None:
    drawn = _drawn_layouts()
    assert drawn == {name: count for name, count in LAYOUT_CELLS.items() if name in drawn}


def test_the_server_still_takes_the_names_the_picker_stopped_offering() -> None:
    assert set(LAYOUT_CELLS) >= _RETIRED


def test_nothing_is_accepted_that_is_neither_offered_nor_retired() -> None:
    assert set(LAYOUT_CELLS) - _RETIRED == set(_drawn_layouts())


def test_the_default_layout_setting_offers_the_pickers_list_in_its_words() -> None:
    whole = _LAYOUTS.read_text()
    opens = whole.index("export const LAYOUTS")
    source = whole[opens : whole.index("\n];", opens)]
    setting = _setting(LAYOUT_KEY)
    assert setting.choices == tuple(_drawn_layouts())
    assert setting.choice_labels == tuple(_LABEL.findall(source))


def test_both_sides_stop_at_the_same_number_of_feeds() -> None:
    (drawn,) = _MOST.findall(_LAYOUTS.read_text())
    assert int(drawn) == MOST_CELLS


_CONNECTIONS = 6


def test_a_wall_holds_only_its_grid_and_streams_within_the_connections() -> None:
    drawn = _drawn_layouts()
    assert max(drawn.values()) == MOST_CELLS
    assert max(LAYOUT_CELLS.values()) == MOST_CELLS
    assert MOST_CELLS < _CONNECTIONS
    assert MOST_THEATER_CELLS == MOST_CELLS


def test_the_browser_knows_the_same_three_end_behaviours() -> None:
    (union,) = _LOOP_MODE_UNION.findall(_LOOP_MODES.read_text())
    drawn = set(re.findall(r"'([a-z_]+)'", union))
    assert drawn, "no end behaviours were found in the client"
    assert drawn == set(END_BEHAVIOURS)


def _setting(key: str) -> Setting:
    found = get_registered(key)
    assert found is not None, f"{key} is not registered"
    return found


def test_theater_and_the_player_offer_the_same_three() -> None:
    assert set(END_BEHAVIOURS) == set(_setting(LOOP_MODE_KEY).choices or ())


def test_both_start_on_carrying_on_to_the_next_file() -> None:
    found = _CELL_FALLBACK.findall(_CELL.read_text())
    assert found, "the cell's end-behaviour fallback was not found in the client"
    assert set(found) == {"loop_all"}
    assert _setting(LOOP_MODE_KEY).default == "loop_all"
