# SPDX-License-Identifier: AGPL-3.0-or-later
"""Insights: a User's library, viewing and organizing, in numbers, kept on this device.

The engine is three pieces. `schema` holds the rows: each finished day of each User added up once,
as a figure per metric and key, with the part of it that came from hidden things beside it.
`metrics` is the closed list of what is counted and the one statement that counts each. `rollup`
is the quiet adder-up (a loop of the process, not a task) that adds up the next finished day
for one User at a time, in pieces small enough that nothing a person is waiting for waits on it.
`store` is how everything else reads them, today counted live by the same statements.
"""

from __future__ import annotations

# The four route modules (the page's answer, the recaps, the learning paths of Get to know Sift,
# and the pages a client reports it showed) as MODULES: the composition root mounts each one's `router`, and their tests reach into
# them by module name.
from sift.kernel.settings_registry import register_setting
from sift.kernel.use_history import RECORD_KEY
from sift.slices.insights import (
    capture,  # noqa: F401 (imported so its part of clearing a history registers itself)
    capture_router,
    keep_router,
    path,
    path_router,
    recaps,
    recaps_router,
    router,
    schema,  # noqa: F401 (imported so the tables register themselves)
    session_router,
    store,
    video_router,
)
from sift.slices.insights.metrics import ADMIN_ONLY, METRICS
from sift.slices.insights.rollup import keep_the_days_added_up
from sift.slices.insights.store import DayRow, Figures, RecapRow

# Whether Sift keeps this person's history of use: what they watch, the pages they open, what they
# search for. Theirs to pause, on their own Privacy pane, and read by every feature that writes a
# part of it (`kernel/use_history.py`). Registered here because Insights is what it is kept for.
register_setting(
    key=RECORD_KEY,
    scope="user",
    default=True,
    section="Privacy and Security",
    label="Keep your history",
    help=(
        "Record what you watch, open and search for, so Insights can show how you use your library."
    ),
    disclosure=(
        "Your history stays on the computer running Sift, and only you can see it. Turn off Keep "
        "your history to pause it. Nothing new is recorded until you turn Keep your history on "
        "again."
    ),
)

# Whether Sift creates a recap of each closed day, week, month and year. Read by the quiet helper
# (`recaps.kinds_on`) before it creates one; turning one off keeps the recaps already created.
_RECAP_HELP = {
    recaps.PeriodKind.DAY: "Get a recap of each day with ten or more views, the next morning.",
    recaps.PeriodKind.WEEK: "Get a recap of each week with ten or more views, on the Monday after.",
    recaps.PeriodKind.MONTH: "Get a recap of each month with ten or more views, on the first day of the next month.",
    recaps.PeriodKind.YEAR: "Get a recap of each year with ten or more views, on the first day of the next year.",
}
for _kind in recaps.PeriodKind:
    register_setting(
        key=recaps.SETTING_KEYS[_kind],
        scope="user",
        default=True,
        section="Insights",
        label=f"Create a recap of each {_kind.value}",
        help=_RECAP_HELP[_kind],
        disclosure="Recaps already created stay until you clear your history.",
    )

__all__ = [
    "ADMIN_ONLY",
    "METRICS",
    "DayRow",
    "Figures",
    "RecapRow",
    "capture_router",
    "keep_router",
    "keep_the_days_added_up",
    "path",
    "path_router",
    "recaps",
    "recaps_router",
    "router",
    "session_router",
    "store",
    "video_router",
]
