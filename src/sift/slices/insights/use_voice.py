# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the four cards about using Sift say: a headline and a context line, each chosen by the
first rule its figures meet, in the order written here. Every rule is named, so a test can hold
each one to its figures.

A length is only ever said of time that was recorded: a visit with no page in front and no file
open is not counted at all (`session_ms:session` files no zero).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from statistics import median

from sift.slices.insights import statements
from sift.slices.insights.recaps_voice import share, spoken

_MINUTE = 60_000

#: A usual visit at least this long is a long stay; one this short or shorter is in and out.
SETTLED_MS = 30 * _MINUTE
QUICK_MS = 5 * _MINUTE

#: A day is the busy one with this many visits at least, and twice the usual day's.
BUSY_AT_LEAST = 3

#: Past this many days a day is said by its date rather than its weekday.
WEEKDAYS_UP_TO = 7

#: Each kind of device as a line names it, and as a figure's label (Settings > Profile's words).
DEVICE_PHRASES: Mapping[str, str] = {
    "app": "the Sift app",
    "computer": "a computer",
    "phone": "your phone",
    "tablet": "your tablet",
    "remote": "the Remote",
}
DEVICE_LABELS: Mapping[str, str] = {
    "app": "Sift app",
    "computer": "Computer",
    "phone": "Phone",
    "tablet": "Tablet",
    "remote": "Remote",
}


@dataclass(frozen=True, slots=True)
class Voiced:
    """A card's two lines, and the rule that chose them."""

    rule: str
    headline: str
    context: str


def capitalized(words: str) -> str:
    return words[:1].upper() + words[1:]


def _top(values: Mapping[str, int]) -> list[tuple[str, int]]:
    return sorted(((name, value) for name, value in values.items() if value > 0),
                  key=lambda one: (-one[1], one[0]))  # fmt: skip


def _day_said(day: date, span_days: int) -> str:
    return day.strftime("%A") if span_days <= WEEKDAYS_UP_TO else f"{day:%B} {day.day}"


def visits(lengths: Sequence[int], per_day: Mapping[date, int], span_days: int) -> Voiced | None:
    """Visits to Sift and their lengths; None for none."""
    if not lengths:
        return None
    if len(lengths) == 1:
        return Voiced("one", "One session", f"You spent {spoken(lengths[0])} in Sift.")
    usual = int(median(lengths))
    if usual >= SETTLED_MS:
        return Voiced(
            "long_stays",
            "You stay a while",
            (
                f"You usually stay for {spoken(usual)}. Your longest session was "
                f"{spoken(max(lengths))}."
            ),
        )
    if len(lengths) >= 3 and usual <= QUICK_MS:
        return Voiced("quick", "In and out", f"You usually stay for {spoken(usual)}.")
    days = [(day, count) for day, count in per_day.items() if count > 0]
    if len(days) >= 2:
        busiest, most = max(days, key=lambda one: (one[1], one[0]))
        typical = int(median(count for _, count in days))
        if most >= BUSY_AT_LEAST and most >= 2 * typical:
            return Voiced(
                "busiest",
                f"{_day_said(busiest, span_days)} was your busiest day",
                f"You had {statements.counted(most, 'session', 'sessions')} that day, and usually "
                f"{statements.count(typical)}.",
            )
        return Voiced(
            "steady",
            "You keep coming back",
            f"You had {statements.counted(len(lengths), 'session', 'sessions')} in "
            f"{statements.counted(len(days), 'day', 'days')}, about {spoken(usual)} each.",
        )
    return Voiced(
        "one_day",
        "All in one day",
        (
            f"You had {statements.counted(len(lengths), 'session', 'sessions')} for a "
            f"total of {spoken(sum(lengths))}."
        ),
    )


def opened_from(views: Mapping[str, int]) -> Voiced | None:
    """Where files were opened from, by screen name; None for no view."""
    ranked = _top(views)
    if not ranked:
        return None
    total = sum(value for _, value in ranked)
    top, most = ranked[0]
    if total == 1:
        return Voiced("one", f"From {top}", "You opened one file from this screen.")
    part = share(most, total)
    if 2 * most >= total and part is not None:
        return Voiced(
            "home",
            f"{top} is where you start",
            f"{capitalized(part)} of your views started from this screen.",
        )
    if len(ranked) >= 4 and 3 * most < total:
        return Voiced(
            "all_over",
            "All over your library",
            f"You opened files from {statements.count(len(ranked))} screens, and most from {top}.",
        )
    return Voiced(
        "mostly",
        f"Mostly from {top}",
        f"{statements.count(most)} of your {statements.counted(total, 'view', 'views')} started "
        "from this screen.",
    )


def devices(time_on: Mapping[str, int]) -> Voiced | None:
    """Time in Sift by the kind of device; None for no time."""
    ranked = _top({kind: ms for kind, ms in time_on.items() if kind in DEVICE_PHRASES})
    if not ranked:
        return None
    total = sum(value for _, value in ranked)
    most, phrase = ranked[0][1], DEVICE_PHRASES[ranked[0][0]]
    if len(ranked) == 1:
        return Voiced(
            "only",
            f"All on {phrase}",
            f"You spent {spoken(total)} in Sift on one kind of device.",
        )
    if 4 * most >= 3 * total:
        part = share(most, total) or "most"
        return Voiced(
            "mostly",
            f"Mostly on {phrase}",
            f"{capitalized(part)} of your time in Sift was on this kind of device.",
        )
    second, next_most = ranked[1]
    return Voiced(
        "split",
        "Split between devices",
        f"You spent {spoken(most)} on {phrase} and {spoken(next_most)} on "
        f"{DEVICE_PHRASES[second]}.",
    )


def screens(time_on: Mapping[str, int]) -> Voiced | None:
    """Time each screen was in front, by screen name; None for none."""
    ranked = _top(time_on)
    if not ranked:
        return None
    total = sum(value for _, value in ranked)
    top, most = ranked[0]
    if len(ranked) == 1:
        return Voiced("only", f"All on {top}", f"You spent {spoken(most)} on {top}.")
    part = share(most, total)
    if 2 * most >= total and part is not None:
        return Voiced("home", f"Mostly {top}", f"{capitalized(part)} of your time was on {top}.")
    second, next_most = ranked[1]
    if 10 * next_most >= 9 * most:
        return Voiced(
            "even", f"{top} and {second}, neck and neck", f"You spent about {spoken(most)} on each."
        )
    return Voiced(
        "most",
        f"Most of your time on {top}",
        f"You spent {spoken(most)} on {top} and {spoken(next_most)} on {second}.",
    )
