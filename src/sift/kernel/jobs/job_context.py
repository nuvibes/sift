# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NoReturn, Protocol, runtime_checkable

from sift.kernel.content import ContentStore, LibraryStore
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.queue import (
    STOP_TO_CANCEL,
    STOP_TO_HAND_BACK,
    Job,
    JobCanceled,
    JobLacksWhatItNeeds,
    JobPaused,
    JobQueue,
)
from sift.kernel.jobs.registry import (
    family_of,
)
from sift.kernel.jobs.tuning import (
    DEFAULT_PRIORITY,
    JUST_CHANGED_PRIORITY,
    PRESSED_PRIORITY,
    PROGRESS_INTERVAL_SECONDS,
    WAITED_ON_PRIORITY,
)
from sift.kernel.jobs.workspaces import Workspaces

_NO_WORKSPACES = (
    "this worker pool was built without a place for a job to keep what it is part way through "
    "writing. Pass capabilities=SystemCapabilities(..., workspaces=Workspaces(path)) to "
    "WorkerPool; the composition root does this at boot (sift/wiring/workers.py)."
)

_NO_CAPABILITIES = (
    "this worker pool was built without system capabilities, so its handlers cannot reach the "
    "content store or the master key. Pass capabilities=SystemCapabilities(...) to WorkerPool; "
    "the composition root does this at boot (sift/wiring/workers.py)."
)


@runtime_checkable
class SystemSecrets(Protocol):
    async def master_key(self) -> bytes | None: ...


@dataclass(frozen=True, slots=True)
class SystemCapabilities:
    content: ContentStore
    library: LibraryStore
    secrets: SystemSecrets | None = None
    workspaces: Workspaces | None = None


@dataclass(slots=True)
class JobContext:
    job: Job
    worker_id: str
    queue: JobQueue
    capabilities: SystemCapabilities | None = None
    pressed_by: str | None = None
    _progress_written: float = field(default=-1.0e9, repr=False)
    _progress_done: bool = field(default=False, repr=False)
    _units: int | None = field(default=None, repr=False)
    frames: float | None = field(default=None, repr=False)
    _handed_on: int = field(default=0, repr=False)
    _arrived: int = field(default=0, repr=False)
    noted: str | None = field(default=None, repr=False)
    made: set[str] = field(default_factory=set, repr=False)
    _stop: str | None = field(default=None, repr=False)
    _workspace_used: bool = field(default=False, repr=False)

    @property
    def content(self) -> ContentStore:
        if self.capabilities is None:
            raise RuntimeError(_NO_CAPABILITIES)
        return self.capabilities.content

    @property
    def library(self) -> LibraryStore:
        if self.capabilities is None:
            raise RuntimeError(_NO_CAPABILITIES)
        return self.capabilities.library

    async def master_key(self) -> bytes | None:
        if self.capabilities is None:
            raise RuntimeError(_NO_CAPABILITIES)
        if self.capabilities.secrets is None:
            return None
        return await self.capabilities.secrets.master_key()

    @property
    def workspace(self) -> Path:
        if self.capabilities is None or self.capabilities.workspaces is None:
            raise RuntimeError(_NO_WORKSPACES)
        self._workspace_used = True
        return self.capabilities.workspaces.of(self.job.id)

    @property
    def used_a_workspace(self) -> bool:
        return self._workspace_used

    def told_to_stop(self, reason: str | None) -> None:
        if self._stop == STOP_TO_HAND_BACK and reason != STOP_TO_CANCEL:
            return
        self._stop = reason

    def stopping(self) -> str | None:
        return self._stop

    def called_off(self) -> bool:
        return self._stop in (STOP_TO_CANCEL, STOP_TO_HAND_BACK)

    @property
    def payload(self) -> dict[str, Any]:
        return self.job.payload

    def require_str(self, key: str, message: str) -> str:
        value = self.payload.get(key)
        if not isinstance(value, str) or not value:
            raise JobLacksWhatItNeeds(message)
        return value

    @property
    def hands_out_at(self) -> int:
        if self.job.priority == PRESSED_PRIORITY:
            return WAITED_ON_PRIORITY
        if self.job.priority != JUST_CHANGED_PRIORITY:
            return self.job.priority
        return DEFAULT_PRIORITY if self.job.requested_by is None else WAITED_ON_PRIORITY

    @property
    def attempt(self) -> int:
        return self.job.attempts

    async def set_progress(self, fraction: float, note: str | None = None) -> None:
        if note is None:
            await self.queue.set_progress(self.job.id, self.worker_id, fraction)
            return
        self.noted = note
        await self.queue.set_progress(self.job.id, self.worker_id, fraction, note=note)

    async def set_units(self, units: int, *, frames: int | None = None) -> None:
        self._units = max(0, units)
        self.frames = frames / units if frames and units > 0 else None
        await self.queue.set_units(self.job.id, self.worker_id, self._units)

    @property
    def units(self) -> int:
        return self.job.units if self._units is None else self._units

    def arrived(self, count: int) -> None:
        self._arrived += max(0, count)

    @property
    def files_arrived(self) -> int:
        return self._arrived

    @property
    def units_done(self) -> int:
        return max(0, self.units - self._handed_on)

    async def report_progress(self, fraction: float, note: str | None = None) -> None:
        now = time.monotonic()
        if fraction < 1.0 and now - self._progress_written < PROGRESS_INTERVAL_SECONDS:
            return
        if fraction >= 1.0 and self._progress_done:
            return
        self._progress_written, self._progress_done = now, fraction >= 1.0
        await self.set_progress(fraction, note)

    async def set_note(self, note: str) -> None:
        self.noted = note
        await self.queue.set_note(self.job.id, self.worker_id, note)

    async def keep(self, added: Mapping[str, Any]) -> None:
        if added:
            await self.queue.carry_forward(self.job.id, self.worker_id, {**self.payload, **added})

    async def say_canceled(self, added: Mapping[str, Any], note: str) -> None:
        self.noted = note
        await self.queue.say_on_canceled(self.job.id, {**self.payload, **added}, note)

    async def add_to_weight(self, added: Mapping[str, int]) -> None:
        await self.queue.add_to_weight(self.job.id, self.worker_id, added)

    async def carry_forward(self, payload: Mapping[str, Any], note: str = "") -> NoReturn:
        await self.queue.carry_forward(self.job.id, self.worker_id, payload)
        if note:
            await self.set_note(note)
        self.put_down()

    def put_down(self) -> NoReturn:
        if self.stopping() == STOP_TO_HAND_BACK:
            raise JobCanceled(f"job {self.job.id} is handed back: Sift is stopping")
        raise JobPaused("Paused")

    async def enqueue_child(
        self, job_type: str, payload: Mapping[str, Any] | None = None, **options: Any
    ) -> str:
        mine = family_of(self.job.type)
        same = job_type == self.job.type if mine is Family.OTHER else family_of(job_type) is mine
        if same:
            handed = options.get("units", 1)
            self._handed_on += max(0, handed) if isinstance(handed, int) else 1
        if self.job.timing is not None and family_of(job_type) is mine:
            options.setdefault("at", self.job.timing)
        return await self.queue.enqueue(job_type, payload, parent_id=self.job.id, **options)

    async def enqueue_children(
        self,
        job_type: str,
        payloads: Sequence[Mapping[str, Any]],
        *,
        priority: int,
        beside: tuple[str, tuple[Any, ...]] | None = None,
    ) -> list[str]:
        mine = family_of(self.job.type)
        same = job_type == self.job.type if mine is Family.OTHER else family_of(job_type) is mine
        if same:
            self._handed_on += len(payloads)
        at = self.job.timing if family_of(job_type) is mine else None
        children = [(job_type, payload) for payload in payloads]
        return await self.queue.enqueue_children(
            self.job.id, children, priority=priority, at=at, beside=beside
        )

    async def raise_if_canceled(self) -> None:
        beat = await self.queue.beat(self.job.id, self.worker_id)
        if beat is None:
            self._stop = STOP_TO_CANCEL
            raise JobCanceled(f"job {self.job.id} is no longer this worker's")
        self.told_to_stop(beat.stop)
        if self._stop == STOP_TO_HAND_BACK:
            raise JobCanceled(f"job {self.job.id} is handed back: Sift is stopping")
