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
        help="Show an eye with how many times you've opened the file.",
    ),
    TileMark(
        key=O_COUNT_KEY,
        default=ON_HOVER,
        label="O counter",
        help="Show a drop with the file's O count.",
    ),
    TileMark(
        key=PINNED_KEY,
        default=ON_HOVER,
        label="Pinned",
        help="Show a pin on files you've pinned to the top.",
    ),
    TileMark(
        key=SHARING_KEY,
        default=ON_HOVER,
        label="Shared or private",
        help="Show a badge on files you've shared with a guest or kept private from one.",
        disclosure="The badge never shows which guest.",
    ),
    TileMark(
        key=HIDDEN_KEY,
        default=ON_HOVER,
        label="Hidden",
        help="Show a crossed-out eye on files you've hidden.",
    ),
    TileMark(
        key=FAVORITE_KEY,
        default=ON_HOVER,
        label="Heart",
        help="Show a heart you can press to favorite a file.",
        disclosure="Without the heart, you can still favorite a file from its page or its menu.",
    ),
    TileMark(
        key=RATING_KEY,
        default=ON_HOVER,
        label="Rating",
        help="Show your rating beside the heart.",
        disclosure="Open a file to rate it.",
    ),
    TileMark(
        key=GIF_KEY,
        default=ALWAYS,
        label="The word GIF",
        help=(
            "Show the word GIF in the corner of a looping picture, where a video shows its length."
        ),
    ),
    TileMark(
        key=DURATION_KEY,
        default=ALWAYS,
        label="Duration",
        help="Show how long a video runs in its bottom corner.",
    ),
)

TILE_MARK_KEYS: frozenset[str] = frozenset(mark.key for mark in TILE_MARKS)

#: The sharing badge's former key, named so the migration and its test agree.
RETIRED_SHARING_MARKS_KEY = "appearance.show_sharing_marks"
