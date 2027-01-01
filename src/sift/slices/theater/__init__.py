# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.settings_registry import ReadBy, register_setting, remove_setting
from sift.slices.theater import schema  # noqa: F401
from sift.slices.theater.router import router
from sift.slices.theater.service import (
    END_BEHAVIOURS,
    LAYOUT_CELLS,
    MAX_TIMER_SECONDS,
    MEDIA_KINDS,
    ORDERINGS,
    SERVICE,
    Arrangement,
    Cell,
    NameTaken,
    TheaterService,
    Unusable,
)

LAYOUT_KEY = "theater.layout"
AUTOPLAY_KEY = "theater.autoplay"
TIMER_KEY = "theater.timer_seconds"
RESUME_KEY = "theater.resume"

PREVIEWS_REMOVED_KEY = "theater.center_stage"

_OFFERED: tuple[str, ...] = (
    "single",
    "side_by_side",
    "side_by_side_by_side",
    "stacked",
    "grid",
)

_LAYOUT_LABELS: tuple[str, ...] = (
    "Grid 1x1",
    "Grid 1x2 (P)",
    "Grid 1x3",
    "Grid 1x2 (L)",
    "Grid 2x2",
)

register_setting(
    key=LAYOUT_KEY,
    read_by=ReadBy.CLIENT,
    scope="user",
    default="side_by_side_by_side",
    section="Theater",
    label="Default layout when Theater opens",
    help="Choose the default layout for Theater.",
    disclosure="You can change the layout at any time in Theater.",
    choices=_OFFERED,
    choice_labels=_LAYOUT_LABELS,
)

remove_setting(
    PREVIEWS_REMOVED_KEY,
    label="When a preview comes up",
    why="A wall holds only the cells of its grid, so there are no previews to bring up.",
)

register_setting(
    key=AUTOPLAY_KEY,
    read_by=ReadBy.CLIENT,
    scope="user",
    default=False,
    section="Theater",
    label="Start playing when Theater opens",
    help="Automatically start playing every cell as soon as you open Theater.",
)

register_setting(
    key=TIMER_KEY,
    read_by=ReadBy.CLIENT,
    scope="user",
    default=0,
    section="Theater",
    label="Play the next file after",
    automatic_label="No timer",
    disclosure="Leave this empty to play each file to the end.",
    help=(
        "Choose how long a cell shows a file before it moves on to the next, regardless"
        " of whether it finished."
    ),
    minimum=0,
    maximum=MAX_TIMER_SECONDS,
    unit="sec",
)

register_setting(
    key=RESUME_KEY,
    read_by=ReadBy.CLIENT,
    scope="user",
    default=False,
    section="Theater",
    label="Pick up where you left off",
    help=(
        "Restore your layout and what each cell was playing when you go back to Theater"
        " or reload the page."
    ),
    disclosure="Closing the window clears it.",
)

__all__ = [
    "AUTOPLAY_KEY",
    "END_BEHAVIOURS",
    "LAYOUT_CELLS",
    "LAYOUT_KEY",
    "MAX_TIMER_SECONDS",
    "MEDIA_KINDS",
    "ORDERINGS",
    "PREVIEWS_REMOVED_KEY",
    "RESUME_KEY",
    "SERVICE",
    "TIMER_KEY",
    "Arrangement",
    "Cell",
    "NameTaken",
    "TheaterService",
    "Unusable",
    "router",
]
