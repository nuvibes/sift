# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum

from sift.kernel.records import FoundRecord
from sift.slices.stash_boxes.adapter import (
    EXACT as EXACT,
)
from sift.slices.stash_boxes.adapter import (
    LONE,
)


class Grade(StrEnum):
    CERTAIN = "certain"
    LIKELY = "likely"
    UNSURE = "unsure"


SHORT_MS = 60_000

TIGHT_MS = 5_000


def grade_of(record: FoundRecord, *, length_ms: int | None, tolerance_ms: int) -> Grade:
    if record.confidence >= EXACT:
        return Grade.CERTAIN
    theirs = record.fields.get("duration_ms")
    if length_ms is None or not isinstance(theirs, (int, float)) or theirs <= 0:
        return Grade.UNSURE
    apart = abs(int(theirs) - length_ms)
    if apart > tolerance_ms or length_ms < SHORT_MS:
        return Grade.UNSURE
    return Grade.LIKELY


def grade_unproven(record: FoundRecord, *, length_ms: int | None, tolerance_ms: int) -> Grade:
    theirs = record.fields.get("duration_ms")
    if (
        record.confidence >= EXACT
        and length_ms is not None
        and length_ms >= SHORT_MS
        and isinstance(theirs, (int, float))
        and theirs > 0
        and abs(int(theirs) - length_ms) <= min(tolerance_ms, TIGHT_MS)
    ):
        return Grade.CERTAIN
    return grade_of(
        replace(record, confidence=min(record.confidence, LONE)),
        length_ms=length_ms,
        tolerance_ms=tolerance_ms,
    )


@dataclass(frozen=True, slots=True)
class Match:
    asset_id: str
    box_id: str
    box_name: str
    remote_id: str
    record: FoundRecord
    grade: Grade
    state: str
    found_at: int
    decided_at: int | None = None
