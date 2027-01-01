# SPDX-License-Identifier: AGPL-3.0-or-later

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

LEVEL_KEY = "dedup.level"
MAX_DURATION_GAP_KEY = "dedup.max_duration_gap_seconds"
KEEP_KEY = "dedup.keep"

_DIALS_SHOW = """distance <= CASE method
         WHEN 'phash'       THEN :phash
         WHEN 'video_phash' THEN :video_phash
         WHEN 'videohash'   THEN :videohash
         ELSE 0
       END
   AND (duration_gap_ms IS NULL OR :gap IS NULL OR duration_gap_ms <= :gap)"""

DEFAULT_RULE: Rule = "higher_res"

RULES: tuple[Rule, ...] = ("higher_res", "larger", "smaller", "newer", "older")

RULE_LABELS: tuple[str, ...] = (
    "Higher resolution",
    "Larger file",
    "Smaller file",
    "Newer",
    "Older",
)


def level_from(stored: object) -> Accuracy:
    try:
        return Accuracy(str(stored))
    except ValueError:
        return DEFAULT_ACCURACY


def duration_gap_from(stored: object) -> int | None:
    try:
        seconds = int(str(stored))
    except (TypeError, ValueError):
        return DEFAULT_MAX_DURATION_GAP_MS
    return seconds * 1000 if seconds > 0 else None


def rule_from(stored: object) -> Rule:
    return stored if stored in RULES else DEFAULT_RULE


@dataclass(frozen=True, slots=True)
class Dials:
    level: Accuracy
    max_duration_gap_ms: int | None
    rule: Rule


async def read_dials(settings: SettingsSeam) -> Dials:
    return Dials(
        level=level_from(await settings.get_app(LEVEL_KEY)),
        max_duration_gap_ms=duration_gap_from(await settings.get_app(MAX_DURATION_GAP_KEY)),
        rule=rule_from(await settings.get_app(KEEP_KEY)),
    )


async def bound_rule(settings: SettingsSeam) -> dict[str, object]:
    dials = await read_dials(settings)
    return _filter_params(dials.level, dials.max_duration_gap_ms)


def _filter_params(level: Accuracy, max_duration_gap_ms: int | None) -> dict[str, object]:
    return {
        "phash": LEVELS["phash"][level],
        "video_phash": LEVELS["video_phash"][level],
        "videohash": LEVELS["videohash"][level],
        "gap": max_duration_gap_ms,
    }
