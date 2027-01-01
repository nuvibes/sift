# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from sift.kernel.long_paths import listed, system_path
from sift.kernel.when import day_of
from sift.slices.backup.naming import is_backup_filename, is_saved_by_hand, moment_in_name
from sift.slices.backup.retention import Dated, Reason, Tiers, verdicts


@dataclass(frozen=True, slots=True)
class KeptBackup:
    name: str
    taken_at: float
    size_bytes: int
    by_hand: bool = False


@dataclass(frozen=True, slots=True)
class Keeping:
    folder: str
    readable: bool
    kept: tuple[tuple[KeptBackup, Reason], ...]
    going: tuple[KeptBackup, ...]

    @property
    def going_bytes(self) -> int:
        return sum(one.size_bytes for one in self.going)


def dated_in(folder: Path, library: str) -> list[KeptBackup]:
    try:
        entries = [one for one, _entry in listed(folder)]
    except FileNotFoundError:
        return []
    found: list[KeptBackup] = []
    for entry in entries:
        by_hand = is_saved_by_hand(entry.name, library=library)
        if not by_hand and not is_backup_filename(entry.name, library=library):
            continue
        taken = moment_in_name(entry.name)
        try:
            if taken is None or not os.path.isfile(system_path(entry)):
                continue
            size = os.stat(system_path(entry)).st_size
        except FileNotFoundError:
            continue
        found.append(KeptBackup(entry.name, taken, size, by_hand))
    return found


def keeping_of(folder: str, listed: Sequence[KeptBackup], tiers: Tiers) -> Keeping:
    by_name = {one.name: one for one in listed}
    found = verdicts([Dated(one.name, one.taken_at, one.by_hand) for one in listed], tiers, day_of)
    return Keeping(
        folder=folder,
        readable=True,
        kept=tuple(
            (by_name[one.backup.name], one.reason) for one in found if one.reason is not None
        ),
        going=tuple(by_name[one.backup.name] for one in found if one.reason is None),
    )
