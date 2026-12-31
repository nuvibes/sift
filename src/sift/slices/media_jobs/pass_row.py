# SPDX-License-Identifier: AGPL-3.0-or-later
"""A long pass's row while it is worked out: what its record (`task_state`) is made from. The
screen is sent the record."""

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
    """One pass: its work counted, priced and explained."""

    label: str
    types: list[str]
    task: str | None
    #: Its own kinds' jobs queued or running, and every carrier's task whose products are its own.
    outstanding: int = 0
    running: int = 0
    #: What it has left, a file once for each part that wants it: what its time is priced over.
    waiting: int = 0
    #: The same, each file once, and of those the ones only a run of its task reaches.
    waiting_files: int = 0
    waiting_for_task: int = 0
    #: Those of `waiting_files` a run going over the library has yet to hand out.
    handed_out_later: int = 0
    done: int = 0
    total: int = 0
    parts: list[PartOfWork] = Field(default_factory=list)
    #: Switched on, and able to run on this machine, or some of its work is; `problem` is why not.
    on: bool = True
    ready: bool = True
    part_ready: bool = False
    problem: str | None = None
    lacks: ModelsOf | None = None
    #: Its tasks that wait for what this device lacks, in no part of `outstanding`.
    parked: int = 0
    held: HeldWork | None = None
    later: Later | None = None
    waiting_for: list[NamedFolder] = Field(default_factory=list)
    paused: bool = False
    #: Whether the read or its pictures have tasks now, whose files get this pass's work as they go.
    on_the_way: bool = False
    #: Its range in seconds, priced from `sample` items over the `at_once` workers it can occupy,
    #: or why it has none.
    quick_seconds: int | None = None
    slow_seconds: int | None = None
    sample: int = 0
    at_once: int = 0
    no_end: NoEnd | None = None
    pace: str | None = None
    #: Why it is not running and why it has no time, in the words the log says them in.
    reason: str | None = None
    time_unknown: str | None = None
    runs: list[RunPress] = Field(default_factory=list)
    record: TaskRecord = Field(default_factory=lambda: TaskRecord(state=Doing.IDLE))

    def view(self, record: TaskRecord) -> PassView:
        """What the screen is sent of it."""
        return PassView(
            label=self.label,
            record=record,
            types=self.types,
            parts=self.parts,
            task=self.task,
            pace=self.pace,
            runs=self.runs,
        )
