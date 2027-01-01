# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.settings_registry import register_setting
from sift.kernel.use_history import RECORD_KEY
from sift.slices.insights import (
    capture,  # noqa: F401
    capture_router,
    keep_router,
    path,
    path_router,
    recaps,
    recaps_router,
    router,
    schema,  # noqa: F401
    session_router,
    store,
    video_router,
)
from sift.slices.insights.metrics import ADMIN_ONLY, METRICS
from sift.slices.insights.rollup import keep_the_days_added_up
from sift.slices.insights.store import DayRow, Figures, RecapRow

register_setting(
    key=RECORD_KEY,
    scope="user",
    default=True,
    section="Privacy and Security",
    label="Keep your history",
    help=("Record what you watch, open and search for, so Insights can show how you use Sift."),
    disclosure=(
        "Only you can see your history, and it never leaves the computer running Sift."
        " Turning this off doesn't delete the history you already have."
    ),
)

_RECAP_HELP = {
    recaps.PeriodKind.DAY: "Create a recap the next morning for each day with ten or more views.",
    recaps.PeriodKind.WEEK: "Create a recap every Monday for each week with ten or more views.",
    recaps.PeriodKind.MONTH: (
        "Create a recap on the first of the month for each month with ten or more views."
    ),
    recaps.PeriodKind.YEAR: "Create a recap after each year with ten or more views.",
}
for _kind in recaps.PeriodKind:
    register_setting(
        key=recaps.SETTING_KEYS[_kind],
        scope="user",
        default=True,
        section="Insights",
        label=f"Create a recap of each {_kind.value}",
        help=_RECAP_HELP[_kind],
        disclosure="Turning one off doesn't delete the recaps you already have.",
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
