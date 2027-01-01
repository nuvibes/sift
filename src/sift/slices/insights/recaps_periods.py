# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import calendar
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum

from sift.slices.insights import statements

FLOOR_SITTINGS = statements.SITTINGS_FLOOR


ANNOUNCED_FOR_DAYS = 7


class PeriodKind(StrEnum):
    DAY = "day"
    WEEK = "week"
    MONTH = "month"
    YEAR = "year"


LONGEST_FIRST = (PeriodKind.YEAR, PeriodKind.MONTH, PeriodKind.WEEK, PeriodKind.DAY)


ANNOUNCED_DAYS: Mapping[PeriodKind, int] = {
    PeriodKind.DAY: 1,
    PeriodKind.WEEK: ANNOUNCED_FOR_DAYS,
    PeriodKind.MONTH: ANNOUNCED_FOR_DAYS,
    PeriodKind.YEAR: ANNOUNCED_FOR_DAYS,
}


SETTING_KEYS: Mapping[PeriodKind, str] = {
    PeriodKind.DAY: "insights.recap_day",
    PeriodKind.WEEK: "insights.recap_week",
    PeriodKind.MONTH: "insights.recap_month",
    PeriodKind.YEAR: "insights.recap_year",
}


@dataclass(frozen=True, slots=True)
class Period:
    kind: PeriodKind
    first: date
    last: date
    hours: statements.Clock = "12"

    @property
    def key(self) -> str:
        if self.kind is PeriodKind.DAY:
            return f"day:{self.first.isoformat()}"
        if self.kind is PeriodKind.WEEK:
            year, week, _ = self.first.isocalendar()
            return f"week:{year}-W{week:02d}"
        if self.kind is PeriodKind.MONTH:
            return f"month:{self.first.year}-{self.first.month:02d}"
        return f"year:{self.first.year}"

    def previous(self) -> Period:
        return period_of(self.kind, self.first - timedelta(days=1))

    def said_on(self, today: date) -> statements.Period:
        return statements.period_of(self.kind.value, self.first, today, None)

    @property
    def span(self) -> str:
        month = calendar.month_name
        if self.kind is PeriodKind.DAY:
            return f"{month[self.first.month]} {self.first.day}, {self.first.year}"
        if self.kind is PeriodKind.YEAR:
            return str(self.first.year)
        if self.kind is PeriodKind.MONTH:
            return f"{month[self.first.month]} {self.first.year}"
        start = f"{month[self.first.month]} {self.first.day}"
        if self.first.year != self.last.year:
            return (
                f"{start}, {self.first.year} to "
                f"{month[self.last.month]} {self.last.day}, {self.last.year}"
            )
        end = (
            str(self.last.day)
            if self.last.month == self.first.month
            else f"{month[self.last.month]} {self.last.day}"
        )
        return f"{start} to {end}, {self.last.year}"


def period_of(kind: PeriodKind, day: date) -> Period:
    bounds = statements.period_of(kind.value, day, day, None)
    return Period(kind, bounds.start, bounds.end)


def period_from_key(key: str) -> Period | None:
    kind, _, rest = key.partition(":")
    try:
        if kind == PeriodKind.DAY:
            return period_of(PeriodKind.DAY, date.fromisoformat(rest))
        if kind == PeriodKind.WEEK:
            year, _, week = rest.partition("-W")
            return period_of(PeriodKind.WEEK, date.fromisocalendar(int(year), int(week), 1))
        if kind == PeriodKind.MONTH:
            year, _, month = rest.partition("-")
            return period_of(PeriodKind.MONTH, date(int(year), int(month), 1))
        if kind == PeriodKind.YEAR:
            return period_of(PeriodKind.YEAR, date(int(rest), 1, 1))
    except ValueError:
        return None
    return None


def due(
    today: date, added_up_to: date | None, kinds: Iterable[PeriodKind] = tuple(PeriodKind)
) -> list[Period]:
    if added_up_to is None:
        return []
    closed = [period_of(kind, today).previous() for kind in kinds]
    return [period for period in closed if period.last <= added_up_to]


def title_of(period: Period, today: date) -> str:
    if period.kind is PeriodKind.DAY:
        return f"Your {statements.WEEKDAYS[period.first.weekday()]}"
    if period.kind is PeriodKind.WEEK:
        return "Your week"
    return f"Your {statements.named_period(period.said_on(today))}"


PREV = "prev"


USUAL = "usual"


def source(metric: str, key: str = "", *, before: bool = False, scope: str = "") -> str:
    scope = PREV if before else scope
    return f"{scope + ':' if scope else ''}{metric}|{key}"


def _parts(name: str) -> tuple[str, str, str]:
    scope, colon, rest = name.partition(":")
    if not colon or scope not in (PREV, USUAL):
        scope, rest = "", name
    metric, _, key = rest.partition("|")
    return scope, metric, key


def _usual_window(period: Period) -> tuple[date, date]:
    return period.first - timedelta(days=statements.USUAL_DAYS), period.first - timedelta(days=1)
