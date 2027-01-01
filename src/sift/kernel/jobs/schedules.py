# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from sift.kernel.jobs.quiet_hours import (
    ON_A_SCHEDULE,
    WHEN_LABELS,
    WHEN_PRESS,
    WHEN_QUIET,
    WHEN_WORK,
    WHENS,
)
from sift.kernel.settings_registry import (
    SettingError,
    get_registered,
    get_retired,
    register_setting,
    retire_setting,
)


class LaterFor(StrEnum):
    """Why a waiting row starts at a moment of its own: its schedule's, when quiet hours begin, once
    the changes that asked for it have stopped (`enqueue_when_settled`), or put off with words of its
    own."""

    SCHEDULE = "schedule"
    QUIET_HOURS = "quiet_hours"
    SETTLING = "settling"
    PUT_OFF = "put_off"


class ScheduleError(ValueError):
    pass


Values = Mapping[str, Any]

SECTION = "Scheduled tasks"

RUN_NOW = "Run now"

WHEN_MIXED = "mixed"


def when_key(task_id: str) -> str:
    return f"tasks.{task_id}.when"


PER_FILE = ("file", "files")


@dataclass(frozen=True, slots=True)
class ScheduledTask:
    id: str
    title: str
    explain: str
    pressed_title: str | None = None
    job_type: str | None = None
    payload: Mapping[str, Any] = field(default_factory=dict)
    needs_starter: bool = False
    when_default: str = WHEN_WORK
    whens: tuple[str, ...] = WHENS
    every: Callable[[Values], int | None] | None = None
    at: Callable[[Values], str | None] | None = None
    setting_keys: tuple[str, ...] = ()
    also_reads: tuple[str, ...] = ()
    drawn_under: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    set_in: str = ""
    records_runs: bool = False
    records_only_what_it_did: bool = False
    press: str = RUN_NOW
    shown: bool = True
    reads: tuple[str, ...] = ()
    switch: str = ""
    unit: tuple[str, str] = ("run", "runs")
    when_label: str = ""
    when_help: str = ""

    @property
    def when_key(self) -> str:
        return when_key(self.id)

    def when(self, values: Values) -> str:
        chosen = str(values.get(self.when_key, self.when_default))
        if self.reads and chosen == WHEN_MIXED:
            return WHEN_MIXED
        return chosen if chosen in self.whens else self.when_default

    def switched_off(self, values: Values) -> bool:
        return bool(self.switch) and not bool(values.get(self.switch))

    def interval(self, values: Values) -> int | None:
        if self.every is None:
            return None
        seconds = self.every(values)
        return seconds if seconds is not None and seconds > 0 else None

    def time_of_day(self, values: Values) -> str | None:
        if self.at is None or self.when(values) != WHEN_WORK:
            return None
        return self.at(values)

    def drawn_keys(self, values: Values) -> tuple[str, ...]:
        when = self.when(values)
        return tuple(
            key
            for key in self.setting_keys
            if key not in self.drawn_under or when in self.drawn_under[key]
        )

    def is_on(self, values: Values) -> bool:
        if self.when(values) == WHEN_PRESS:
            return False
        return self.every is None or self.interval(values) is not None

    def when_labels(self, values: Values | None = None) -> dict[str, str]:
        _ = values
        labels = dict(zip(WHENS, WHEN_LABELS, strict=True))
        if self.every is not None:
            labels[WHEN_WORK] = ON_A_SCHEDULE
        return {one: labels[one] for one in self.whens}

    def cadence(self, values: Values) -> str:
        when = self.when(values)
        if when == WHEN_MIXED:
            return "Mixed"
        if when == WHEN_PRESS:
            return "Only when you click Run now"
        if self.every is None:
            return WHEN_LABELS[1] if when == WHEN_QUIET else WHEN_LABELS[0]
        seconds = self.interval(values)
        if seconds is None:
            return "Off"
        words = _every(seconds)
        return f"{words}, during quiet hours" if when == WHEN_QUIET else words

    def keys_read(self) -> tuple[str, ...]:
        switch = (self.switch,) if self.switch else ()
        return tuple(dict.fromkeys((*self.setting_keys, *self.also_reads, *switch, self.when_key)))


def _every(seconds: int) -> str:
    day = 24 * 3600
    if seconds % (7 * day) == 0:
        weeks = seconds // (7 * day)
        return "Every week" if weeks == 1 else f"Every {weeks} weeks"
    if seconds % day == 0:
        days = seconds // day
        return "Every day" if days == 1 else f"Every {days} days"
    hours = max(1, seconds // 3600)
    return "Every hour" if hours == 1 else f"Every {hours} hours"


def _still_starts(values: tuple[Any, ...]) -> bool:
    return any(str(value) != WHEN_PRESS for value in values)


def _shared_when(values: tuple[Any, ...]) -> str:
    answers = {str(one) for one in values}
    return answers.pop() if len(answers) == 1 else WHEN_MIXED


def _written_as_when(value: Any, current: tuple[Any, ...]) -> tuple[Any, ...]:
    if isinstance(value, str):
        if value not in WHENS:
            raise SettingError(f"{value!r} isn't a When. Choose one of {', '.join(WHENS)}.")
        return tuple(value for _ in current)
    if not bool(value):
        return tuple(WHEN_PRESS for _ in current)
    return tuple(WHEN_WORK if str(one) == WHEN_PRESS else one for one in current)


_REGISTRY: dict[str, ScheduledTask] = {}


def register_schedule(task: ScheduledTask) -> None:
    _refuse_declaration(task)
    _refuse_wiring(task)
    if task.reads:
        retire_setting(
            when_key(task.id),
            into=tuple(when_key(one) for one in task.reads),
            read=_shared_when,
            write=_written_as_when,
            why=f"{task.title} is when {', '.join(task.reads)} run, read as one",
        )
        _REGISTRY[task.id] = task
        return
    labels = task.when_labels()
    register_setting(
        key=when_key(task.id),
        scope="app",
        default=task.when_default,
        section=SECTION,
        label=task.when_label or task.title,
        help=task.when_help or task.explain,
        choices=task.whens,
        choice_labels=tuple(labels[one] for one in task.whens),
    )
    _REGISTRY[task.id] = task


def _refuse_declaration(task: ScheduledTask) -> None:
    if task.id in _REGISTRY:
        raise ScheduleError(f"scheduled task {task.id!r} is registered twice")
    if not task.id.strip():
        raise ScheduleError("a scheduled task needs an id")
    if not task.title.strip():
        raise ScheduleError(f"scheduled task {task.id!r} needs a title")
    if not task.explain.strip():
        raise ScheduleError(f"scheduled task {task.id!r} needs a line saying what it does")
    if task.job_type is None:
        raise ScheduleError(f"scheduled task {task.id!r} has no job type, so nothing could run it")
    if not task.whens or any(one not in WHENS for one in task.whens):
        raise ScheduleError(f"scheduled task {task.id!r} offers a When Sift does not know")
    if task.when_default not in task.whens:
        raise ScheduleError(f"scheduled task {task.id!r} starts on a When it does not offer")
    if task.id in task.reads or len(set(task.reads)) != len(task.reads):
        raise ScheduleError(f"scheduled task {task.id!r} reads a When twice or reads its own")


def _refuse_wiring(task: ScheduledTask) -> None:
    if task.reads and task.every is not None:
        raise ScheduleError(
            f"scheduled task {task.id!r} reads other Whens and has a clock of its own"
        )
    if task.at is not None and task.every is None:
        raise ScheduleError(f"scheduled task {task.id!r} keeps a time of day and has no clock")
    for key, under in task.drawn_under.items():
        if key not in task.setting_keys or any(one not in task.whens for one in under):
            raise ScheduleError(
                f"scheduled task {task.id!r} draws {key!r} under a When it does not offer, "
                "or draws a setting that is not its own"
            )
    for key in (*task.setting_keys, *task.also_reads, *((task.switch,) if task.switch else ())):
        if get_registered(key) is None:
            raise ScheduleError(
                f"scheduled task {task.id!r} names setting {key!r}, which nothing has registered"
            )


def retire_into_whens(
    key: str,
    task_ids: tuple[str, ...],
    *,
    why: str,
    folder_label: str | None = None,
    folder_help: str | None = None,
) -> None:
    retire_setting(
        key,
        into=tuple(when_key(one) for one in task_ids),
        read=_still_starts,
        write=_written_as_when,
        why=why,
        folder_label=folder_label,
        folder_help=folder_help,
    )


def is_a_when(key: str) -> bool:
    retired = get_retired(key)
    if retired is not None:
        return retired.read is _still_starts
    return any(task.when_key == key for task in _REGISTRY.values())


def registered_schedules() -> dict[str, ScheduledTask]:
    return dict(_REGISTRY)


def shown_schedules() -> dict[str, ScheduledTask]:
    return {task_id: task for task_id, task in _REGISTRY.items() if task.shown}


def get_schedule(task_id: str) -> ScheduledTask | None:
    return _REGISTRY.get(task_id)


def later_for(job_type: str, *, words: str | None, scheduled: bool = False) -> LaterFor:
    if words:
        return LaterFor.PUT_OFF
    timed = any(one.every is not None and one.job_type == job_type for one in _REGISTRY.values())
    return LaterFor.SCHEDULE if scheduled or timed else LaterFor.SETTLING


def scheduled_job_types() -> frozenset[str]:
    return frozenset(task.job_type for task in _REGISTRY.values() if task.job_type is not None)
