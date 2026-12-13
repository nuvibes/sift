# SPDX-License-Identifier: AGPL-3.0-or-later
"""The three dials the duplicate queue is read at: how close, how far apart in length, which to keep."""

from __future__ import annotations

from dataclasses import dataclass

from sift.kernel.seams import SettingsSeam
from sift.slices.dedup.grouping import Rule
from sift.slices.dedup.matcher import (
    DEFAULT_ACCURACY,
    DEFAULT_MAX_DURATION_GAP_MS,
    LEVELS,
    Accuracy,
)

#: The keys the three dials are stored under, as strings: the registering package imports this one.
LEVEL_KEY = "dedup.level"
MAX_DURATION_GAP_KEY = "dedup.max_duration_gap_seconds"
KEEP_KEY = "dedup.keep"

#: Which waiting pairs the dials show: the one rule spliced into the page, the whole read, the count
#: and the change list, with the dials bound from `_filter_params`. The threshold is per method,
#: since each measures on its own scale. An unknown duration gap shows the pair rather than hiding
#: it.
_DIALS_SHOW = """distance <= CASE method
         WHEN 'phash'       THEN :phash
         WHEN 'video_phash' THEN :video_phash
         WHEN 'videohash'   THEN :videohash
         ELSE 0
       END
   AND (duration_gap_ms IS NULL OR :gap IS NULL OR duration_gap_ms <= :gap)"""

#: Which file a rule keeps by default: resolution best survives a re-encode.
DEFAULT_RULE: Rule = "higher_res"

#: The five, in the order the screen offers them.
RULES: tuple[Rule, ...] = ("higher_res", "larger", "smaller", "newer", "older")

#: What each is called on screen, beside the values so the two cannot drift.
RULE_LABELS: tuple[str, ...] = (
    "Higher resolution",
    "Larger file",
    "Smaller file",
    "Newer",
    "Older",
)


def level_from(stored: object) -> Accuracy:
    """The stored closeness, or the default where it is missing or unregistered."""
    try:
        return Accuracy(str(stored))
    except ValueError:
        return DEFAULT_ACCURACY


def duration_gap_from(stored: object) -> int | None:
    """The stored length rule as milliseconds, where zero means do not compare lengths at all."""
    try:
        seconds = int(str(stored))
    except (TypeError, ValueError):
        return DEFAULT_MAX_DURATION_GAP_MS
    return seconds * 1000 if seconds > 0 else None


def rule_from(stored: object) -> Rule:
    """The stored keeper rule, or the default where it is missing or unregistered."""
    return stored if stored in RULES else DEFAULT_RULE


@dataclass(frozen=True, slots=True)
class Dials:
    """Everything the queue is read at, and the key the kept groups are kept under."""

    level: Accuracy
    max_duration_gap_ms: int | None
    rule: Rule


async def read_dials(settings: SettingsSeam) -> Dials:
    """All three controls, read fresh, in the one place that turns stored words into numbers."""
    return Dials(
        level=level_from(await settings.get_app(LEVEL_KEY)),
        max_duration_gap_ms=duration_gap_from(await settings.get_app(MAX_DURATION_GAP_KEY)),
        rule=rule_from(await settings.get_app(KEEP_KEY)),
    )


async def bound_rule(settings: SettingsSeam) -> dict[str, object]:
    """The dials in force as bound values, for a reader outside this slice, so no second copy exists."""
    dials = await read_dials(settings)
    return _filter_params(dials.level, dials.max_duration_gap_ms)


def _filter_params(level: Accuracy, max_duration_gap_ms: int | None) -> dict[str, object]:
    """The two dials, as the bound values the queue statements read, built in one place."""
    return {
        "phash": LEVELS["phash"][level],
        "video_phash": LEVELS["video_phash"][level],
        "videohash": LEVELS["videohash"][level],
        "gap": max_duration_gap_ms,
    }
