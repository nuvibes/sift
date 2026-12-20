# SPDX-License-Identifier: AGPL-3.0-or-later
"""The rule for which automatic backups are kept, on dates alone: no folder, no clock.

The day of a moment is read in UTC here, a stand-in for the computer's own calendar, so each case
says the same thing on every machine.
"""

from __future__ import annotations

import random
from datetime import UTC, date, datetime, timedelta

import pytest

from sift.slices.backup.retention import Dated, Reason, Tiers, going, verdicts

pytestmark = pytest.mark.unit


def _day_of(at: float) -> date:
    return datetime.fromtimestamp(at, UTC).date()


def _at(day: date, hour: int = 3, minute: int = 0) -> float:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=UTC).timestamp()


def _one(day: date, hour: int = 3, *, by_hand: bool = False) -> Dated:
    return Dated(f"{day.isoformat()}-{hour:02d}", _at(day, hour), by_hand)


def _daily(last: date, days: int) -> list[Dated]:
    return [_one(last - timedelta(days=back)) for back in range(days)]


def _kept(backups: list[Dated], tiers: Tiers) -> dict[str, Reason]:
    return {
        one.backup.name: one.reason
        for one in verdicts(backups, tiers, _day_of)
        if one.reason is not None
    }


STANDARD = Tiers(daily=7, weekly=4, monthly=6)


def test_a_year_of_daily_backups_on_a_sunday_keeps_fifteen() -> None:
    """7 days, 4 weeks and 6 months is 17, less today's backup counted three times: 15. The last
    four Sundays and the last six month ends fall outside the seven days on this date."""
    kept = _kept(_daily(date(2026, 12, 20), 400), STANDARD)
    assert kept == {
        "2026-12-20-03": Reason.MONTH,
        **{f"2026-12-{day}-03": Reason.DAY for day in (19, 18, 17, 16, 15, 14)},
        "2026-12-13-03": Reason.WEEK,
        "2026-12-06-03": Reason.WEEK,
        "2026-11-29-03": Reason.WEEK,
        "2026-11-30-03": Reason.MONTH,
        "2026-10-31-03": Reason.MONTH,
        "2026-09-30-03": Reason.MONTH,
        "2026-08-31-03": Reason.MONTH,
        "2026-07-31-03": Reason.MONTH,
    }


def test_on_a_wednesday_last_sundays_backup_is_a_daily_one_and_a_week_so_fourteen() -> None:
    kept = _kept(_daily(date(2026, 12, 16), 400), STANDARD)
    assert len(kept) == 14
    assert kept["2026-12-13-03"] is Reason.WEEK
    assert "2026-11-29-03" in kept and "2026-11-22-03" not in kept


def test_days_without_a_backup_use_up_no_day() -> None:
    """A computer off for three weeks keeps the days it had before."""
    before = [_one(date(2026, 3, day)) for day in (1, 2, 3)]
    after = [_one(date(2026, 3, day)) for day in (25, 26)]
    kept = _kept([*before, *after], Tiers(daily=5, weekly=0, monthly=0))
    assert sorted(kept) == sorted(one.name for one in [*before, *after])


def test_the_newest_of_a_day_is_the_days_and_the_others_go() -> None:
    day = date(2026, 5, 6)
    morning, noon, night = _one(day, 6), _one(day, 12), _one(day, 22)
    yesterday = _one(day - timedelta(days=1), 22)
    found = verdicts([morning, yesterday, night, noon], Tiers(7, 0, 0), _day_of)
    assert [one.backup.name for one in found] == [
        night.name,
        noon.name,
        morning.name,
        yesterday.name,
    ]
    assert going(found) == [noon, morning]


def test_a_week_runs_monday_to_sunday_across_a_new_year_in_week_53() -> None:
    """28 December 2026 to 3 January 2027 is week 53 of 2026: one week over two years."""
    sunday_before = _one(date(2026, 12, 27))
    thursday = _one(date(2026, 12, 31))
    saturday = _one(date(2027, 1, 2))
    kept = _kept([sunday_before, thursday, saturday], Tiers(daily=1, weekly=2, monthly=0))
    assert kept == {saturday.name: Reason.WEEK, sunday_before.name: Reason.WEEK}
    by_month = _kept([sunday_before, thursday, saturday], Tiers(daily=1, weekly=0, monthly=2))
    assert by_month == {saturday.name: Reason.MONTH, thursday.name: Reason.MONTH}


def test_a_leap_day_is_the_end_of_its_month() -> None:
    days = [_one(date(2028, 2, 28)), _one(date(2028, 2, 29)), _one(date(2028, 3, 1))]
    assert _kept(days, Tiers(daily=1, weekly=0, monthly=2)) == {
        days[2].name: Reason.MONTH,
        days[1].name: Reason.MONTH,
    }


def test_one_day_and_no_weeks_or_months_keeps_the_newest_alone() -> None:
    assert _kept(_daily(date(2026, 6, 30), 60), Tiers(daily=1, weekly=0, monthly=0)) == {
        "2026-06-30-03": Reason.DAY
    }


def test_the_newest_backup_of_all_is_kept_whatever_the_figures() -> None:
    backups = _daily(date(2026, 6, 30), 10)
    assert _kept(backups, Tiers(daily=0, weekly=0, monthly=0, newest=0)) == {
        "2026-06-30-03": Reason.NEWEST
    }


def test_the_floor_keeps_the_newest_few_whatever_their_day() -> None:
    day = date(2026, 6, 30)
    backups = [_one(day, hour) for hour in (1, 2, 3, 4)]
    kept = _kept(backups, Tiers(daily=1, weekly=0, monthly=0, newest=3))
    assert kept == {
        "2026-06-30-04": Reason.DAY,
        "2026-06-30-03": Reason.NEWEST,
        "2026-06-30-02": Reason.NEWEST,
    }


def test_a_backup_saved_by_hand_is_never_gone_and_takes_no_days_place() -> None:
    day = date(2026, 6, 30)
    by_hand_today = _one(day, 23, by_hand=True)
    long_ago = _one(date(2020, 1, 1), by_hand=True)
    automatic = _daily(day, 5)
    found = verdicts([*automatic, by_hand_today, long_ago], Tiers(1, 0, 0), _day_of)
    reasons = {one.backup.name: one.reason for one in found}
    assert reasons[by_hand_today.name] is Reason.BY_HAND
    assert reasons[long_ago.name] is Reason.BY_HAND
    assert reasons["2026-06-30-03"] is Reason.DAY
    assert {one.name for one in going(found)} == {one.name for one in automatic[1:]}


# --- the update keeps everything the old rule kept -----------------------------------------------

DAY = 86_400


def _old_kept(backups: list[Dated], now: float, keep: int, days: int) -> set[str]:
    """The rule before: the newest `keep`, less any older than `days` days (zero is never)."""
    ordered = sorted(backups, key=lambda one: (one.taken_at, one.name))
    kept = ordered[max(len(ordered) - keep, 0) :]
    if days > 0:
        kept = [one for one in kept if one.taken_at >= now - days * DAY]
    return {one.name for one in kept}


def _carried_daily(keep: int, days: int) -> int:
    """What the settings step writes for the days kept: the age rule's days, or for "never" the
    count."""
    return days if days > 0 else keep


def _a_schedules_list(rng: random.Random) -> tuple[list[Dated], float]:
    """What an old schedule could leave: runs a day or more apart, at a time of day that moves,
    with now and then a second run on one day (the time of day moved later, a catch-up)."""
    moment = _at(date(2025, 1, 1)) + rng.randrange(DAY)
    made: list[Dated] = []
    for index in range(rng.randrange(1, 90)):
        made.append(Dated(f"b{index:03d}", moment))
        if rng.random() < 0.1:
            moment += rng.randrange(60, 6 * 3600)
        else:
            moment += rng.choice((1, 1, 1, 2, 7, 30)) * DAY + rng.randrange(-3600, 3600)
    return made, moment


def test_the_new_rule_keeps_everything_the_old_one_kept_with_the_count_as_its_floor() -> None:
    rng = random.Random(20261220)
    for _ in range(3000):
        backups, now = _a_schedules_list(rng)
        keep, days = rng.randrange(1, 61), rng.choice((0, 1, 2, 7, 14, 30, 365))
        tiers = Tiers(
            daily=_carried_daily(keep, days),
            weekly=rng.randrange(0, 10),
            monthly=rng.randrange(0, 10),
            newest=keep,
        )
        assert _old_kept(backups, now, keep, days) <= set(_kept(backups, tiers)), (keep, days)


def test_without_the_floor_only_a_second_run_on_one_day_or_a_run_a_day_late_is_lost() -> None:
    """Why the old count stays as a floor: with a floor of one, the old rule kept two things the
    new one drops. Two runs on one day both counted toward its newest few; and a run a few minutes
    later in the day than the one the age is measured from is inside the old age though its day
    is one past the days kept."""
    day = date(2026, 4, 10)
    twice = [_one(day, 3), _one(day, 9)]
    assert _old_kept(twice, _at(day, 10), keep=7, days=0) == {one.name for one in twice}
    assert "2026-04-10-03" not in _kept(twice, Tiers(daily=7, weekly=0, monthly=0))

    late = [Dated("first", _at(day, 3, 30)), Dated("second", _at(day + timedelta(days=1), 3))]
    now = _at(day + timedelta(days=1), 3)
    assert _old_kept(late, now, keep=7, days=1) == {"first", "second"}
    assert "first" not in _kept(late, Tiers(daily=1, weekly=0, monthly=0))
    assert "first" in _kept(late, Tiers(daily=1, weekly=0, monthly=0, newest=7))
