# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.slices.tasks import settings
from sift.slices.tasks.jobs import TASK_DRY_RUN, register_handlers
from sift.slices.tasks.parts import (
    EVERYTHING,
    NotAPart,
    Plan,
    PlanLine,
    Planner,
    Selection,
    TaskPart,
    TaskParts,
)
from sift.slices.tasks.power import KeepAwake
from sift.slices.tasks.router import router
from sift.slices.tasks.service import (
    SERVICE,
    LastRun,
    QuietHours,
    Starter,
    TaskRefused,
    TasksService,
    TaskState,
    UnknownTask,
)
from sift.slices.tasks.settings import FROM_KEY, KEEP_AWAKE_KEY, UNTIL_KEY

settings.register()

__all__ = [
    "EVERYTHING",
    "FROM_KEY",
    "KEEP_AWAKE_KEY",
    "SERVICE",
    "TASK_DRY_RUN",
    "UNTIL_KEY",
    "KeepAwake",
    "LastRun",
    "NotAPart",
    "Plan",
    "PlanLine",
    "Planner",
    "QuietHours",
    "Selection",
    "Starter",
    "TaskPart",
    "TaskParts",
    "TaskRefused",
    "TaskState",
    "TasksService",
    "UnknownTask",
    "register_handlers",
    "router",
    "settings",
]
