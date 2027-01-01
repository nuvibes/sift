# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum


class Stays(StrEnum):
    KEPT = "kept"
    NOT_A_CANDIDATE = "not_a_candidate"
    STORAGE_UNKNOWN = "storage_unknown"
    READ_ONLY = "read_only"
    SHARED_DIFFERENTLY = "shared_differently"
    PHOTO_SET = "photo_set"


LEFT: frozenset[Stays] = frozenset(
    {Stays.STORAGE_UNKNOWN, Stays.READ_ONLY, Stays.SHARED_DIFFERENTLY, Stays.PHOTO_SET}
)


@dataclass(frozen=True, slots=True)
class CopyFacts:
    location_id: str
    root_id: str
    rel_path: str
    first_seen_at: int
    present: bool
    in_archive: bool
    storage: str | None
    read_only: bool
    sharing: str
    folder_id: str | None = None
    anchors_a_set: bool = False
    changed_at: int | None = None

    @property
    def order(self) -> tuple[int, bool, int, str, str]:
        return (
            self.first_seen_at,
            self.changed_at is None,
            self.changed_at or 0,
            self.root_id,
            self.rel_path,
        )


@dataclass(frozen=True, slots=True)
class Going:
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
    ordered = sorted(copies, key=lambda one: one.order)
    stays: dict[str, Stays] = {}
    keepers: dict[str, CopyFacts] = {}
    for copy in ordered:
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
    if copy.location_id == kept.location_id:
        return Stays.KEPT
    if copy.read_only:
        return Stays.READ_ONLY
    if copy.sharing != kept.sharing:
        return Stays.SHARED_DIFFERENTLY
    if copy.anchors_a_set and copy.folder_id != kept.folder_id:
        return Stays.PHOTO_SET
    return None
