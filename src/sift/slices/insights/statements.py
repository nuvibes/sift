# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import calendar
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal
from urllib.parse import quote

from sift.kernel.access.sentences import Line, Piece, and_then, many, plural, said, thing
from sift.kernel.when import week_of

SITTINGS_FLOOR = 10


DECISIONS_FLOOR = 5


SHARE_FLOOR = 10


NOT_ENOUGH = "There isn't enough activity in this period to show yet."


NOTHING_YET = "Your activity shows here after you view a few files."


NOTHING_SHARED = "Nobody has shared anything with you yet."


CAME_BACK = 3


USUAL_DAYS = 28


USUAL_FLOOR_DAYS = 7


ABOUT_OVER = 100_000


KINDS = ("video", "image", "gif")


THEATER = "theater"


KIND_WORDS: Mapping[str, tuple[str, str]] = {
    "video": ("video", "videos"),
    "image": ("picture", "pictures"),
    "gif": ("GIF", "GIFs"),
}


SPANS = ("day", "week", "month", "year", "all")


WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


WEEKDAYS_SHORT = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


@dataclass(frozen=True, slots=True)
class Period:
    span: str
    start: date
    end: date
    today: date

    @property
    def is_open(self) -> bool:
        return self.start <= self.today <= self.end

    @property
    def days_so_far(self) -> int:
        last = min(self.end, self.today)
        return max((last - self.start).days + 1, 0)

    def previous(self) -> Period | None:
        if self.span == "all":
            return None
        return period_of(self.span, self.start - timedelta(days=1), self.today, None)


def period_of(span: str, at: date, today: date, first: date | None) -> Period:
    if span == "day":
        return Period(span, at, at, today)
    if span == "week":
        start = week_of(at)
        return Period(span, start, start + timedelta(days=6), today)
    if span == "month":
        last = calendar.monthrange(at.year, at.month)[1]
        return Period(span, at.replace(day=1), at.replace(day=last), today)
    if span == "year":
        return Period(span, date(at.year, 1, 1), date(at.year, 12, 31), today)
    if span == "all":
        return Period(span, min(first or today, today), today, today)
    raise ValueError(f"not a span: {span!r}")


def _day_words(day: date, today: date) -> str:
    words = f"{calendar.month_name[day.month]} {day.day}"
    return words if day.year == today.year else f"{words}, {day.year}"


def _month_words(start: date, today: date) -> str:
    words = calendar.month_name[start.month]
    return words if start.year == today.year else f"{words} {start.year}"


def when(period: Period) -> str:
    today = period.today
    if period.span == "day":
        if period.start == today:
            return "today"
        if period.start == today - timedelta(days=1):
            return "yesterday"
        return f"on {WEEKDAYS[period.start.weekday()]}, {_day_words(period.start, today)}"
    if period.span == "week":
        if period.is_open:
            return "this week"
        if period.end == today - timedelta(days=today.weekday() + 1):
            return "last week"
        return f"in the week of {_day_words(period.start, today)}"
    if period.span == "month":
        return "this month" if period.is_open else f"in {_month_words(period.start, today)}"
    if period.span == "year":
        return "this year" if period.is_open else f"in {period.start.year}"
    return "overall"


def named_period(period: Period) -> str:
    today = period.today
    if period.span == "day":
        if period.start == today:
            return "today"
        if period.start == today - timedelta(days=1):
            return "yesterday"
        return _day_words(period.start, today)
    if period.span == "week":
        if period.is_open:
            return "this week"
        if period.end == today - timedelta(days=today.weekday() + 1):
            return "last week"
        return f"the week of {_day_words(period.start, today)}"
    if period.span == "month":
        return _month_words(period.start, today)
    if period.span == "year":
        return str(period.start.year)
    return "this"


def _nearest(numerator: int, denominator: int) -> int:
    return (2 * numerator + denominator) // (2 * denominator)


def count(value: int) -> str:
    if value > ABOUT_OVER:
        return f"about {many(_nearest(value, 1000) * 1000)}"
    return many(value)


def counted(value: int, one: str, more: str) -> str:
    return plural(value, one, more, number=count)


def duration(ms: int) -> str:
    minutes = _nearest(max(ms, 0), 60_000)
    if minutes < 1:
        return "less than a minute"
    if minutes < 60:
        return counted(minutes, "minute", "minutes")
    if minutes < 120:
        rest = minutes - 60
        return "1 hour" if rest == 0 else f"1 hour {counted(rest, 'minute', 'minutes')}"
    hours = counted(_nearest(ms, 3_600_000), "hour", "hours")
    return f"about {hours}" if minutes < 24 * 60 and minutes % 60 else hours


def duration_short(ms: int) -> str:
    ms = max(ms, 0)
    if ms < 60_000:
        return "under a minute"
    minutes = _nearest(ms, 60_000)
    if minutes < 60:
        return f"{minutes} min"
    if minutes < 24 * 60:
        return _pair(minutes // 60, "h", minutes % 60, "min")
    hours = _nearest(ms, 3_600_000)
    return _pair(hours // 24, "d", hours % 24, "h")


def _pair(big: int, big_unit: str, small: int, small_unit: str) -> str:
    return f"{big} {big_unit}" if small == 0 else f"{big} {big_unit} {small} {small_unit}"


_UNIT_NOUNS: Mapping[str, tuple[str, str]] = {
    "views": ("view", "views"),
    "times": ("time", "times"),
    "presses": ("press", "presses"),
    "files": ("file", "files"),
}


def figure_said(value: int, unit: str) -> str:
    if unit == "ms":
        return "0 min" if value <= 0 else duration_short(value)
    if unit in _UNIT_NOUNS:
        return counted(value, *_UNIT_NOUNS[unit])
    if unit == "count":
        return count(value)
    return ""


def shares_of(values: Sequence[int], whole: int) -> list[int]:
    total = sum(max(value, 0) for value in values)
    if total <= 0 or whole <= 0:
        return [0 for _ in values]
    floors = [max(value, 0) * whole // total for value in values]
    rests = [
        max(value, 0) * whole - floor * total for value, floor in zip(values, floors, strict=True)
    ]
    left = whole - sum(floors)
    for at in sorted(range(len(values)), key=lambda one: (-rests[one], one))[:left]:
        floors[at] += 1
    return floors


def _parts_of(total_ms: int, parts: Sequence[int]) -> list[str]:
    minutes = _nearest(max(total_ms, 0), 60_000)
    if minutes >= 120:
        hours = shares_of(parts, _nearest(total_ms, 3_600_000))
        said_as: list[str] = []
        for h, ms in zip(hours, parts, strict=True):
            if h >= 2 or (h == 1 and duration(ms) == "1 hour"):
                bare = not said_as or said_as[-1][-1].isdecimal()
                said_as.append(count(h) if bare else _hours(h))
            else:
                said_as.append(duration(ms))
        return said_as
    shared = shares_of(parts, minutes)
    if minutes < 60:
        return [count(one) if one > 0 else duration(0) for one in shared]
    return [_minutes(one) for one in shared]


def _hours(hours: int) -> str:
    return "1 hour" if hours == 1 else f"{count(hours)} hours"


def _minutes(minutes: int) -> str:
    return duration(minutes * 60_000)


Clock = Literal["12", "24"]


def clock(minute: int, hours: Clock) -> str:
    minute %= 24 * 60
    hour, past = divmod(minute, 60)
    if hours == "24":
        return f"{hour:02d}:{past:02d}"
    return f"{hour % 12 or 12}:{past:02d} {'AM' if hour < 12 else 'PM'}"


def hour_mark(hour: int, hours: Clock) -> str:
    hour %= 24
    if hours == "24":
        return f"{hour:02d}"
    return f"{hour % 12 or 12} {'AM' if hour < 12 else 'PM'}"


def once(times: int) -> str:
    return {1: "once", 2: "twice"}.get(times, f"{count(times)} times")


@dataclass(frozen=True, slots=True)
class Named:
    kind: str
    id: str
    name: str


_ADDRESS_OF: Mapping[str, str] = {"wall": "/theater?wall={id}"}


def named(one: Named) -> Piece:
    address = _ADDRESS_OF.get(one.kind)
    href = address.format(id=quote(one.id, safe="")) if address else None
    return thing(one.kind, one.id, one.name, href=href)


def plain(words: str) -> Line:
    return said(words)


def viewed(period: Period, total_ms: int, parts: Mapping[str, int]) -> Line:
    whole = duration(total_ms)
    so_far = " so far" if period.is_open and period.span != "all" else ""
    shown = [(kind, ms) for kind, ms in _in_order(parts) if ms > 0]
    if len(shown) == 1:
        return said(f"You viewed {whole} {_of(shown[0][0])} {when(period)}{so_far}.")
    words = _parts_of(total_ms, [ms for _, ms in shown])
    pieces = ", ".join(
        f"{said_as} {_of(kind)}" for (kind, _), said_as in zip(shown, words, strict=True)
    )
    if not pieces:
        return said(f"You viewed {whole} {when(period)}{so_far}.")
    return said(f"You viewed {whole} {when(period)}{so_far}: {pieces}.")


def _in_order(parts: Mapping[str, int]) -> list[tuple[str, int]]:
    return [(kind, parts.get(kind, 0)) for kind in (*KINDS, THEATER)]


def _of(kind: str) -> str:
    return "in Theater" if kind == THEATER else f"of {KIND_WORDS[kind][1]}"


def compared(period: Period, this_ms: int, before: Period, before_ms: int) -> Line | None:
    if period.is_open or before.is_open:
        return None
    name = named_period(before)
    than = "the week before" if period.span == "week" else name
    if period.span == "day":
        than = "the day before"
    difference = this_ms - before_ms
    if duration(abs(difference)) == "less than a minute" or difference == 0:
        return said(f"That's the same as {than}.")
    more = "more" if difference > 0 else "fewer"
    return said(f"That's {duration(abs(difference))} {more} than {than}.")


def compared_with_usual(this_ms: int, usual_ms: int) -> Line:
    difference = this_ms - usual_ms
    if difference == 0 or duration(abs(difference)) == "less than a minute":
        return said("That's the same as your daily average.")
    more = "more" if difference > 0 else "less"
    return said(f"That's {duration(abs(difference))} {more} than your daily average.")


def biggest(period: Period, day: date, ms: int) -> Line | None:
    if ms <= 0 or period.span == "day":
        return None
    if period.span == "week":
        return said(f"{WEEKDAYS[day.weekday()]} was your biggest day: {duration(ms)}.")
    if period.span == "month":
        return said(f"{_day_words(day, period.today)} was your biggest day: {duration(ms)}.")
    month = _month_words(day.replace(day=1), period.today)
    return said(f"{month} was your biggest month: {duration(ms)}.")


def busiest_hour(hour: int, ms: int, hours: Clock) -> Line | None:
    if ms <= 0:
        return None
    return said(f"Your most-viewed hour began at {clock(hour * 60, hours)}: {duration(ms)}.")


def files_by_kind(files: Mapping[str, int], sittings: int) -> Line | None:
    parts = [counted(files.get(kind, 0), *KIND_WORDS[kind]) for kind in KINDS if files.get(kind)]
    if not parts:
        return None
    joined = and_then(parts)
    comma = "," if len(parts) > 1 else ""
    return said(f"{joined}{comma} across {counted(sittings, 'view', 'views')}.")


def most_viewed_person(period: Period, person: Named, ms: int, files: Mapping[str, int]) -> Line:
    parts = [duration(ms)]
    parts += [counted(files.get(kind, 0), *KIND_WORDS[kind]) for kind in KINDS if files.get(kind)]
    return said(
        f"Your most-viewed Person {when(period)} was ", named(person), f": {and_then(parts)}."
    )


_THING_WORDS: Mapping[str, str] = {"site": "Site", "tag": "Tag", "song": "Song"}


def most_viewed(period: Period, one: Named, ms: int) -> Line:
    return said(
        f"Your most-viewed {_THING_WORDS.get(one.kind, one.kind)} {when(period)} was ",
        named(one),
        f": {duration(ms)}.",
    )


def most_viewed_people(period: Period) -> Line:
    return said(f"The People you viewed most {when(period)}.")


def theater(period: Period, total_ms: int, wall: Named | None, wall_ms: int, sessions: int) -> Line:
    if total_ms <= 0:
        return said(f"You spent no time in Theater {when(period)}.")
    head = f"You spent {duration(total_ms)} in Theater"
    if wall is not None and sessions >= SHARE_FLOOR and 2 * wall_ms > total_ms:
        return said(f"{head}, mostly on your Saved Layout '", named(wall), "'.")
    return said(f"{head}.")


def came_back(files: int) -> Line | None:
    if files <= 0:
        return None
    return said(f"{counted(files, 'file', 'files')} you came back to three times or more.")


def three_times_or_more() -> Line:
    return said("Each opened three times or more.")


def photo_sets(looked_through: int) -> Line | None:
    if looked_through <= 0:
        return None
    return said(f"You looked through {counted(looked_through, 'Photo Set', 'Photo Sets')}.")


def songs(heard: int) -> Line | None:
    if heard <= 0:
        return None
    return said(f"You viewed files with {counted(heard, 'Song', 'Songs')}.")


def opened(period: Period, pickups: int) -> Line | None:
    if pickups <= 0:
        return None
    return said(f"You opened Sift {once(pickups)} {when(period)}.")


def opened_first(pickups: int, person: Named, times: int) -> Line | None:
    if pickups < SHARE_FLOOR or times < 2 or times > pickups:
        return None
    lead = "Every time" if times == pickups else f"{count(times)} of those times"
    return said(f"{lead}, the first thing you opened was ", named(person), ".")


@dataclass(frozen=True, slots=True)
class Moment:
    day: date
    minute: int

    def clock(self, hours: Clock) -> str:
        return clock(self.minute, hours)

    def on(self) -> date:
        return self.day + timedelta(days=self.minute // (24 * 60))


def _on(period: Period, moment: Moment, *, always: bool) -> str:
    day = moment.on()
    if period.span == "day" and not always:
        return ""
    if period.span in ("day", "week"):
        return f" on {WEEKDAYS[day.weekday()]}"
    return f" on {_day_words(day, period.today)}"


def earliest_and_latest(period: Period, earliest: Moment, latest: Moment, hours: Clock) -> Line:
    late_day = latest.minute >= 24 * 60
    return said(
        f"Your earliest start was {earliest.clock(hours)}{_on(period, earliest, always=False)},"
        f" and your latest finish was {latest.clock(hours)}{_on(period, latest, always=late_day)}."
    )


def on_the_day(period: Period, moment: Moment) -> Line | None:
    words = _on(period, moment, always=moment.minute >= 24 * 60).strip()
    if not words:
        return None
    return said(f"{words[:1].upper()}{words[1:]}.")


def busiest_weekday(period: Period, weekday: int, ms: int, total_ms: int) -> Line | None:
    if period.span == "day" or ms <= 0 or total_ms <= 0:
        return None
    day = WEEKDAYS[weekday] if period.span == "week" else f"{WEEKDAYS[weekday]}s"
    return said(f"You viewed the most on {day}: {duration(ms)}.")


def opinions(rated: int, starred: int) -> Line | None:
    if rated <= 0 and starred <= 0:
        return None
    if rated <= 0:
        return said(f"You added {counted(starred, 'file', 'files')} to your favorites.")
    if starred <= 0:
        return said(f"You rated {counted(rated, 'file', 'files')}.")
    return said(
        f"You rated {counted(rated, 'file', 'files')} and added {count(starred)} to your favorites."
    )


def o_count(period: Period, presses: int) -> Line | None:
    if presses <= 0:
        return None
    return said(f"You pressed O {once(presses)} {when(period)}.")


def organized(period: Period, decisions: int) -> Line | None:
    if decisions <= 0:
        return None
    return said(
        f"You answered {counted(decisions, 'question', 'questions')} on Organize {when(period)}."
    )


def named_and_filed(faces_named: int, files_filed: int) -> Line | None:
    parts = []
    if faces_named > 0:
        parts.append(f"named {counted(faces_named, 'face', 'faces')}")
    if files_filed > 0:
        parts.append(f"organized {counted(files_filed, 'file', 'files')}")
    if not parts:
        return None
    return said(f"You {and_then(parts)}.")


def arrived(period: Period, added: int, one: Named | None = None) -> Line:
    if added <= 0:
        return said(f"No files were imported {when(period)}.")
    if added == 1 and one is not None:
        return said(named(one), f" was imported {when(period)}.")
    were = "was" if added == 1 else "were"
    return said(f"{counted(added, 'file', 'files')} {were} imported {when(period)}.")


def most_from(site: Named, files: int) -> Line | None:
    if files <= 0:
        return None
    return said(
        "Most of the imported files came from ",
        named(site),
        f": {counted(files, 'file', 'files')}.",
    )


def deleted(removed: int) -> Line | None:
    if removed <= 0:
        return None
    were = "was" if removed == 1 else "were"
    return said(f"{counted(removed, 'file', 'files')} {were} deleted.")


def worked(period: Period, total_ms: int) -> Line:
    if total_ms <= 0:
        return said(f"Sift spent no time on tasks {when(period)}.")
    return said(f"Sift worked on tasks for {duration(total_ms)} {when(period)}.")


def found_and_fingerprinted(faces_found: int, fingerprints: int) -> Line | None:
    parts = []
    if faces_found > 0:
        parts.append(f"found {counted(faces_found, 'face', 'faces')}")
    if fingerprints > 0:
        parts.append(f"fingerprinted {counted(fingerprints, 'file', 'files')}")
    if not parts:
        return None
    return said(f"Sift {and_then(parts)}.")


def still_counting() -> Line:
    return said("Sift is still calculating some earlier days.")


def some_hidden(period: Period) -> Line:
    return said(
        f"Some of {named_period(period)} is hidden. Unlock Hidden to include the hidden files."
    )


def statements_of(lines: Sequence[Line | None]) -> list[Line]:
    return [line for line in lines if line]
