# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pydantic import Field

from sift.kernel.jobs.families import ModelsOf
from sift.kernel.jobs.task_state import (
    Doing,
    HeldWork,
    Later,
    NamedFolder,
    NoEnd,
    TaskRecord,
)
from sift.kernel.wire import Wire
from sift.slices.media_jobs.activity_wire import PartOfWork, PassView, RunPress


class FamilyOfWork(Wire):
    label: str
    types: list[str]
    task: str | None
    outstanding: int = 0
    running: int = 0
    waiting: int = 0
    waiting_files: int = 0
    waiting_for_task: int = 0
    handed_out_later: int = 0
    done: int = 0
    total: int = 0
    parts: list[PartOfWork] = Field(default_factory=list)
    on: bool = True
    ready: bool = True
    part_ready: bool = False
    problem: str | None = None
    lacks: ModelsOf | None = None
    parked: int = 0
    held: HeldWork | None = None
    later: Later | None = None
    waiting_for: list[NamedFolder] = Field(default_factory=list)
    paused: bool = False
    on_the_way: bool = False
    quick_seconds: int | None = None
    slow_seconds: int | None = None
    sample: int = 0
    at_once: int = 0
    no_end: NoEnd | None = None
    pace: str | None = None
    reason: str | None = None
    time_unknown: str | None = None
    runs: list[RunPress] = Field(default_factory=list)
    record: TaskRecord = Field(default_factory=lambda: TaskRecord(state=Doing.IDLE))

    def view(self, record: TaskRecord) -> PassView:
        return PassView(
            label=self.label,
            record=record,
            types=self.types,
            parts=self.parts,
            task=self.task,
            pace=self.pace,
            runs=self.runs,
        )
