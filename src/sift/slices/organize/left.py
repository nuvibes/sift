# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files a rule could not move, so none is copied and refused every few minutes for good.

A file refused the same way `TRIES` times in a row, with nothing about it changed between them, is
left where it is; one whose path would be too long is left the first time, as only a change can
help it. It is tried again once something about it changes (its own size or time, whatever is at
the place it goes to, or where that is), a day later, when somebody presses Move now, and after a
restart, since this is held in memory alone."""

from __future__ import annotations

import os
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from sift.kernel.lanes import StoppedAnswering
from sift.kernel.library_write import LibraryWriteRefused
from sift.kernel.long_paths import system_path
from sift.slices.organize.asking import ask
from sift.slices.organize.rules import Placed
from sift.slices.organize.transfer import TOO_LONG, Stayed

#: How many times in a row a file is refused the same way before it is left.
TRIES = 3

#: How long a file is left before it is tried again with nothing changed, in seconds: what stood in
#: its way can end without a mark on the file, as a program that had it open does.
LEFT_FOR = 24 * 60 * 60

#: A file's size and modified time, or None where nothing answers to the path.
_Facts = tuple[int, int] | None


@dataclass(frozen=True, slots=True)
class Trip:
    """One file of a rule and the two ends of its move, as paths of their library folders."""

    location_id: str
    asset_id: str
    rel_path: str
    to_rel_path: str


@dataclass(frozen=True, slots=True)
class _Refused:
    asset_id: str
    why: LibraryWriteRefused
    times: int
    at: int
    #: What the file, the place it goes to and the rule were when it was refused.
    marks: tuple[object, ...]

    @property
    def left(self) -> bool:
        return self.times >= TRIES


class LeftBehind:
    """What each rule was refused, by the rule and then the file."""

    def __init__(self) -> None:
        self._refused: dict[str, dict[str, _Refused]] = {}

    async def refused(
        self,
        placed: Placed,
        bases: tuple[Path, Path],
        trip: Trip,
        why: LibraryWriteRefused,
        *,
        now: int,
    ) -> None:
        """One more refusal. Nothing is kept while a disk will not say what is there."""
        marks = await _marks(placed, bases, [trip])
        if marks is None:
            return
        files = self._refused.setdefault(placed.rule.id, {})
        before = files.get(trip.location_id)
        times = TRIES if why.counted == TOO_LONG else 1
        if before is not None and (before.why.counted, before.marks) == (why.counted, marks[0]):
            times = max(times, before.times + 1)
        # Said again without the calls that led to it, which would keep the whole run in memory.
        told = LibraryWriteRefused(str(why), counted=why.counted, names=why.names)
        files[trip.location_id] = _Refused(trip.asset_id, told, times, now, marks[0])

    def moved(self, rule_id: str, location_id: str) -> None:
        self._refused.get(rule_id, {}).pop(location_id, None)

    def forget(self, rule_id: str) -> None:
        """Try every file of the rule again: somebody pressed Move now."""
        self._refused.pop(rule_id, None)

    def keep_only(self, rule_id: str, asset_ids: Collection[str]) -> None:
        """Drop the files no longer under the rule."""
        files = self._refused.get(rule_id, {})
        for gone in [key for key, one in files.items() if one.asset_id not in asset_ids]:
            del files[gone]

    async def worth_trying(
        self, placed: Placed, bases: tuple[Path, Path], trips: Sequence[Trip], *, now: int
    ) -> set[str]:
        """Which of these files to move now, by location. One whose disk will not answer waits."""
        files = self._refused.get(placed.rule.id, {})
        asked = [one for one in trips if (held := files.get(one.location_id)) and held.left]
        trying = {one.location_id for one in trips} - {one.location_id for one in asked}
        marks = await _marks(placed, bases, asked) if asked else None
        for trip, found in zip(asked, marks or [], strict=False):
            held = files.get(trip.location_id)
            if held is None or held.marks != found or now - held.at >= LEFT_FOR:
                files.pop(trip.location_id, None)
                trying.add(trip.location_id)
        return trying

    def stayed(self, rule_id: str) -> Stayed:
        """The files left for now, counted by why."""
        found = Stayed()
        for one in self._refused.get(rule_id, {}).values():
            if one.left:
                found.refused(one.why)
        return found


#: When files that were left are tried again, for the rule's own row.
WHEN_AGAIN = "Sift tries again once a day, when a file changes, and when you click Move now."


async def _marks(
    placed: Placed, bases: tuple[Path, Path], trips: Sequence[Trip]
) -> list[tuple[object, ...]] | None:
    """What each file and its place at the target are now, with what the rule asks of them; None
    where either disk will not answer."""
    source, target = bases
    here = [source / one.rel_path for one in trips]
    there = [target / one.to_rel_path for one in trips]
    try:
        froms = await ask(source, partial(_facts_of, here))
        tos = await ask(target, partial(_facts_of, there))
    except StoppedAnswering:
        return None
    return [
        (str(one), at, str(other), to, placed.rule.checked)
        for one, at, other, to in zip(here, froms, there, tos, strict=True)
    ]


def _facts_of(paths: Sequence[Path]) -> list[_Facts]:
    """Blocking."""
    found: list[_Facts] = []
    for path in paths:
        try:
            told = os.stat(system_path(path))
        except OSError:
            found.append(None)
        else:
            found.append((told.st_size, told.st_mtime_ns))
    return found
