# SPDX-License-Identifier: AGPL-3.0-or-later
"""What may be drawn in the corner of a tile, and when; seven marks, three answers each."""

from __future__ import annotations

from dataclasses import dataclass

ALWAYS = "always"
ON_HOVER = "hover"
NEVER = "never"

ANSWERS: tuple[str, ...] = (ALWAYS, ON_HOVER, NEVER)

#: About the tile, not the mouse: the middle answer is true of keyboard focus too.
ANSWER_LABELS: tuple[str, ...] = ("Always", "Only when you point at the tile", "Never")


VIEWS_KEY = "appearance.tile.views"
O_COUNT_KEY = "appearance.tile.o_count"
PINNED_KEY = "appearance.tile.pinned"
SHARING_KEY = "appearance.tile.sharing"
HIDDEN_KEY = "appearance.tile.hidden"
FAVORITE_KEY = "appearance.tile.favorite"
RATING_KEY = "appearance.tile.rating"
GIF_KEY = "appearance.tile.gif"
DURATION_KEY = "appearance.tile.duration"

#: Whether a file still being imported is drawn as a shimmering tile; no mark, a whole tile's look.
IMPORTING_TILES_KEY = "appearance.importing_tiles"


@dataclass(frozen=True, slots=True)
class TileMark:
    """One mark, and what a person is choosing when they change it."""

    key: str
    default: str
    label: str
    help: str
    disclosure: str | None = None


#: Every mark a tile can carry, in order; quiet by default except GIF and the running time.
TILE_MARKS: tuple[TileMark, ...] = (
    TileMark(
        key=VIEWS_KEY,
        default=ON_HOVER,
        label="Times viewed",
        help="Show an eye icon with the number of times you've viewed the file.",
    ),
    TileMark(
        key=O_COUNT_KEY,
        default=ON_HOVER,
        label="O counter",
        help="Show a drop icon with the file's O count.",
    ),
    TileMark(
        key=PINNED_KEY,
        default=ON_HOVER,
        label="Pinned",
        help="Show a pin icon on files you pinned to the top.",
    ),
    TileMark(
        key=SHARING_KEY,
        default=ON_HOVER,
        label="Shared or private",
        help="Show an icon on files you shared with guests or restricted.",
        disclosure="The icon doesn't show which guest.",
    ),
    TileMark(
        key=HIDDEN_KEY,
        default=ON_HOVER,
        label="Hidden",
        help="Show a crossed-out eye icon on files you've hidden.",
    ),
    TileMark(
        key=FAVORITE_KEY,
        default=ON_HOVER,
        label="Heart",
        help="Show a heart you can click to add a file to your Favorites.",
        disclosure=(
            "If you turn this off, you can still add a file to your Favorites from its page"
            " or menu."
        ),
    ),
    TileMark(
        key=RATING_KEY,
        default=ON_HOVER,
        label="Rating",
        help="Show your rating beside the heart.",
        disclosure="To rate a file, open it.",
    ),
    TileMark(
        key=GIF_KEY,
        default=ALWAYS,
        label="The word GIF",
        help=("Show GIF in the corner of GIFs. Videos show their length there instead."),
    ),
    TileMark(
        key=DURATION_KEY,
        default=ALWAYS,
        label="Duration",
        help="Show a video's length in the bottom corner.",
    ),
)

TILE_MARK_KEYS: frozenset[str] = frozenset(mark.key for mark in TILE_MARKS)

#: The sharing badge's former key, named so the migration and its test agree.
RETIRED_SHARING_MARKS_KEY = "appearance.show_sharing_marks"
