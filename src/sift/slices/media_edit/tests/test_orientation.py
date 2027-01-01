# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import Any

import pytest

from sift.kernel.config import Settings
from sift.slices.media_edit import orientation
from sift.slices.media_edit.orientation import UPRIGHT, Orientation, understand


def _probe_said(**frame: Any) -> dict[str, Any]:
    return {"frames": [frame]}


def test_a_picture_with_no_note_is_upright() -> None:
    assert understand(_probe_said(width=100, height=50)) == UPRIGHT


def test_nothing_at_all_is_upright() -> None:
    assert understand({}) == UPRIGHT
    assert understand({"frames": []}) == UPRIGHT
    assert understand({"frames": ["not a frame"]}) == UPRIGHT


@pytest.mark.parametrize(
    ("tag", "expected"),
    [
        (1, UPRIGHT),
        (2, Orientation(mirrored=True)),
        (3, Orientation(quarter_turns=2)),
        (4, Orientation(quarter_turns=2, mirrored=True)),
        (5, Orientation(quarter_turns=1, mirrored=True)),
        (6, Orientation(quarter_turns=1)),
        (7, Orientation(quarter_turns=3, mirrored=True)),
        (8, Orientation(quarter_turns=3)),
    ],
)
def test_every_value_the_note_can_take_is_understood(tag: int, expected: Orientation) -> None:
    assert understand(_probe_said(tags={"Orientation": f"    {tag}"})) == expected


def test_a_note_outside_the_eight_values_is_upright() -> None:
    assert understand(_probe_said(tags={"Orientation": "    9"})) == UPRIGHT
    assert understand(_probe_said(tags={"Orientation": ""})) == UPRIGHT
    assert understand(_probe_said(tags={"Orientation": None})) == UPRIGHT


def test_an_angle_is_read_when_there_is_no_tag() -> None:
    said = _probe_said(side_data_list=[{"side_data_type": "3x3 displaymatrix", "rotation": -90}])
    assert understand(said) == Orientation(quarter_turns=1)


def test_the_tag_wins_over_the_angle() -> None:
    said = _probe_said(
        tags={"Orientation": "    7"},
        side_data_list=[{"rotation": 90}],
    )
    assert understand(said) == Orientation(quarter_turns=3, mirrored=True)


def test_side_data_that_says_nothing_about_a_turn_is_upright() -> None:
    assert understand(_probe_said(side_data_list=[{"side_data_type": "something else"}])) == UPRIGHT
    assert understand(_probe_said(side_data_list=["not a description"])) == UPRIGHT


@pytest.mark.parametrize(
    ("turned", "chain"),
    [
        (UPRIGHT, ()),
        (Orientation(quarter_turns=1), ("transpose=1",)),
        (Orientation(quarter_turns=2), ("transpose=2,transpose=2",)),
        (Orientation(quarter_turns=3), ("transpose=2",)),
        (Orientation(mirrored=True), ("hflip",)),
        (Orientation(quarter_turns=1, mirrored=True), ("hflip", "transpose=1")),
    ],
)
def test_the_filters_put_the_picture_the_way_it_is_seen(
    turned: Orientation, chain: tuple[str, ...]
) -> None:
    assert turned.filters() == chain


def test_the_question_is_asked_of_one_frame_and_nothing_more(
    settings: Settings, tmp_path: Any
) -> None:
    argv = orientation.orientation_args(tmp_path / "photo.jpg", settings=settings)
    assert argv[argv.index("-read_intervals") + 1] == "%+#1"
    assert "-show_frames" in argv
    assert argv[argv.index("-select_streams") + 1] == "v:0"


@pytest.mark.anyio
async def test_a_file_the_tool_cannot_read_is_treated_as_upright(
    settings: Settings, tmp_path: Any
) -> None:
    junk = tmp_path / "not-a-picture.jpg"
    junk.write_bytes(b"this is not a picture at all")

    assert await orientation.read_orientation(junk, settings=settings) == UPRIGHT
    assert await orientation.read_orientation(tmp_path / "gone.jpg", settings=settings) == UPRIGHT
