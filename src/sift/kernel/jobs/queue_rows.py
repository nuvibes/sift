# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import TYPE_CHECKING, Any, NamedTuple

from sift.kernel.db import Connection, Row
from sift.kernel.jobs.tuning import CUT, MAX_ERROR_CHARACTERS
from sift.kernel.log import redact
from sift.kernel.paging import MAX_PAGE_SIZE as _MAX_PAGE_SIZE

if TYPE_CHECKING:
    from sift.kernel.content import Location


class JobState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    CANCELED = "canceled"

    BLOCKED = "blocked"
    PAUSED = "paused"


TERMINAL_STATES = frozenset({JobState.DONE, JobState.FAILED, JobState.CANCELED})


class Ending(StrEnum):
    """How a run that did not fail ended, where "done" would say too much (`jobs.ending`)."""

    NOTHING_TO_DO = "nothing_to_do"
    PARTLY = "partly"
    NO_LONGER_APPLIES = "no_longer_applies"


@dataclass(frozen=True, slots=True)
class Ended:
    ending: Ending | None
    said: str | None = None


CANCELABLE_STATES = frozenset(
    {JobState.QUEUED, JobState.RUNNING, JobState.BLOCKED, JobState.PAUSED}
)

STOP_TO_PAUSE = "pause"
STOP_TO_CANCEL = "cancel"
STOP_TO_HAND_BACK = "hand back"
PAUSE_WITHDRAWN = "resume"


class WaitsFor(StrEnum):
    SIGN_IN = "sign_in"
    COOKIES = "cookies"
    FACE_MODELS = "face_models"


class JobBlocked(Exception):
    def __init__(self, said: str, waits_for: WaitsFor) -> None:
        super().__init__(said)
        self.waits_for = waits_for


class WaitingForPassword(JobBlocked):
    def __init__(self, what: str) -> None:
        super().__init__(f"Waiting for your password to unlock {what}.", WaitsFor.SIGN_IN)


class JobHeld(Exception):
    def __init__(self, message: str, *, retry_in: float, one_waits: bool = False) -> None:
        super().__init__(message)
        self.retry_in = retry_in
        self.one_waits = one_waits


class JobFailedPermanently(Exception):
    expected = False

    gone: Sequence[Location] = ()

    for_a_person = True


class NoLongerApplies(Exception):
    for_a_person = True


class JobLacksWhatItNeeds(JobFailedPermanently, ValueError):
    pass


class JobCanceled(Exception):
    pass


class JobPaused(Exception):
    pass


class UnknownJobType(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Job:
    id: str
    parent_id: str | None
    type: str
    state: JobState
    priority: int
    payload: dict[str, Any]
    progress: float
    attempts: int
    max_attempts: int
    claimed_by: str | None
    heartbeat_at: int | None
    error: str | None
    note: str | None
    run_after: int | None
    created_at: int
    updated_at: int
    units: int = 1
    started_at: int | None = None
    requested_by: str | None = None
    timing: str | None = None
    ending: Ending | None = None
    waits_for: WaitsFor | None = None


@dataclass(frozen=True, slots=True)
class TaskRun:
    id: str
    started_at: int | None
    finished_at: int | None
    state: JobState
    note: str | None
    runs_total: int
    error: str | None = None
    ending: Ending | None = None

    @property
    def seconds(self) -> int | None:
        if self.finished_at is None or self.started_at is None:
            return None
        return max(0, self.finished_at - self.started_at)


@dataclass(frozen=True, slots=True)
class LiveProducts:
    type: str
    state: JobState
    quiet: bool
    products: tuple[str, ...]
    count: int
    named: bool = True

    @property
    def running(self) -> int:
        return self.count if self.state is JobState.RUNNING else 0

    @property
    def parked(self) -> int:
        return self.count if self.state is JobState.BLOCKED else 0


@dataclass(frozen=True, slots=True)
class LiveWork:
    type: str
    pressed: bool
    products: tuple[str, ...]
    count: int
    since: int
    folders: bool = False
    running: int = 0
    named: bool = True
    kind: str = ""
    parked: int = 0
    lengths: Mapping[int, int] = field(default_factory=dict)

    def and_the(self, other: LiveWork) -> LiveWork:
        return replace(
            self,
            count=self.count + other.count,
            running=self.running + other.running,
            parked=self.parked + other.parked,
            since=min(self.since, other.since),
            lengths=Counter(self.lengths) + Counter(other.lengths),
        )


@dataclass(frozen=True, slots=True)
class PressedWork:
    type: str
    state: JobState
    products: tuple[str, ...]
    count: int
    folders: bool = False


@dataclass(frozen=True, slots=True)
class Beat:
    stop: str | None


@dataclass(frozen=True, slots=True)
class JobPage:
    jobs: list[Job]
    total: int
    by_state: dict[str, int] = field(default_factory=dict)


class PutOff(NamedTuple):
    words: str
    root_id: str | None = None
    at: int = 0
    scheduled: bool = False


class Acted(NamedTuple):
    rows: int
    one: Job | None = None


@dataclass(frozen=True, slots=True)
class StepCounts:
    by_state: dict[str, int]
    at_least: bool

    @property
    def steps(self) -> int:
        return sum(self.by_state.values())


@dataclass(frozen=True, slots=True)
class FamilyFailure:
    type: str
    error: str | None
    attempts: int
    asset_id: str | None


@dataclass(frozen=True, slots=True)
class StepsPage:
    jobs: list[Job]
    total: int
    at_least: bool


_FOLDED_STRONGEST_FIRST = (
    JobState.RUNNING,
    JobState.PAUSED,
    JobState.BLOCKED,
    JobState.QUEUED,
    JobState.FAILED,
)


def folded_state(own: JobState, steps: Mapping[str, int]) -> JobState:
    if own is JobState.FAILED:
        return own
    for state in _FOLDED_STRONGEST_FIRST:
        if own is state or steps.get(state.value, 0) > 0:
            return state
    if own is JobState.CANCELED:
        return JobState.CANCELED
    return JobState.DONE


@dataclass(slots=True)
class WorkKind:
    done: int = 0
    outstanding: int = 0
    failed: int = 0
    later: int = 0
    per_minute: float = 0.0
    left_units: float = 0.0


@dataclass(frozen=True, slots=True)
class WorkSummary:
    states: dict[str, dict[str, int]]
    run: dict[str, WorkKind]
    since: int | None


@dataclass(slots=True)
class FilesToRead:
    by_kind: dict[str, float] = field(default_factory=dict)
    uncounted: int = 0
    uncounted_in: list[str] = field(default_factory=list)
    read_before: int = 0
    bytes: float = 0.0
    sized: float = 0.0


_UNFINISHED = frozenset(state.value for state in CANCELABLE_STATES)

DEFAULT_PAGE_SIZE = 50

MAX_PAGE_SIZE = _MAX_PAGE_SIZE

_FOLDED = """CASE
 WHEN jobs.state = 'failed' THEN 'failed'
 WHEN EXISTS (SELECT 1 FROM jobs AS step WHERE step.root_id = jobs.id AND step.state = 'running')
  THEN 'running'
 WHEN EXISTS (SELECT 1 FROM jobs AS step WHERE step.root_id = jobs.id AND step.state = 'paused')
  THEN 'paused'
 WHEN EXISTS (SELECT 1 FROM jobs AS step WHERE step.root_id = jobs.id AND step.state = 'blocked')
  THEN 'blocked'
 WHEN EXISTS (SELECT 1 FROM jobs AS step WHERE step.root_id = jobs.id AND step.state = 'queued')
  THEN 'queued'
 WHEN EXISTS (SELECT 1 FROM jobs AS step WHERE step.root_id = jobs.id AND step.state = 'failed')
  THEN 'failed'
 WHEN jobs.state = 'canceled' THEN 'canceled'
 ELSE 'done'
END"""


def _to_job(row: Row) -> Job:
    return Job(
        id=row["id"],
        parent_id=row["parent_id"],
        type=row["type"],
        state=JobState(row["state"]),
        priority=row["priority"],
        payload=json.loads(row["payload"]),
        progress=row["progress"],
        attempts=row["attempts"],
        max_attempts=row["max_attempts"],
        claimed_by=row["claimed_by"],
        heartbeat_at=row["heartbeat_at"],
        error=row["error"],
        note=row["note"],
        run_after=row["run_after"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        units=int(row["units"]),
        started_at=None if row["started_at"] is None else int(row["started_at"]),
        requested_by=row["requested_by"],
        timing=row["timing"],
        ending=None if row["ending"] is None else Ending(row["ending"]),
        waits_for=None if row["waits_for"] is None else WaitsFor(row["waits_for"]),
    )


_ABSOLUTE_PATH = re.compile(r"^(/|[A-Za-z]:[\\/]|\\\\)")
_PATH_SEPARATORS = re.compile(r"[/\\]")


def _looks_like_a_path(value: str) -> bool:
    if _ABSOLUTE_PATH.match(value) or value.startswith("~"):
        return True
    return ".." in _PATH_SEPARATORS.split(value)


def _check_payload(value: object, where: str = "payload") -> None:
    if isinstance(value, str):
        if _looks_like_a_path(value):
            raise ValueError(
                f"{where} looks like a file path. A job payload carries ids (an asset id, a "
                "library-root id, a download id) and the handler resolves the path from them."
            )
    elif isinstance(value, dict):
        for key, item in value.items():
            _check_payload(item, f"{where}[{key!r}]")
    elif isinstance(value, list | tuple):
        for index, item in enumerate(value):
            _check_payload(item, f"{where}[{index}]")


async def _fetch(connection: Connection, sql: str, params: Sequence[Any]) -> list[Row]:
    return list(await connection.execute_fetchall(sql, params))


def _for_the_record(message: str) -> str:
    scrubbed = str(redact(message, always_personal=True))
    if len(scrubbed) <= MAX_ERROR_CHARACTERS:
        return scrubbed
    return CUT + scrubbed[-MAX_ERROR_CHARACTERS:]


def _products_named(value: object) -> tuple[str, ...]:
    try:
        named = json.loads(value) if isinstance(value, str) else []
    except ValueError:
        named = []
    return (
        tuple(str(one) for one in named if isinstance(one, str)) if isinstance(named, list) else ()
    )
