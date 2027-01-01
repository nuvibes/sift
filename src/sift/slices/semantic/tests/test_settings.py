# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.jobs.quiet_hours import WHEN_PRESS, WHEN_WORK
from sift.kernel.jobs.schedules import registered_schedules, when_key
from sift.kernel.settings_registry import get_registered, get_retired
from sift.slices.semantic.settings import ENABLED_KEY


def test_describing_runs_as_files_arrive_once_somebody_turns_it_on() -> None:
    task = registered_schedules()["smart-search"]
    declared = get_registered(ENABLED_KEY)

    assert task.when({}) == WHEN_WORK
    assert task.when({when_key("smart-search"): WHEN_PRESS}) == WHEN_PRESS
    assert get_retired(ENABLED_KEY) is None
    assert declared is not None and declared.default is False


def test_the_tasks_row_says_where_describing_with_new_models_is_stopped() -> None:
    task = registered_schedules()["smart-search"]
    declared = get_registered(when_key("smart-search"))

    assert "use Stop and delete in Settings > Smart Search." in task.explain
    assert declared is not None and "Stop and delete" not in declared.help
