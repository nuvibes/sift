# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from sift.slices.suggestions.naming_words import fold

NEAR_MISS_EDITS = 2


MIN_NEAR_MISS = 4


def _edits(one: str, other: str) -> int:
    over = NEAR_MISS_EDITS + 1
    if abs(len(one) - len(other)) > NEAR_MISS_EDITS:
        return over
    previous = [min(column, over) for column in range(len(other) + 1)]
    for row, left in enumerate(one, start=1):
        low = max(1, row - NEAR_MISS_EDITS)
        high = min(len(other), row + NEAR_MISS_EDITS)
        current = [over] * (len(other) + 1)
        current[0] = min(row, over)
        for column in range(low, high + 1):
            current[column] = min(
                previous[column] + 1,
                current[column - 1] + 1,
                previous[column - 1] + (left != other[column - 1]),
                over,
            )
        if min(current) >= over:
            return over
        previous = current
    return previous[-1]


MIN_KNOWN_NAME = 4


@dataclass(frozen=True, slots=True)
class KnownName:
    person_id: str
    name: str
    folded: str

    @property
    def searchable(self) -> bool:
        return len(self.folded.replace(" ", "")) >= MIN_KNOWN_NAME


def fold_known(known: Iterable[tuple[str, str]]) -> tuple[KnownName, ...]:
    return tuple(
        KnownName(person_id=person_id, name=name, folded=fold(name)) for person_id, name in known
    )


def known_people_in(text: str, known: Sequence[KnownName]) -> list[tuple[str, str]]:
    haystack = f" {fold(text)} "
    if not haystack.strip():
        return []
    hits = [one for one in known if one.searchable and f" {one.folded} " in haystack]
    hits.sort(key=lambda one: (-len(one.folded), one.folded))
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    covered: list[str] = []
    for one in hits:
        if any(f" {one.folded} " in f" {longer} " for longer in covered):
            continue
        covered.append(one.folded)
        if one.person_id not in seen:
            seen.add(one.person_id)
            found.append((one.person_id, one.name))
    return found


def known_names_in(text: str, known: Sequence[KnownName]) -> list[str]:
    return [person_id for person_id, _ in known_people_in(text, known)]


def near_misses(name: str, existing: Iterable[tuple[str, str]] | Sequence[KnownName]) -> list[str]:
    wanted = fold(name)
    if len(wanted) < MIN_NEAR_MISS:
        return []
    known = [
        one if isinstance(one, KnownName) else KnownName(one[0], one[1], fold(one[1]))
        for one in existing
    ]
    found = []
    for one in known:
        folded = one.folded
        if len(folded) < MIN_NEAR_MISS or folded == wanted:
            continue
        if _edits(wanted, folded) <= NEAR_MISS_EDITS:
            found.append(one.person_id)
    return found
