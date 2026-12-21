# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which copies of one file may be removed by themselves: a rule with no reads of its own.

On each storage the copy Sift saw first stays, ties going to the lower path, and every other present
copy there may go. A copy alone on its storage is a backup, not waste, so it always stays. A missing
copy or a picture inside a ZIP file never goes and never stands in for one that does. The I/O layer
says what it knows about each copy; anything it could not tell keeps the copy.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum


class Stays(StrEnum):
    """Why a copy stays. The first two are not waste at all; the rest are counted as left."""

    KEPT = "kept"
    NOT_A_CANDIDATE = "not_a_candidate"
    STORAGE_UNKNOWN = "storage_unknown"
    READ_ONLY = "read_only"
    SHARED_DIFFERENTLY = "shared_differently"
    PHOTO_SET = "photo_set"


#: The reasons a copy that would otherwise have gone is counted as left.
LEFT: frozenset[Stays] = frozenset(
    {Stays.STORAGE_UNKNOWN, Stays.READ_ONLY, Stays.SHARED_DIFFERENTLY, Stays.PHOTO_SET}
)


@dataclass(frozen=True, slots=True)
class CopyFacts:
    """One copy of a file, as the I/O layer found it."""

    location_id: str
    root_id: str
    rel_path: str
    first_seen_at: int
    present: bool
    in_archive: bool
    #: The storage's key, or None where the system could not say which storage it is.
    storage: str | None
    read_only: bool
    #: Who may see the copy's folder, as one comparable value; equal means removing changes nothing.
    sharing: str
    folder_id: str | None = None
    #: The folder a Photo Set holding this file was made from is this copy's folder.
    anchors_a_set: bool = False
    #: When the file itself last changed, in seconds; None where nobody read it.
    changed_at: int | None = None

    @property
    def order(self) -> tuple[int, bool, int, str, str]:
        """Oldest first. One scan sees a folder's copies in the same second: those go by the
        file's own time, then by their place, so the choice repeats."""
        return (
            self.first_seen_at,
            self.changed_at is None,
            self.changed_at or 0,
            self.root_id,
            self.rel_path,
        )


@dataclass(frozen=True, slots=True)
class Going:
    """A copy that may go, and the copy on its storage that stays in its place."""

    copy: CopyFacts
    kept: CopyFacts


@dataclass(frozen=True, slots=True)
class Plan:
    going: tuple[Going, ...]
    stays: dict[str, Stays]

    @property
    def left(self) -> int:
        return sum(1 for why in self.stays.values() if why in LEFT)


def plan_removals(copies: Sequence[CopyFacts], *, only: frozenset[str] | None = None) -> Plan:
    """Which of one file's copies may go, and why each other one stays. `only` narrows what may go
    to these copies, for copies found since the last pass; the rest are judged but never go."""
    ordered = sorted(copies, key=lambda one: one.order)
    stays: dict[str, Stays] = {}
    keepers: dict[str, CopyFacts] = {}
    for copy in ordered:
        # Only a copy that is there, a file of its own, on a known disk can stand in for another.
        if copy.present and not copy.in_archive and copy.storage is not None:
            keepers.setdefault(copy.storage, copy)
            continue
        unknown = copy.present and not copy.in_archive
        stays[copy.location_id] = Stays.STORAGE_UNKNOWN if unknown else Stays.NOT_A_CANDIDATE
    going: list[Going] = []
    for copy in ordered:
        if copy.location_id in stays or copy.storage is None:
            continue
        kept = keepers[copy.storage]
        why = _why_it_stays(copy, kept)
        if why is None and only is not None and copy.location_id not in only:
            why = Stays.NOT_A_CANDIDATE
        if why is not None:
            stays[copy.location_id] = why
            continue
        going.append(Going(copy=copy, kept=kept))
    return Plan(going=tuple(going), stays=stays)


def _why_it_stays(copy: CopyFacts, kept: CopyFacts) -> Stays | None:
    """None where `copy` may go in favour of `kept`, the older copy on the same storage."""
    if copy.location_id == kept.location_id:
        return Stays.KEPT
    if copy.read_only:
        return Stays.READ_ONLY
    if copy.sharing != kept.sharing:
        return Stays.SHARED_DIFFERENTLY
    if copy.anchors_a_set and copy.folder_id != kept.folder_id:
        return Stays.PHOTO_SET
    return None
