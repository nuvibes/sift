# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.jobs.quiet_hours import DEFAULT_FROM, DEFAULT_UNTIL, time_of_day
from sift.kernel.jobs.schedules import SECTION
from sift.kernel.settings_registry import SettingError, register_setting, remove_setting

FROM_KEY = "tasks.quiet_from"
UNTIL_KEY = "tasks.quiet_until"
KEEP_AWAKE_KEY = "tasks.keep_awake"

_RETIRED_FROM = "faces.nightly_from"
_RETIRED_UNTIL = "faces.nightly_until"


def _clock_time(value: object) -> str:
    try:
        return time_of_day(value)
    except ValueError as exc:
        raise SettingError(str(exc)) from exc


def register() -> None:
    register_setting(
        key=FROM_KEY,
        scope="app",
        default=DEFAULT_FROM,
        section=SECTION,
        label="Quiet hours start",
        validator=_clock_time,
        help="Choose when quiet hours start.",
    )
    register_setting(
        key=UNTIL_KEY,
        scope="app",
        default=DEFAULT_UNTIL,
        section=SECTION,
        label="Quiet hours end",
        validator=_clock_time,
        help="Choose when quiet hours end.",
        disclosure=(
            "If the end is earlier than the start, quiet hours continue past midnight. They"
            " use the time zone of the computer running Sift."
        ),
    )
    register_setting(
        key=KEEP_AWAKE_KEY,
        scope="app",
        default=True,
        section=SECTION,
        label="Keep the computer running Sift awake",
        disclosure=(
            "This only applies while a task is running or waiting during quiet hours. The"
            " screen can still turn off, and the computer still sleeps if you close its lid"
            " or choose Sleep."
        ),
        help=(
            "Stop the computer running Sift from going to sleep while tasks run during quiet hours."
        ),
    )
    for old, label in ((_RETIRED_FROM, "Start at"), (_RETIRED_UNTIL, "Stop at")):
        remove_setting(
            old,
            label=label,
            why="facial recognition's two hours are the install's quiet hours now",
        )
