# SPDX-License-Identifier: AGPL-3.0-or-later
"""A made-up day for the series replay, with no recording behind it: passes that share one storage
lane evenly while they go at once, each minute at a pace a little off the last one's. The same
passes and seed make the same day."""

from __future__ import annotations

import math
import random
from collections.abc import Sequence
from dataclasses import dataclass

from sift.slices.media_jobs.tests.series import TYPES, Day, Row

#: The seconds a file takes of the lane at an even pace, and the workers it keeps busy meanwhile.
ELAPSED = {"video": 12.0, "image": 0.6}
BUSY = {"video": 1.2, "image": 4.0}
WORKERS = 18


@dataclass
class Pass:
    """A family's files by kind, in the order they are done, from the second it begins."""

    family: str
    files: list[str]
    begins: float = 0.0
    done: int = 0


def by_folder(videos: int, pictures: int, *, seed: int, folders: int = 20) -> list[str]:
    """The files folder by folder, each folder with a share of the videos of its own."""
    chance = random.Random(seed)
    shares = [chance.random() ** 2 for _ in range(folders)]
    files: list[str] = []
    for share in shares:
        folder = ["video"] * round(videos * share / sum(shares)) + ["image"] * (pictures // folders)
        chance.shuffle(folder)
        files += folder
    return files


def day_of(passes: Sequence[Pass], *, seed: int) -> tuple[Day, dict[str, float]]:
    """The passes' day, and when each family's last file was done."""
    chance = random.Random(seed)
    day = Day([0.0], [], workers=WORKERS)
    ends: dict[str, float] = {}
    at, wander, over = 0.0, 0.0, dict.fromkeys((one.family for one in passes), 0.0)
    while len(ends) < len(passes):
        at += 60.0
        wander = 0.8 * wander + chance.gauss(0.0, 0.12)
        going = [one for one in passes if one.family not in ends and one.begins < at]
        for one in going:
            clock = at - 60.0 + over[one.family]
            while clock < at and one.done < len(one.files):
                kind = one.files[one.done]
                took = ELAPSED[kind] * math.exp(wander)
                clock += took * len(going)
                worked = took * BUSY[kind]
                day.jobs.append((clock - worked, clock, TYPES[one.family][0], worked, True, kind))
                one.done += 1
            over[one.family] = clock - at
            if one.done == len(one.files):
                ends[one.family] = clock
        for one in passes:
            if one.begins < at:
                _read(day, at, one)
    day.jobs.sort(key=lambda job: job[1])
    return day, ends


def _read(day: Day, at: float, one: Pass) -> None:
    """What the screen read of a pass then."""
    job_type, left = TYPES[one.family][0], one.files[one.done :]
    row = Row(len(left), len(left), 4 if left else 0, False, False, None, None)
    day.rows.setdefault(at, {})[one.family] = row
    day.kinds.setdefault(at, {})[job_type] = (len(left), one.done, len(one.files))
    day.media.setdefault(at, {})[job_type] = {
        kind: float(left.count(kind)) for kind in ELAPSED if kind in left
    }
