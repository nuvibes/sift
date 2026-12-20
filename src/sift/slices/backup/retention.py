# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which automatic backups are kept: the newest of each of the last few days, weeks and months.

Each one kept is a whole backup. A period counts only when a backup was saved in it, so a computer
left off for a fortnight keeps the history it had rather than losing it to the calendar. Days are
the computer running Sift's own calendar days, the clock a backup's name is written on, and a week
runs Monday to Sunday (`week_of`). No I/O here: the preview and the prune both ask this, so what
the screen says would go is what goes.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from sift.kernel.when import week_of


class Reason(StrEnum):
    """Why a backup is kept, strongest first in `STRONGEST_FIRST`."""

    BY_HAND = "by_hand"
    MONTH = "month"
    WEEK = "week"
    DAY = "day"
    NEWEST = "newest"


#: The one reason shown for a backup kept for several.
STRONGEST_FIRST = (Reason.BY_HAND, Reason.MONTH, Reason.WEEK, Reason.DAY, Reason.NEWEST)


@dataclass(frozen=True, slots=True)
class Tiers:
    """How many of each are kept. `newest` is a floor of the newest automatic backups, whatever
    their day; it is never below one, so the newest backup of all is always kept."""

    daily: int
    weekly: int
    monthly: int
    newest: int = 1


@dataclass(frozen=True, slots=True)
class Dated:
    """One backup in the folder: its name, the moment its name carries, and whether a person
    saved it, which no rule here ever deletes."""

    name: str
    taken_at: float
    by_hand: bool = False


@dataclass(frozen=True, slots=True)
class Verdict:
    """One backup and why it is kept, or None where it goes."""

    backup: Dated
    reason: Reason | None


def _month(day: date) -> tuple[int, int]:
    return day.year, day.month


def _newest_of_each(
    newest_first: Sequence[Dated],
    count: int,
    period: Callable[[date], Hashable],
    day_of: Callable[[float], date],
) -> set[str]:
    """The newest backup of each of the `count` most recent periods that hold one."""
    picked: set[str] = set()
    seen: set[Hashable] = set()
    for one in newest_first:
        which = period(day_of(one.taken_at))
        if which in seen:
            continue
        if len(seen) >= count:
            break
        seen.add(which)
        picked.add(one.name)
    return picked


def verdicts(
    backups: Sequence[Dated], tiers: Tiers, day_of: Callable[[float], date]
) -> list[Verdict]:
    """Every backup, newest first, with why it is kept or None where it goes.

    No today is taken: the counts are of periods that hold a backup, so the day the rule runs on
    changes nothing. Several automatic backups on one day: the newest is that day's, and the others
    go unless the floor of newest keeps them.
    """
    ordered = sorted(backups, key=lambda one: (one.taken_at, one.name), reverse=True)
    automatic = [one for one in ordered if not one.by_hand]
    reasons: dict[str, set[Reason]] = {one.name: set() for one in ordered}
    for one in ordered:
        if one.by_hand:
            reasons[one.name].add(Reason.BY_HAND)
    for reason, count, period in (
        (Reason.DAY, tiers.daily, lambda day: day),
        (Reason.WEEK, tiers.weekly, week_of),
        (Reason.MONTH, tiers.monthly, _month),
    ):
        for name in _newest_of_each(automatic, count, period, day_of):
            reasons[name].add(reason)
    for one in automatic[: max(1, tiers.newest)]:
        reasons[one.name].add(Reason.NEWEST)
    return [
        Verdict(one, next((r for r in STRONGEST_FIRST if r in reasons[one.name]), None))
        for one in ordered
    ]


def going(found: Sequence[Verdict]) -> list[Dated]:
    """The backups a verdict list deletes, newest first."""
    return [one.backup for one in found if one.reason is None]
