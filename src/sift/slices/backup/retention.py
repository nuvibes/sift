# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from sift.kernel.when import week_of


class Reason(StrEnum):
    BY_HAND = "by_hand"
    MONTH = "month"
    WEEK = "week"
    DAY = "day"
    NEWEST = "newest"


STRONGEST_FIRST = (Reason.BY_HAND, Reason.MONTH, Reason.WEEK, Reason.DAY, Reason.NEWEST)


@dataclass(frozen=True, slots=True)
class Tiers:
    daily: int
    weekly: int
    monthly: int
    newest: int = 1


@dataclass(frozen=True, slots=True)
class Dated:
    name: str
    taken_at: float
    by_hand: bool = False


@dataclass(frozen=True, slots=True)
class Verdict:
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
    return [one.backup for one in found if one.reason is None]
