# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a handler is given: its job, the few things it may do to it, and what it may reach."""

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
    """The master key a job needs to open a stored secret; None until somebody has logged in."""

    async def master_key(self) -> bytes | None: ...


@dataclass(frozen=True, slots=True)
class SystemCapabilities:
    """What a handler may do as the system: no viewer, so no permission check.

    The one place content is reachable unscoped, so it is handed out only inside a handler.
    """

    content: ContentStore
    #: The roots and the folder tree, whose paths nothing outside the kernel may read.
    library: LibraryStore
    secrets: SystemSecrets | None = None
    #: Where a handler keeps what it is part way through writing, one directory per job.
    workspaces: Workspaces | None = None


@dataclass(slots=True)
class JobContext:
    """What a handler is given: its job, and the few things it may do to it."""

    job: Job
    worker_id: str
    queue: JobQueue
    capabilities: SystemCapabilities | None = None
    #: Who pressed the work this job carries out, or None for Sift's own.
    pressed_by: str | None = None
    _progress_written: float = field(default=-1.0e9, repr=False)
    _progress_done: bool = field(default=False, repr=False)
    #: What the handler said the job is about, or the row's own count until it does.
    _units: int | None = field(default=None, repr=False)
    #: The mean frames it read of each of those files, where the handler said (`set_units`).
    frames: float | None = field(default=None, repr=False)
    #: Files this job handed to other jobs of its own family. See `units_done`.
    _handed_on: int = field(default=0, repr=False)
    #: Files this job brought into the library for the first time. See `arrived`.
    _arrived: int = field(default=0, repr=False)
    #: The last note this job wrote, for the ledger.
    noted: str | None = field(default=None, repr=False)
    #: Each model this job ran and on what (`time_left.made_with`), for the ledger's prices.
    made: set[str] = field(default_factory=set, repr=False)
    #: What the last heartbeat heard somebody asking of this job. See `stopping`.
    _stop: str | None = field(default=None, repr=False)
    #: Whether this handler asked for its workspace, so one that never did costs no sweep.
    _workspace_used: bool = field(default=False, repr=False)

    @property
    def content(self) -> ContentStore:
        """The content store, unscoped. See `SystemCapabilities` for why a job gets one."""
        if self.capabilities is None:
            raise RuntimeError(_NO_CAPABILITIES)
        return self.capabilities.content

    @property
    def library(self) -> LibraryStore:
        """The roots and the folder tree, unscoped."""
        if self.capabilities is None:
            raise RuntimeError(_NO_CAPABILITIES)
        return self.capabilities.library

    async def master_key(self) -> bytes | None:
        """The master key for the system's secrets, or None to wait on with `JobBlocked`."""
        if self.capabilities is None:
            raise RuntimeError(_NO_CAPABILITIES)
        if self.capabilities.secrets is None:
            return None
        return await self.capabilities.secrets.master_key()

    @property
    def workspace(self) -> Path:
        """A directory of this job's own that outlives the attempt, removed once the job is over."""
        if self.capabilities is None or self.capabilities.workspaces is None:
            raise RuntimeError(_NO_WORKSPACES)
        self._workspace_used = True
        return self.capabilities.workspaces.of(self.job.id)

    @property
    def used_a_workspace(self) -> bool:
        """Whether this handler ever asked for one."""
        return self._workspace_used

    def told_to_stop(self, reason: str | None) -> None:
        """What a heartbeat heard, or the pool's stop, which only a cancel overtakes."""
        if self._stop == STOP_TO_HAND_BACK and reason != STOP_TO_CANCEL:
            return
        self._stop = reason

    def stopping(self) -> str | None:
        """What this job is asked to do: None, `pause`, `cancel`, or `hand back` at a stop."""
        return self._stop

    def called_off(self) -> bool:
        """Whether to end at the next boundary raising `JobCanceled`: cancelled, or Sift stopping."""
        return self._stop in (STOP_TO_CANCEL, STOP_TO_HAND_BACK)

    @property
    def payload(self) -> dict[str, Any]:
        return self.job.payload

    def require_str(self, key: str, message: str) -> str:
        """A non-empty string from the job payload, or `JobLacksWhatItNeeds` saying `message`."""
        value = self.payload.get(key)
        if not isinstance(value, str) or not value:
            raise JobLacksWhatItNeeds(message)
        return value

    @property
    def hands_out_at(self) -> int:
        """The urgency of the work this job asks for: its own, but for a pressed task and a scan
        of what just changed, whose urgency is their one row's."""
        if self.job.priority == PRESSED_PRIORITY:
            return WAITED_ON_PRIORITY
        if self.job.priority != JUST_CHANGED_PRIORITY:
            return self.job.priority
        return DEFAULT_PRIORITY if self.job.requested_by is None else WAITED_ON_PRIORITY

    @property
    def attempt(self) -> int:
        """Which attempt this is, counting from 1."""
        return self.job.attempts

    async def set_progress(self, fraction: float, note: str | None = None) -> None:
        """Report progress, 0 to 1, and in the same write the sentence beside the bar, where there
        is one."""
        if note is None:
            await self.queue.set_progress(self.job.id, self.worker_id, fraction)
            return
        self.noted = note
        await self.queue.set_progress(self.job.id, self.worker_id, fraction, note=note)

    async def set_units(self, units: int, *, frames: int | None = None) -> None:
        """Say how many files this job is about, once that is known: a scan after its walk.
        `frames`, of one that does a page of files itself: how many it read of them together."""
        self._units = max(0, units)
        self.frames = frames / units if frames and units > 0 else None
        await self.queue.set_units(self.job.id, self.worker_id, self._units)

    @property
    def units(self) -> int:
        return self.job.units if self._units is None else self._units

    def arrived(self, count: int) -> None:
        """Say this job brought `count` new files into the library, never a second copy."""
        self._arrived += max(0, count)

    @property
    def files_arrived(self) -> int:
        """What `arrived` has been told, for the ledger."""
        return self._arrived

    @property
    def units_done(self) -> int:
        """How many files this job finished, less what it handed on to its own family."""
        return max(0, self.units - self._handed_on)

    async def report_progress(self, fraction: float, note: str | None = None) -> None:
        """Report progress from a loop, writing at most once per interval and for the last step.
        `note` is the count the row says beside its bar: both go in one write, so neither is ahead
        of the other."""
        now = time.monotonic()
        if fraction < 1.0 and now - self._progress_written < PROGRESS_INTERVAL_SECONDS:
            return
        # The last step once: a rescan with nothing to read is at its end from its first file, and
        # wrote it again for every file it met (a turn of the writer each).
        if fraction >= 1.0 and self._progress_done:
            return
        self._progress_written, self._progress_done = now, fraction >= 1.0
        await self.set_progress(fraction, note)

    async def set_note(self, note: str) -> None:
        """Say what this job did in a sentence, such as finding nothing to do."""
        self.noted = note
        await self.queue.set_note(self.job.id, self.worker_id, note)

    async def keep(self, added: Mapping[str, Any]) -> None:
        """Add to this job's payload as it ends: what its row on Activity names, by id."""
        if added:
            await self.queue.carry_forward(self.job.id, self.worker_id, {**self.payload, **added})

    async def say_canceled(self, added: Mapping[str, Any], note: str) -> None:
        """`keep` and `set_note` for a job canceled while it ran, whose claim is gone: for a handler
        that finishes what it had in hand and then says how far it got."""
        self.noted = note
        await self.queue.say_on_canceled(self.job.id, {**self.payload, **added}, note)

    async def add_to_weight(self, added: Mapping[str, int]) -> None:
        """Raise the run's weight per product by work handed out beyond it (`JobQueue.add_to_weight`)."""
        await self.queue.add_to_weight(self.job.id, self.worker_id, added)

    async def carry_forward(self, payload: Mapping[str, Any], note: str = "") -> NoReturn:
        """End part way, at a pause or as Sift stops, with `payload` as the work still to do: the
        row stays one row with its attempt given back, and its next run starts from `payload`, so
        work already done is not done again. `note` is what a paused row says meanwhile. Never
        returns (`put_down`)."""
        await self.queue.carry_forward(self.job.id, self.worker_id, payload)
        if note:
            await self.set_note(note)
        self.put_down()

    def put_down(self) -> NoReturn:
        """End part way with the rest kept for a later run: back in the line as Sift stops, else
        paused."""
        if self.stopping() == STOP_TO_HAND_BACK:
            raise JobCanceled(f"job {self.job.id} is handed back: Sift is stopping")
        raise JobPaused("Paused with the rest still to do")

    async def enqueue_child(
        self, job_type: str, payload: Mapping[str, Any] | None = None, **options: Any
    ) -> str:
        """Fan out, as a scan hands out a probe per file; a child in its family is work handed on.

        `OTHER` is no family, so there the job type is compared instead.
        """
        mine = family_of(self.job.type)
        same = job_type == self.job.type if mine is Family.OTHER else family_of(job_type) is mine
        if same:
            handed = options.get("units", 1)
            self._handed_on += max(0, handed) if isinstance(handed, int) else 1
        # Work handed on within the family is still the press it came from; another family's is not.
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
        """`enqueue_child` of one type for several payloads, in one write, `beside` with it."""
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
        """Stop if the job was cancelled, taken away or handed back at a stop; also a heartbeat,
        refreshing `stopping`."""
        beat = await self.queue.beat(self.job.id, self.worker_id)
        if beat is None:
            self._stop = STOP_TO_CANCEL
            raise JobCanceled(f"job {self.job.id} is no longer this worker's")
        self.told_to_stop(beat.stop)
        if self._stop == STOP_TO_HAND_BACK:
            raise JobCanceled(f"job {self.job.id} is handed back: Sift is stopping")
