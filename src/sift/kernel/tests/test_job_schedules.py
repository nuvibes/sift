# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime

import pytest

import sift.main  # noqa: F401
from sift.kernel import settings_registry
from sift.kernel.jobs import schedules
from sift.kernel.jobs.quiet_hours import (
    WHEN_PRESS,
    WHEN_QUIET,
    WHEN_WORK,
    due_at,
    is_open,
    next_closing,
    next_opening,
    time_of_day,
    within,
)
from sift.kernel.jobs.schedules import (
    RUN_NOW,
    WHEN_MIXED,
    ScheduledTask,
    ScheduleError,
    get_schedule,
    register_schedule,
    registered_schedules,
    scheduled_job_types,
    shown_schedules,
    when_key,
)
from sift.kernel.settings_registry import get_registered, get_removed, get_retired
from sift.slices.backup.service import AT_KEY, EVERY_DAYS_KEY

DAY = 24 * 3600


@pytest.fixture
def clean_registry() -> Iterator[None]:
    kept_tasks = dict(schedules._REGISTRY)
    kept_settings = dict(settings_registry._REGISTRY)
    kept_retired = dict(settings_registry._RETIRED)
    try:
        yield
    finally:
        schedules._REGISTRY.clear()
        schedules._REGISTRY.update(kept_tasks)
        settings_registry._REGISTRY.clear()
        settings_registry._REGISTRY.update(kept_settings)
        settings_registry._RETIRED.clear()
        settings_registry._RETIRED.update(kept_retired)


def _task(**changes: object) -> ScheduledTask:
    fields: dict[str, object] = {
        "id": "nightly-tidying",
        "title": "Nightly tidying",
        "explain": "Puts the library's records in order while nobody is looking.",
        "setting_keys": (EVERY_DAYS_KEY,),
        "job_type": "backup_run",
    }
    fields.update(changes)
    return ScheduledTask(**fields)  # type: ignore[arg-type]


def test_a_task_nothing_can_run_is_refused(clean_registry: None) -> None:
    with pytest.raises(ScheduleError, match="nothing could run it"):
        register_schedule(_task(job_type=None))


def test_a_task_naming_a_setting_nobody_registered_is_refused(clean_registry: None) -> None:
    with pytest.raises(ScheduleError, match="nothing has registered"):
        register_schedule(_task(setting_keys=("no.such.setting",)))
    assert get_registered(when_key("nightly-tidying")) is None, "and nothing was half-declared"


def test_a_when_the_task_does_not_offer_cannot_be_its_default(clean_registry: None) -> None:
    with pytest.raises(ScheduleError, match="does not offer"):
        register_schedule(_task(whens=(WHEN_WORK, WHEN_PRESS), when_default=WHEN_QUIET))


@pytest.mark.parametrize(
    ("changes", "refusal"),
    [
        ({"id": "  "}, "needs an id"),
        ({"title": ""}, "needs a title"),
        ({"explain": " "}, "needs a line saying what it does"),
        ({"whens": (WHEN_WORK, "whenever")}, "does not know"),
        ({"whens": ()}, "does not know"),
    ],
)
def test_a_task_with_nothing_to_draw_its_row_from_is_refused(
    clean_registry: None, changes: dict[str, object], refusal: str
) -> None:
    with pytest.raises(ScheduleError, match=refusal):
        register_schedule(_task(**changes))


def test_a_task_that_waits_for_work_has_no_interval() -> None:
    assert _task().interval({}) is None


def test_a_task_cannot_be_declared_twice(clean_registry: None) -> None:
    register_schedule(_task())
    with pytest.raises(ScheduleError, match="twice"):
        register_schedule(_task())


def test_declaring_a_task_registers_its_when_as_a_setting(clean_registry: None) -> None:
    register_schedule(_task(when_default=WHEN_QUIET))
    declared = get_registered(when_key("nightly-tidying"))
    assert declared is not None
    assert declared.default == WHEN_QUIET
    assert declared.choices == (WHEN_WORK, WHEN_QUIET, WHEN_PRESS)
    assert declared.choice_labels == (
        "As files are imported",
        "During quiet hours",
        "Only when you click Run now",
    )
    assert get_schedule("nightly-tidying") is not None


def test_the_first_when_is_named_for_what_starts_the_task() -> None:
    tasks = registered_schedules()
    assert tasks["generate"].when_labels({})[WHEN_WORK] == "As files are imported"
    assert tasks["scan"].cadence({}) == "As files are imported"
    backup = tasks["backup"]
    daily = {EVERY_DAYS_KEY: 1}
    assert backup.when_labels(daily)[WHEN_WORK] == "On a schedule"
    assert backup.when_labels()[WHEN_WORK] == "On a schedule"
    declared = get_registered(backup.when_key)
    assert declared is not None and declared.choice_labels is not None
    assert declared.choice_labels[0] == "On a schedule"
    for task in tasks.values():
        assert list(task.when_labels({})) == list(task.whens)
        assert task.when_labels({})[WHEN_PRESS] == "Only when you click Run now"


def test_a_new_library_generates_as_files_arrive() -> None:
    tasks = registered_schedules()
    assert tasks["generate"].when({}) == WHEN_WORK
    assert tasks["scan"].when({}) == WHEN_WORK
    assert tasks["music"].when({}) == WHEN_PRESS
    assert tasks["generate"].when({when_key("generate"): WHEN_PRESS}) == WHEN_PRESS


def test_identify_runs_as_files_arrive_once_its_switch_is_on() -> None:
    tasks = registered_schedules()
    for identify in ("faces", "smart-search", "watermarks"):
        assert tasks[identify].when({}) == WHEN_WORK, identify


def test_every_task_the_plan_names_is_declared_with_a_when() -> None:
    expected = {
        "scan",
        "generate",
        "faces",
        "smart-search",
        "watermarks",
        "music",
        "duplicates",
        "suggestions",
        "enrichment",
        "backup",
        "quarantine-prune",
        "search-records-prune",
        "update-check",
    }
    assert expected <= set(registered_schedules())
    for task_id in expected:
        assert get_registered(when_key(task_id)) is not None, task_id
    assert "recognition-night" not in registered_schedules(), "quiet hours is not a task"


def test_the_identify_stage_reads_its_three_whens_and_writes_all_of_them() -> None:
    identify = registered_schedules()["identify"]
    three = tuple(when_key(one) for one in ("faces", "smart-search", "watermarks"))
    assert get_registered(identify.when_key) is None, "a stored Identify When could disagree"
    master = get_retired(identify.when_key)
    assert master is not None and master.into == three
    assert master.read((WHEN_QUIET, WHEN_QUIET, WHEN_QUIET)) == WHEN_QUIET
    assert master.read((WHEN_QUIET, WHEN_WORK, WHEN_QUIET)) == WHEN_MIXED
    assert master.write(WHEN_WORK, (WHEN_QUIET, WHEN_PRESS, WHEN_QUIET)) == (WHEN_WORK,) * 3
    with pytest.raises(settings_registry.SettingError):
        master.write(WHEN_MIXED, (WHEN_QUIET, WHEN_WORK, WHEN_QUIET))
    assert identify.when({identify.when_key: WHEN_MIXED}) == WHEN_MIXED
    assert identify.cadence({identify.when_key: WHEN_MIXED}) == "Mixed"
    assert registered_schedules()["scan"].when({when_key("scan"): WHEN_MIXED}) == WHEN_WORK


def test_the_three_stages_name_their_press_and_every_other_task_says_run_now() -> None:
    presses = {task.id: task.press for task in registered_schedules().values()}
    assert presses.pop("scan") == "Scan now"
    assert presses.pop("generate") == "Generate now"
    assert presses.pop("identify") == "Identify now"
    assert set(presses.values()) == {RUN_NOW}


def test_upkeep_nobody_times_is_on_no_pane_and_still_has_its_when() -> None:
    unshown = {task.id for task in registered_schedules().values() if not task.shown}
    assert unshown == {
        "face-subscriptions",
        "messages-prune",
        "quarantine-prune",
        "search-records-prune",
        "selections-prune",
        "unplayed-copies",
        "update-check",
    }
    assert not unshown & set(shown_schedules())
    for task_id in unshown:
        assert get_registered(when_key(task_id)) is not None, task_id


def test_a_task_is_off_while_its_features_switch_is_off() -> None:
    task = _task(switch=EVERY_DAYS_KEY)
    assert task.switched_off({EVERY_DAYS_KEY: False}) is True
    assert task.switched_off({EVERY_DAYS_KEY: 1}) is False
    assert EVERY_DAYS_KEY in task.keys_read()
    assert _task().switched_off({}) is False, "a task with no switch is never switched off"


def test_a_reading_that_names_itself_or_keeps_a_clock_is_refused(clean_registry: None) -> None:
    with pytest.raises(ScheduleError, match="reads a When twice or reads its own"):
        register_schedule(_task(reads=("nightly-tidying", "scan")))
    with pytest.raises(ScheduleError, match="clock of its own"):
        register_schedule(_task(reads=("scan",), every=lambda _values: DAY))


def test_a_press_only_task_is_off_and_says_when_it_runs() -> None:
    backup = registered_schedules()["backup"]
    daily = {EVERY_DAYS_KEY: 1, backup.when_key: WHEN_WORK}
    assert backup.is_on(daily) is True
    assert backup.cadence(daily) == "Every day"
    assert backup.cadence({**daily, backup.when_key: WHEN_QUIET}) == "Every day, during quiet hours"
    assert backup.is_on({**daily, backup.when_key: WHEN_PRESS}) is False
    assert backup.cadence({**daily, backup.when_key: WHEN_PRESS}) == "Only when you click Run now"
    said = {
        days: backup.cadence({EVERY_DAYS_KEY: days, AT_KEY: "04:30", backup.when_key: WHEN_WORK})
        for days in (1, 3, 7, 14, 10)
    }
    assert said == {
        1: "Every day",
        3: "Every 3 days",
        7: "Every week",
        14: "Every 2 weeks",
        10: "Every 10 days",
    }
    assert backup.cadence({EVERY_DAYS_KEY: 3}) == "Only when you click Run now", "the default When"


def test_an_interval_shorter_than_a_day_is_said_in_hours_and_never_as_none() -> None:
    for seconds in (3600, 1800):
        said = _task(every=lambda _values, every=seconds: every).cadence({})
        assert said == "Every hour", "under an hour is said as every hour, never every 0 hours"
    assert _task(every=lambda _values: 6 * 3600).cadence({}) == "Every 6 hours"


def test_a_row_is_drawn_only_under_the_whens_it_means_something_under() -> None:
    task = _task(
        setting_keys=(EVERY_DAYS_KEY, AT_KEY),
        drawn_under={AT_KEY: (WHEN_WORK,)},
        every=lambda _values: DAY,
    )

    assert task.drawn_keys({task.when_key: WHEN_WORK}) == (EVERY_DAYS_KEY, AT_KEY)
    assert task.drawn_keys({task.when_key: WHEN_PRESS}) == (EVERY_DAYS_KEY,)


def test_a_time_of_day_is_read_only_on_its_schedule() -> None:
    backup = registered_schedules()["backup"]
    values = {EVERY_DAYS_KEY: 1, AT_KEY: "04:30"}
    assert backup.time_of_day({**values, backup.when_key: WHEN_WORK}) == "04:30"
    assert backup.time_of_day({**values, backup.when_key: WHEN_QUIET}) is None
    assert backup.time_of_day({**values, backup.when_key: WHEN_PRESS}) is None
    assert _task(every=lambda _values: DAY).time_of_day({}) is None, "a task that keeps none"


def test_a_time_of_day_without_a_clock_or_a_row_under_a_when_not_offered_is_refused(
    clean_registry: None,
) -> None:
    with pytest.raises(ScheduleError, match="no clock"):
        register_schedule(_task(at=lambda _values: "03:00"))
    with pytest.raises(ScheduleError, match="does not offer"):
        register_schedule(
            _task(whens=(WHEN_WORK, WHEN_PRESS), drawn_under={EVERY_DAYS_KEY: (WHEN_QUIET,)})
        )
    with pytest.raises(ScheduleError, match="not its own"):
        register_schedule(_task(drawn_under={AT_KEY: (WHEN_WORK,)}))


def test_the_quarantine_sweep_has_nothing_to_do_at_zero_days() -> None:
    sweep = registered_schedules()["quarantine-prune"]
    assert sweep.interval({"quarantine.keep_days": 0}) is None
    assert sweep.cadence({"quarantine.keep_days": 0}) == "Off"
    assert sweep.interval({"quarantine.keep_days": 30}) == DAY


def test_every_declared_task_reads_only_settings_it_has_named() -> None:
    for task in registered_schedules().values():
        assert set(task.setting_keys) <= set(task.keys_read())
        assert task.when_key in task.keys_read()


def test_every_timed_task_is_a_recurring_job_the_gate_knows() -> None:
    for task in registered_schedules().values():
        if task.every is not None:
            assert task.job_type in scheduled_job_types()


def test_every_old_switch_reads_through_its_tasks_when() -> None:
    retired = get_retired("importing.generate")
    assert retired is not None and retired.into == (when_key("generate"),)
    assert retired.read((WHEN_PRESS,)) is False
    assert retired.read((WHEN_QUIET,)) is True
    assert retired.write(False, (WHEN_QUIET,)) == (WHEN_PRESS,)
    assert retired.write(True, (WHEN_PRESS,)) == (WHEN_WORK,)
    assert retired.write(True, (WHEN_QUIET,)) == (WHEN_QUIET,)
    master = get_retired("importing.identify")
    assert master is not None and len(master.into) == 3
    assert master.read((WHEN_PRESS, WHEN_PRESS, WHEN_WORK)) is True
    assert master.read((WHEN_PRESS, WHEN_PRESS, WHEN_PRESS)) is False
    assert get_retired("faces.nightly_from") is None
    assert get_removed("faces.nightly_from") is not None
    assert get_removed("faces.nightly_until") is not None


def _at(when: str, *, days: int = 0) -> int:
    hours, minutes = when.split(":")
    moment = datetime.now().replace(hour=int(hours), minute=int(minutes), second=0, microsecond=0)
    return int(moment.timestamp()) + days * DAY


def test_a_clock_time_nobody_can_read_falls_back_and_then_to_midnight() -> None:
    from datetime import time

    from sift.kernel.jobs.quiet_hours import DEFAULT_FROM, clock

    assert clock("23:30") == time(23, 30)
    assert clock("half past eleven") == clock(DEFAULT_FROM)
    assert clock("nonsense", fallback="also nonsense") == time(0, 0)


def test_the_range_closes_at_its_end_today_or_tomorrow() -> None:
    early = int(datetime(2026, 3, 10, 2, 0).timestamp())
    late = int(datetime(2026, 3, 10, 8, 0).timestamp())

    assert next_closing("23:00", "07:00", early) == int(datetime(2026, 3, 10, 7, 0).timestamp())
    assert next_closing("23:00", "07:00", late) == int(datetime(2026, 3, 11, 7, 0).timestamp())


def test_a_range_through_midnight_is_open_either_side_of_it() -> None:
    assert is_open("23:00", "07:00", _at("23:30"))
    assert is_open("23:00", "07:00", _at("03:00"))
    assert not is_open("23:00", "07:00", _at("12:00"))


def test_equal_ends_are_the_whole_day_never_none_of_it() -> None:
    assert is_open("02:00", "02:00", _at("14:00"))
    assert next_closing("02:00", "02:00", _at("14:00")) is None


def test_the_range_opens_now_tonight_or_tomorrow() -> None:
    assert next_opening("23:00", "07:00", _at("00:30")) == _at("00:30")
    assert next_opening("23:00", "07:00", _at("14:00")) == _at("23:00")
    assert next_opening("01:00", "05:00", _at("09:00")) == _at("01:00", days=1)


def test_a_timed_task_as_soon_as_there_is_work_runs_its_interval_after_the_last() -> None:
    since = _at("10:00")
    assert (
        due_at(when=WHEN_WORK, every=DAY, since=since, now=since, start="23:00", end="07:00")
        == since + DAY
    )


def test_a_nightly_task_runs_at_the_next_opening_on_the_day_it_falls_due() -> None:
    since = _at("23:05")
    due = due_at(when=WHEN_QUIET, every=DAY, since=since, now=since, start="23:00", end="07:00")
    assert due == _at("23:00", days=1)


def test_a_weekly_nightly_task_is_never_moved_to_an_earlier_day() -> None:
    since = _at("23:05")
    due = due_at(when=WHEN_QUIET, every=7 * DAY, since=since, now=since, start="23:00", end="07:00")
    assert due == _at("23:00", days=7)


def test_a_task_that_fell_due_while_the_device_was_off_runs_now() -> None:
    since = _at("10:00", days=-9)
    now = _at("10:00")
    assert (
        due_at(when=WHEN_WORK, every=DAY, since=since, now=now, start="23:00", end="07:00") == now
    )


def test_a_daily_task_at_a_time_of_day_runs_then_on_the_day_after_its_last_run() -> None:
    since = _at("03:05")
    due = due_at(
        when=WHEN_WORK, every=DAY, since=since, now=since, start="23:00", end="07:00", at="03:00"
    )
    assert due == _at("03:00", days=1)


def test_a_time_of_day_is_never_less_than_half_the_interval_after_the_last_run() -> None:
    early = _at("01:00")
    due = due_at(
        when=WHEN_WORK, every=DAY, since=early, now=early, start="23:00", end="07:00", at="14:30"
    )
    assert due == _at("14:30")
    late = _at("03:00")
    due = due_at(
        when=WHEN_WORK, every=DAY, since=late, now=late, start="23:00", end="07:00", at="14:30"
    )
    assert due == _at("14:30", days=1)
    since = _at("01:00")
    weekly = due_at(
        when=WHEN_WORK,
        every=7 * DAY,
        since=since,
        now=since,
        start="23:00",
        end="07:00",
        at="02:00",
    )
    assert weekly == _at("02:00", days=7), "a week on, never a day early"


def test_a_time_of_day_missed_while_the_device_was_off_runs_now() -> None:
    since = _at("03:00", days=-3)
    now = _at("10:00")
    due = due_at(
        when=WHEN_WORK, every=DAY, since=since, now=now, start="23:00", end="07:00", at="03:00"
    )
    assert due == now


def test_a_task_that_never_ran_waits_for_its_time_of_day_and_quiet_hours_ignore_it() -> None:
    now = _at("14:00")
    first = due_at(
        when=WHEN_WORK, every=DAY, since=None, now=now, start="23:00", end="07:00", at="03:00"
    )
    assert first == _at("03:00", days=1)
    assert due_at(when=WHEN_WORK, every=DAY, since=None, now=now, start="23:00", end="07:00") == now
    since = _at("23:05")
    quiet = due_at(
        when=WHEN_QUIET, every=DAY, since=since, now=since, start="23:00", end="07:00", at="03:00"
    )
    assert quiet == _at("23:00", days=1)


def test_a_clock_time_is_checked_where_it_arrives() -> None:
    assert time_of_day("7:05") == "07:05"
    for wrong in ("24:00", "12:60", "12", chr(0xB9) + ":00", " 5:00", 1200):
        with pytest.raises(ValueError):
            time_of_day(wrong)
    assert within(datetime.now().replace(hour=3).time(), "23:00", "07:00")


def test_a_row_put_off_in_words_waits_for_those_and_not_for_a_schedule() -> None:
    assert schedules.later_for("scan", words="The disk is full.") is schedules.LaterFor.PUT_OFF
