# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
import zlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from fractions import Fraction
from statistics import median
from typing import TYPE_CHECKING

from sift.kernel.access.sentences import Line, Piece, capitalized, said
from sift.slices.insights import statements
from sift.slices.insights.recaps_models import Recipe
from sift.slices.insights.recaps_periods import USUAL, Period, PeriodKind, _parts, source
from sift.slices.insights.recaps_voice_lines import FIRST, HOLDS_SO_FAR, LINES, Phrasing
from sift.slices.insights.statements import Named

if TYPE_CHECKING:
    from sift.slices.insights.recaps_cards import Said

Slot = str | Piece | Line

_MINUTE = 60_000
_HOUR = 60 * _MINUTE
_FILM = 90 * _MINUTE

NAME_FITS = 24

USUAL_WEEKS = 4

USUAL_FEWEST = 2


@dataclass(frozen=True, slots=True)
class Voice:
    headline: Line
    context: Line
    phrasing: str


@dataclass(frozen=True, slots=True)
class Facts:
    slots: Mapping[str, Slot]
    stories: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class Card:
    kind: str
    words: Said
    figures: Mapping[str, int]
    recipe: Recipe
    period: Period
    today: date

    def get(self, metric: str, key: str = "", *, before: bool = False) -> int:
        return self.figures.get(source(metric, key, before=before), 0)

    def has(self, metric: str, key: str = "", *, before: bool = False) -> bool:
        return source(metric, key, before=before) in self.recipe.sources

    @property
    def said_on(self) -> statements.Period:
        return self.period.said_on(self.today)

    @property
    def is_day(self) -> bool:
        return self.period.kind is PeriodKind.DAY


def _nearest(value: int, unit: int) -> int:
    return (2 * max(value, 0) + unit) // (2 * unit)


def spoken(ms: int) -> str:
    if ms < _MINUTE:
        return "under a minute"
    minutes = _nearest(ms, _MINUTE)
    if minutes < 60:
        return statements.counted(minutes, "minute", "minutes")
    if minutes < 75:
        return "an hour"
    if minutes < 105:
        return "an hour and a half"
    return statements.counted(max(_nearest(ms, _HOUR), 2), "hour", "hours")


_FILMS = {1: "half a film", 2: "a film", 3: "a film and a half", 4: "two films"}


def spoken_short(ms: int) -> str:
    minutes = _nearest(ms, _MINUTE)
    if minutes < 120:
        return spoken(ms) if minutes < 60 else f"{minutes} minutes"
    return spoken(ms)


def films(ms: int) -> str | None:
    halves = _nearest(ms, _FILM // 2)
    if halves < 1:
        return None
    return _FILMS.get(halves) or f"{statements.count(_nearest(ms, _FILM))} films"


_SHARES = (
    (Fraction(1, 10), "a tenth"),
    (Fraction(1, 5), "a fifth"),
    (Fraction(1, 4), "a quarter"),
    (Fraction(1, 3), "a third"),
    (Fraction(1, 2), "half"),
    (Fraction(2, 3), "two thirds"),
    (Fraction(3, 4), "three quarters"),
    (Fraction(9, 10), "nearly all"),
)


def share(part: int, whole: int) -> str | None:
    if whole <= 0 or part <= 0 or Fraction(part, whole) < Fraction(1, 20):
        return None
    exact = min(Fraction(part, whole), Fraction(1))
    return min(_SHARES, key=lambda one: abs(one[0] - exact))[1]


_TIMES = {2: "twice", 3: "three times", 4: "four times", 5: "five times"}


def times(big: int, small: int) -> str | None:
    if small <= 0 or big < 2 * small:
        return None
    whole = _nearest(big, small)
    words = _TIMES.get(whole, f"{statements.count(whole)} times")
    return words if whole * small == big else f"about {words}"


def hour_said(hour: int, hours: statements.Clock) -> str:
    if hours == "24":
        return f"{hour:02d}:00"
    return {0: "midnight", 12: "noon"}.get(hour, statements.hour_mark(hour, hours))


def hour_bare(hour: int, hours: statements.Clock) -> str:
    return f"{hour:02d}:00" if hours == "24" else str(hour % 12 or 12)


def part_of_day(hour: int) -> str:
    if 5 <= hour < 12:
        return "morning"
    if 12 <= hour < 17:
        return "afternoon"
    return "evening" if hour >= 17 else "night"


def per_day(value: int, period: Period, today: date) -> str | None:
    days = (min(period.last, today) - period.first).days + 1
    return statements.count(_nearest(value, days)) if days > 1 and value >= days else None


def fits(name: str) -> bool:
    words = re.split(r"[\s_.-]+", name)
    return (
        0 < len(name) <= NAME_FITS
        and not re.search(r"[0-9a-fA-F]{6}|\d{4}|\.\w{2,4}$", name)
        and not any(len(re.findall(r"[a-z][A-Z]", word)) > 1 for word in words)
    )


def stem(name: str) -> str:
    head, dot, _ = name.rpartition(".")
    return head if dot and head else name


def period_slots(card: Card) -> dict[str, Slot]:
    period, said_on = card.period, card.said_on
    weekday = statements.WEEKDAYS[period.first.weekday()]
    title = {PeriodKind.DAY: weekday, PeriodKind.WEEK: "week"}.get(
        period.kind, statements.named_period(said_on)
    )
    before = short_period(period.previous(), card.today, "before")
    return {
        "title": title,
        "noun": "year" if period.kind is PeriodKind.YEAR else title,
        "unit": period.kind.value,
        "when": short_period(period, card.today, "when"),
        "span": statements.named_period(said_on),
        "weekday": weekday,
        "than": f"your usual {weekday}" if card.is_day else before,
        "next": {
            PeriodKind.DAY: "tomorrow",
            PeriodKind.WEEK: "next week",
            PeriodKind.MONTH: "next month",
        }.get(period.kind, "next year"),
    }


_THAT = {
    "when": {PeriodKind.DAY: "that day", PeriodKind.WEEK: "that week"},
    "before": {PeriodKind.DAY: "the day before", PeriodKind.WEEK: "the week before"},
}


def short_period(period: Period, today: date, role: str) -> str:
    said_on = period.said_on(today)
    words = statements.when(said_on) if role == "when" else statements.named_period(said_on)
    return words if len(words.split()) <= 2 else _THAT[role].get(period.kind, words)


def usual(card: Card, metric: str, key: str = "") -> int | None:
    if not card.is_day:
        return card.get(metric, key, before=True) if card.has(metric, key, before=True) else None
    days = [
        card.figures.get(name, 0)
        for name in card.recipe.sources
        if (parts := _parts(name))[0] == USUAL
        and parts[1] == metric
        and parts[2].rpartition("@")[0] == key
        and "@" in parts[2]
    ]
    return int(median(days)) if len(days) >= USUAL_FEWEST else None


def named_of(card: Card, kind: str) -> Named | None:
    one = next((one for one in card.recipe.named if one.kind == kind), None)
    return None if one is None else Named(kind, one.id, one.name)


def name_slots(prefix: str, one: Named) -> dict[str, Slot]:
    piece = statements.named(one)
    return {prefix: piece, f"{prefix}_head": piece} if fits(one.name) else {prefix: piece}


def compared_stories(now: int, then: int | None, stem: str = "") -> set[str]:
    if then is None or then <= 0:
        return set()
    if now >= 2 * then:
        story = "big"
    elif 5 * now >= 6 * then:
        story = "up"
    elif 5 * now >= 4 * then:
        story = "usual"
    elif 2 * now >= then:
        story = "easy"
    else:
        story = "quiet"
    return {stem + story}


_SLOT = re.compile(r"\{(\w+)\}")


def slots_of(template: str) -> set[str]:
    return set(_SLOT.findall(template))


def render(template: str, slots: Mapping[str, Slot]) -> Line:
    parts: list[Slot] = []
    for at, run in enumerate(_SLOT.split(template)):
        value = slots[run] if at % 2 else run
        opens = not parts or (isinstance(parts[-1], str) and parts[-1].rstrip().endswith("."))
        if isinstance(value, str) and value and opens:
            value = value[:1].upper() + value[1:]
        parts.append(value)
    return capitalized(said(*parts))


def choose(kind: str, facts: Facts, period: Period, *, so_far: bool = False) -> Phrasing | None:
    held = HOLDS_SO_FAR.get(kind, frozenset()) if so_far else None
    fitting = [
        one
        for one in LINES[kind]
        if (not one.story or one.story in facts.stories)
        and (held is None or one.story in held)
        and slots_of(one.headline + one.context) <= set(facts.slots)
    ]
    told = [one for one in fitting if one.story] or fitting
    first = FIRST.get(kind, frozenset())
    told = [one for one in told if one.story in first] or told
    if not told:
        return None
    return told[zlib.crc32(f"{period.key}|{kind}".encode()) % len(told)]


def spoken_by(
    kind: str, facts: Facts | None, period: Period, *, so_far: bool = False
) -> Voice | None:
    if facts is None:
        return None
    chosen = choose(kind, facts, period, so_far=so_far)
    if chosen is None:
        return None
    return Voice(
        render(chosen.headline, facts.slots), render(chosen.context, facts.slots), chosen.id
    )


def every_phrasing() -> Sequence[tuple[str, Phrasing]]:
    return [(kind, one) for kind, lines in LINES.items() for one in lines]
