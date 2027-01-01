# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from sift.kernel.jobs import (
    JobQueue,
    JobState,
    registered_families,
    registered_product_carriers,
)
from sift.kernel.jobs.families import LONG_PASSES, PRODUCT_FAMILIES, PRODUCT_TYPES, Family
from sift.kernel.jobs.frames_read import frames_each
from sift.kernel.jobs.queue import LiveWork, PressedWork
from sift.kernel.jobs.time_left import Task, task_of

WEIGHED_AS_WALKED = "weighed_as_walked"


@dataclass(slots=True)
class Presses:
    live: int = 0
    parts: dict[str, list[int]] = field(default_factory=dict)
    folders: int = 0
    folders_done: dict[str, int] = field(default_factory=dict)
    folders_total: dict[str, int] = field(default_factory=dict)

    @property
    def folders_left(self) -> int:
        return sum(
            max(0, total - self.folders_done.get(job_type, 0) - self.parked.get(job_type, 0))
            for job_type, total in self.folders_total.items()
        )

    weighing: bool = False

    folders_failed: dict[str, int] = field(default_factory=dict)
    parked: dict[str, int] = field(default_factory=dict)
    tasks: dict[Task, int] = field(default_factory=dict)
    frames: dict[Task, float] = field(default_factory=dict)
    coming: int = 0
    since: int = 0

    @property
    def files_left(self) -> int:
        folders = max(
            (
                total
                - self.folders_done.get(one, 0)
                - self.folders_failed.get(one, 0)
                - self.parked.get(one, 0)
                for one, total in self.folders_total.items()
            ),
            default=0,
        )
        return max(self.live + folders, sum(self.tasks.values()) + self.coming)

    library: int = 0
    held: int = 0

    @property
    def going(self) -> bool:
        return self.live > 0 or self.folders > 0

    @property
    def alone(self) -> bool:
        return self.going and self.library <= self.held


def families_of(line: LiveWork | PressedWork, carriers: Collection[str]) -> dict[Family, list[str]]:
    if line.type in carriers:
        found: dict[Family, list[str]] = {}
        for key in line.products:
            if key in PRODUCT_FAMILIES:
                found.setdefault(PRODUCT_FAMILIES[key], []).append(PRODUCT_TYPES.get(key, key))
        return found
    return {registered_families()[line.type]: [line.type]}


def still_going(lines: Sequence[LiveWork]) -> list[LiveWork]:
    return [
        replace(line, count=line.count - line.parked, parked=0)
        for line in lines
        if line.count > line.parked
    ]


def pass_types() -> list[str]:
    return sorted(
        job_type for job_type, family in registered_families().items() if family in LONG_PASSES
    )


async def read_presses(
    queue: JobQueue, counted: Collection[str]
) -> tuple[dict[Family, Presses], list[LiveWork]]:
    carriers = registered_product_carriers()
    types = pass_types()
    every = await queue.live_by_press(types)
    lines = still_going(every)
    answer, began = _tally_live(lines, carriers, counted)
    if any(press.folders for press in answer.values()):
        tops = await queue.live_tops(types)
        if any(isinstance(payload.get("roots"), list) for payload in tops):
            _weigh_folders(tops, answer)
        else:
            every = [line for line in every if not line.folders]
            lines = still_going(every)
            answer, began = _tally_live(lines, carriers, counted)
    await _tally_pressed(queue, types, carriers, answer, began)
    for press in answer.values():
        press.coming = _coming(press, lines, answer)
    return answer, every


def _tally_live(
    lines: list[LiveWork], carriers: Collection[str], counted: Collection[str]
) -> tuple[dict[Family, Presses], dict[Family, int]]:
    answer: dict[Family, Presses] = {}
    began: dict[Family, int] = {}
    for line in lines:
        for family in families_of(line, carriers):
            press = answer.setdefault(family, Presses())
            if line.pressed:
                press.live += line.count
            elif line.folders:
                press.folders += line.count
            elif line.type in carriers or line.type in counted:
                press.library += line.count
                continue
            else:
                continue
            began[family] = min(began.get(family, line.since), line.since)
    for family, since in began.items():
        answer[family].since = since
        answer[family].tasks, answer[family].frames = _tasks_of(family, lines, carriers)
    return answer, began


def _tasks_of(
    family: Family, lines: list[LiveWork], carriers: Collection[str]
) -> tuple[dict[Task, int], dict[Task, float]]:
    mine = [line for line in lines if line.pressed or line.folders]
    types = {line.type for line in mine if family in families_of(line, carriers)}
    tasks: dict[Task, int] = {}
    lengths: dict[Task, Counter[int]] = {}
    for line in mine:
        if line.type in types:
            task = task_of(line.type, line.products if line.type in carriers else (), line.kind)
            tasks[task] = tasks.get(task, 0) + line.count
            lengths.setdefault(task, Counter()).update(line.lengths)
    frames = {task: frames_each(task[0], task[1] or None, of) for task, of in lengths.items()}
    return tasks, {task: each for task, each in frames.items() if each is not None}


def _coming(press: Presses, lines: list[LiveWork], answer: dict[Family, Presses]) -> int:
    owed: dict[str, int] = {}
    for one in answer.values():
        if one.tasks.keys() & press.tasks.keys():
            for part, total in one.folders_total.items():
                gone = one.folders_done.get(part, 0) + one.folders_failed.get(part, 0)
                gone += one.parked.get(part, 0)
                owed[part] = total - gone
    tasks = making = 0
    for line in lines:
        parts = [PRODUCT_TYPES.get(key, key) for key in line.products]
        parts = [part for part in parts if part in owed]
        if line.folders and parts:
            tasks += line.count
            making += line.count * len(parts)
            for made in parts:
                owed[made] -= line.count
    left = [max(0, n) for n in owed.values()]
    return max(max(left, default=0), round(sum(left) * tasks / making) if making else 0)


def _weigh_folders(tops: list[dict[str, Any]], answer: dict[Family, Presses]) -> None:
    for payload in tops:
        each = payload.get("each")
        if not isinstance(payload.get("roots"), list) or not isinstance(each, dict):
            continue
        for key, count in each.items():
            whose = PRODUCT_FAMILIES.get(str(key))
            if whose is None or whose not in answer or not isinstance(count, int):
                continue
            answer[whose].weighing |= bool(payload.get(WEIGHED_AS_WALKED))
            part = PRODUCT_TYPES.get(str(key), str(key))
            totals = answer[whose].folders_total
            totals[part] = totals.get(part, 0) + count
    for press in answer.values():
        if press.folders and not press.folders_total:
            press.library += press.folders
            press.folders = 0


async def _tally_pressed(
    queue: JobQueue,
    types: list[str],
    carriers: Collection[str],
    answer: dict[Family, Presses],
    began: dict[Family, int],
) -> None:
    for family, since in sorted(began.items()):
        press = answer[family]
        for row in await queue.pressed_since(types, since):
            for part in families_of(row, carriers).get(family, []):
                if row.folders:
                    if press.folders and row.state in (JobState.DONE, JobState.FAILED):
                        ended = row.state is JobState.DONE
                        tally_of = press.folders_done if ended else press.folders_failed
                        tally_of[part] = tally_of.get(part, 0) + row.count
                    elif press.folders and row.state is JobState.BLOCKED:
                        press.parked[part] = press.parked.get(part, 0) + row.count
                    continue
                if row.state is JobState.BLOCKED:
                    continue
                tally = press.parts.setdefault(part, [0, 0])
                tally[1] += row.count
                if row.state is JobState.DONE:
                    tally[0] += row.count
