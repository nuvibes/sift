# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from datetime import date

from sift.kernel.access.sentences import Line, said
from sift.slices.insights.statements import (
    KIND_WORDS,
    THEATER,
    WEEKDAYS,
    Clock,
    Moment,
    Named,
    Period,
    _day_words,
    _on,
    count,
    counted,
    duration,
    named,
    once,
    when,
)


def most_viewed_file(period: Period, file: Named, views: int) -> Line:
    return said(
        f"The file you viewed most {when(period)} was ",
        named(file),
        f": {counted(views, 'view', 'views')}.",
    )


def first_and_last(
    period: Period, first: Named, began: Moment, last: Named, ended: Moment, hours: Clock
) -> Line:
    late = ended.minute >= 24 * 60
    return said(
        f"Your first file {when(period)} was ",
        named(first),
        f",{_on(period, began, always=False)} at {began.clock(hours)}, and your last ",
        named(last),
        f",{_on(period, ended, always=late)} at {ended.clock(hours)}.",
    )


def new_favourite(period: Period, file: Named, views: int) -> Line:
    return said(
        f"A new favorite {when(period)}: ",
        named(file),
        f", viewed {once(views)} on the first day.",
    )


def rediscovered(period: Period, file: Named, days: int) -> Line:
    return said(
        "Welcome back to ",
        named(file),
        f", viewed again {when(period)} after {counted(days, 'day', 'days')}.",
    )


def longest_session(period: Period, ms: int, pages: int) -> Line:
    head = f"Your longest session {when(period)} ran {duration(ms)}"
    if pages <= 0:
        return said(f"{head}.")
    return said(f"{head}, across {counted(pages, 'page', 'pages')}.")


def downloaded(period: Period, files: int) -> Line | None:
    if files <= 0:
        return None
    return said(f"Sift finished {counted(files, 'download', 'downloads')} for you {when(period)}.")


def theater_showed(period: Period, files: int) -> Line | None:
    if files <= 0:
        return None
    return said(f"Theater showed you {counted(files, 'file', 'files')} {when(period)}.")


def most_viewed_files(period: Period) -> Line:
    return said(f"The files you viewed most {when(period)}.")


def _mostly(kind: str) -> str:
    return "Theater" if kind == THEATER else KIND_WORDS[kind][1]


def focus(first_month: str, first_kind: str, last_month: str, last_kind: str) -> Line:
    if first_kind != last_kind:
        return said(
            f"Your focus shifted: {first_month} was mostly {_mostly(first_kind)}, "
            f"{last_month} mostly {_mostly(last_kind)}."
        )
    return said(
        f"Much the same: mostly {_mostly(first_kind)} in {first_month} and in {last_month}."
    )


def months_led(period: Period, person: Named, months: int, of: int) -> Line:
    return said(
        named(person),
        f" was the Person you viewed most in {count(months)} of "
        f"{counted(of, 'month', 'months')} {when(period)}.",
    )


def days_viewed(period: Period, days: int, busiest: date) -> Line:
    return said(
        f"You viewed files on {counted(days, 'day', 'days')} {when(period)}, the most on "
        f"{day_named(busiest, period.today)}."
    )


def day_named(day: date, today: date) -> str:
    return f"{WEEKDAYS[day.weekday()]}, {_day_words(day, today)}"
