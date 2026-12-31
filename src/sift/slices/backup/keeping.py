# SPDX-License-Identifier: AGPL-3.0-or-later
"""The backup folder read for the rule in `retention`: this library's backups, their moments and
sizes, and what a set of figures keeps and deletes among them.

A backup's moment is the one its name carries, never the file's time, which a copy to another
drive can change.
"""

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
    """One of this library's backups in the folder."""

    name: str
    taken_at: float
    size_bytes: int
    by_hand: bool = False


@dataclass(frozen=True, slots=True)
class Keeping:
    """What a set of figures keeps, newest first with its reason, and what it deletes. Nothing goes
    where the folder could not be read whole (`readable` false)."""

    folder: str
    readable: bool
    kept: tuple[tuple[KeptBackup, Reason], ...]
    going: tuple[KeptBackup, ...]

    @property
    def going_bytes(self) -> int:
        return sum(one.size_bytes for one in self.going)


def dated_in(folder: Path, library: str) -> list[KeptBackup]:
    """This library's backups in `folder`, automatic and saved by hand. Blocking. An absent folder
    holds none; any other failure to read it raises, so nothing is decided on half a listing."""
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
    """The rule over a listing: the one function the preview, the press and the schedule share."""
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
