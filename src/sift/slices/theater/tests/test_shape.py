# SPDX-License-Identifier: AGPL-3.0-or-later
"""A wall's shape: what is refused, and what a row that will not parse falls back to.

Both halves are here because they fail in opposite directions. A shape that is REFUSED never
reaches the database, so the wall that would have drawn wrong is never stored. A shape that will not
READ has already been stored: the row exists, somebody saved it, and the only useful answer is the
preset it was filed under, because a wall that refuses to open is worse than one that opens in the
shape it started as.
"""

from __future__ import annotations

import pytest

from sift.slices.theater.service import (
    CUSTOM,
    LAYOUT_CELLS,
    MOST_CELLS,
    Cell,
    Shape,
    Slot,
    Unusable,
    _checked,
    _read_shape,
    _write_shape,
)


def _cell() -> Cell:
    return Cell(
        source="",
        media_kind="video_gif",
        ordering="shuffle",
        end_behaviour="once",
        timer_seconds=None,
        volume=100,
    )


def _row(*widths: int) -> Shape:
    slots: list[Slot] = []
    col = 0
    for width in widths:
        slots.append(Slot(row=0, col=col, row_span=1, col_span=width))
        col += width
    return Shape(rows=1, cols=col, slots=tuple(slots))


class TestReadingOne:
    """What comes back out of the column, including everything that could be in it and should not."""

    def test_a_shape_survives_the_round_trip(self) -> None:
        shape = _row(2, 1)
        assert _read_shape(_write_shape(shape)) == shape

    def test_nothing_stored_is_no_shape(self) -> None:
        """Every wall saved before this column existed. They are drawn from their preset name."""
        assert _read_shape(None) is None
        assert _read_shape("") is None

    def test_text_that_is_not_json_is_no_shape(self) -> None:
        assert _read_shape("{not json") is None

    def test_json_that_is_not_an_object_is_no_shape(self) -> None:
        assert _read_shape("[1, 2, 3]") is None

    def test_an_object_missing_a_part_is_no_shape(self) -> None:
        assert _read_shape('{"rows": 1, "cols": 1}') is None
        assert _read_shape('{"rows": 1, "cols": 1, "slots": [{"row": 0}]}') is None

    def test_a_part_that_is_not_a_number_is_no_shape(self) -> None:
        held = '{"rows": 1, "cols": 1, "slots": [{"row": "x", "col": 0, "row_span": 1, "col_span": 1}]}'
        assert _read_shape(held) is None

    def test_slots_that_are_not_a_list_is_no_shape(self) -> None:
        assert _read_shape('{"rows": 1, "cols": 1, "slots": 7}') is None

    def test_nothing_is_written_for_no_shape(self) -> None:
        assert _write_shape(None) is None


class TestRefusingOne:
    """A wall that cannot be drawn, refused before it is stored rather than after it is loaded."""

    def test_a_grid_of_nothing(self) -> None:
        with pytest.raises(Unusable, match="at least one row"):
            _checked(CUSTOM, Shape(rows=0, cols=1, slots=()), ())

    def test_more_places_than_cells(self) -> None:
        with pytest.raises(Unusable, match="2 places"):
            _checked(CUSTOM, _row(1, 1), (_cell(),))

    def test_more_cells_than_a_wall_holds(self) -> None:
        wide = _row(*([1] * (MOST_CELLS + 1)))
        with pytest.raises(Unusable, match=f"1 to {MOST_CELLS}"):
            _checked(CUSTOM, wide, tuple(_cell() for _ in range(MOST_CELLS + 1)))

    def test_a_cell_covering_no_squares(self) -> None:
        shape = Shape(rows=1, cols=1, slots=(Slot(row=0, col=0, row_span=0, col_span=1),))
        with pytest.raises(Unusable, match="covers no squares"):
            _checked(CUSTOM, shape, (_cell(),))

    def test_a_cell_outside_the_wall(self) -> None:
        shape = Shape(rows=1, cols=1, slots=(Slot(row=-1, col=0, row_span=1, col_span=1),))
        with pytest.raises(Unusable, match="sits outside"):
            _checked(CUSTOM, shape, (_cell(),))

    def test_a_cell_past_the_edge(self) -> None:
        shape = Shape(rows=1, cols=1, slots=(Slot(row=0, col=0, row_span=1, col_span=2),))
        with pytest.raises(Unusable, match="past the edge"):
            _checked(CUSTOM, shape, (_cell(),))

    def test_two_cells_over_one_square(self) -> None:
        shape = Shape(
            rows=1,
            cols=2,
            slots=(
                Slot(row=0, col=0, row_span=1, col_span=2),
                Slot(row=0, col=1, row_span=1, col_span=1),
            ),
        )
        with pytest.raises(Unusable, match="share the square"):
            _checked(CUSTOM, shape, (_cell(), _cell()))

    def test_a_shaped_wall_filed_under_a_name_nothing_knows(self) -> None:
        """The shape draws, and the name it is filed under still has to mean something. Otherwise
        a wall stored under a typo would read back as a preset that does not exist."""
        with pytest.raises(Unusable, match="unknown layout"):
            _checked("sideways", _row(1), (_cell(),))

    def test_a_shaped_wall_may_be_filed_under_a_preset_it_matches(self) -> None:
        layout, shape, cells = _checked("side_by_side", _row(1, 1), (_cell(), _cell()))
        assert layout == "side_by_side"
        assert shape == _row(1, 1)
        assert len(cells) == 2

    def test_more_cells_than_places(self) -> None:
        """A cell for each place and no more: a cell nothing draws would still stream."""
        with pytest.raises(Unusable, match="1 places and there are 6 cells"):
            _checked(CUSTOM, _row(1), tuple(_cell() for _ in range(6)))

    def test_no_layout_holds_more_cells_than_a_wall_may(self) -> None:
        """Every name a wall may be filed under holds at most the cells a wall streams."""
        assert max(LAYOUT_CELLS.values()) == MOST_CELLS

    def test_a_PRESET_wall_with_more_cells_than_its_layout_is_refused(self) -> None:
        """A wall with no shape of its own is judged by its NAME: how many cells that layout holds."""
        with pytest.raises(Unusable, match="single holds 1 cells, not 6"):
            _checked("single", None, tuple(_cell() for _ in range(6)))

    def test_a_name_that_drew_more_than_its_grid_is_unknown(self) -> None:
        with pytest.raises(Unusable, match="unknown layout"):
            _checked("center_stage", None, tuple(_cell() for _ in range(6)))

    def test_and_a_preset_wall_of_its_own_count_is_taken(self) -> None:
        """The positive control. Without it a refusal that fired for every preset would pass."""
        layout, shape, cells = _checked("grid", None, tuple(_cell() for _ in range(4)))

        assert layout == "grid"
        assert shape is None, "a preset wall carries no shape of its own"
        assert len(cells) == 4
