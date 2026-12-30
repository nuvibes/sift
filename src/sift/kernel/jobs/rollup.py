# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the workers did, said once a minute, and how often a run opened the same file.

`jobs.minute` is one line a minute while jobs run: per job type what finished and failed, the
median and slowest times, and where the time went (the same figures each `job.summary` carries,
summed); for the pool, how many workers there were, the seconds they were busy and the seconds
they sat idle by what they waited on. A run's `ledger.run_finished` carries `RunOpens.said`: how
many files were opened once, twice, three times or more, and the ones opened most.
"""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from sift.kernel.jobs.queue import JobState
from sift.kernel.log import get_logger

log = get_logger(__name__)

#: How often the pool's minute is said.
MINUTE_SECONDS = 60.0

#: The figures of a job's summary that are summed per job type.
SUMMED = (
    "writer_wait_ms",
    "writer_held_ms",
    "writes",
    "read_ms",
    "reads",
    "storage_wait_ms",
    "screens_wait_ms",
    "step_wait_ms",
    "model_wait_ms",
    "tool_ms",
    "tool_read_bytes",
    "opens",
    "screens_waits",
    "storage_waits",
    "model_waits",
)

#: Times kept per job type for the median and the 95th percentile; past it the latest replace.
KEPT_TIMES = 4096

#: Why a worker was idle: everything paused, its loop failed, work waiting but none it could
#: claim, work put off to a later moment, or nothing waiting at all. A claim held back by
#: something it names is `held_<reason>` (`queue_claim.HELD_*`).
PAUSED, FAILED, NOTHING, PUT_OFF, EMPTY = (
    "paused",
    "failed",
    "nothing_claimable",
    "put_off",
    "queue_empty",
)


class Claimed(Protocol):
    """What the minute asks of the queue: why its last claim took nothing, and its tallies."""

    claim_stopped: str | None
    held_by: dict[str, str]

    async def counts_by_type(self) -> dict[str, dict[str, int]]: ...


def where_raised(error: BaseException) -> str | None:
    """The innermost frame of the error's traceback: its file under `sift`, its line, its function."""
    trace = error.__traceback__
    if trace is None:
        return None
    while trace.tb_next is not None:
        trace = trace.tb_next
    code = trace.tb_frame.f_code
    parts = Path(code.co_filename).parts
    inside = parts[len(parts) - parts[::-1].index("sift") :] if "sift" in parts else parts[-1:]
    return f"{'/'.join(inside)}:{trace.tb_lineno} {code.co_name}"


@dataclass(frozen=True, slots=True)
class Pace:
    """The workers running and the job's type's cap in force when it was claimed (None: none)."""

    workers: int
    cap: int | None


def settled_as(outcome: str, *, paused: bool, state: JobState | None) -> str:
    """The summary line's word for how a settled job ended."""
    if paused:
        return "paused"
    if state is not None:
        return "failed" if state is JobState.FAILED else "retrying"
    return outcome


def _percentile(times: list[int], share: float) -> int:
    ordered = sorted(times)
    return ordered[min(len(ordered) - 1, int(share * len(ordered)))]


class _Kind:
    __slots__ = ("outcomes", "peak", "running", "stages", "summed", "times")

    def __init__(self) -> None:
        self.outcomes: dict[str, int] = {}
        self.summed: dict[str, int] = dict.fromkeys(SUMMED, 0)
        self.stages: dict[str, int] = {}
        self.times: list[int] = []
        self.running = 0
        self.peak = 0

    def said(self) -> dict[str, Any]:
        times = self.times
        return {
            "outcomes": dict(sorted(self.outcomes.items())),
            "finished": self.outcomes.get("done", 0),
            "failed": self.outcomes.get("failed", 0) + self.outcomes.get("retrying", 0),
            "p50_ms": _percentile(times, 0.5) if times else None,
            "p95_ms": _percentile(times, 0.95) if times else None,
            "max_ms": max(times) if times else None,
            "peak_running": self.peak,
            **self.summed,
            "stages": dict(sorted(self.stages.items())),
        }


class Minute:
    """The pool's minute: fed by each worker as it idles and as each job ends."""

    def __init__(
        self, *, every: float = MINUTE_SECONDS, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._every = every
        self._clock = clock
        self._since = clock()
        self._kinds: dict[str, _Kind] = {}
        self._idle: dict[str, float] = {}
        self._busy = 0.0
        #: The rows of each kind waiting at the last read of the tallies, and when it was.
        self._queued: dict[str, int] = {}
        self._read_at: float | None = None
        #: A line is being read for; a worker idling meanwhile leaves it to that one.
        self._saying = False

    def _kind(self, job_type: str) -> _Kind:
        kind = self._kinds.get(job_type)
        if kind is None:
            kind = self._kinds[job_type] = _Kind()
        return kind

    def idled(self, reason: str, seconds: float) -> None:
        """A worker sat idle for `seconds` because of `reason`."""
        self._idle[reason] = self._idle.get(reason, 0.0) + max(0.0, seconds)

    def began(self, job_type: str) -> None:
        kind = self._kind(job_type)
        kind.running += 1
        kind.peak = max(kind.peak, kind.running)

    def ended(self, job_type: str, outcome: str, summary: Mapping[str, Any]) -> None:
        """A job of `job_type` ended as `outcome`, with its summary's figures."""
        kind = self._kind(job_type)
        kind.running = max(0, kind.running - 1)
        kind.outcomes[outcome] = kind.outcomes.get(outcome, 0) + 1
        wall = int(summary.get("wall_ms") or 0)
        self._busy += wall / 1000
        if len(kind.times) < KEPT_TIMES:
            kind.times.append(wall)
        else:
            kind.times[sum(kind.outcomes.values()) % KEPT_TIMES] = wall
        for name in SUMMED:
            kind.summed[name] += int(summary.get(name) or 0)
        for stage, ms in (summary.get("stages") or {}).items():
            kind.stages[stage] = kind.stages.get(stage, 0) + int(ms)

    def why(self, reason: str, queue: Claimed, due: float | None) -> str:
        """Why a worker that claimed nothing sat idle: what the claim said held back the most
        waiting rows, by the last minute's tallies; else work put off to a later moment; else the
        queue empty."""
        if reason != NOTHING:
            return reason
        if queue.claim_stopped is not None:
            return queue.claim_stopped
        held: Counter[str] = Counter()
        for kind, why in queue.held_by.items():
            if kind in self._queued:
                held[why] += self._queued[kind]
        if held:
            return f"held_{Counter(held).most_common(1)[0][0]}"
        if due is not None:
            return PUT_OFF
        return NOTHING if self._queued else EMPTY

    async def say_if_due(self, workers: int, queue: Claimed) -> None:
        if self._saying:
            return
        if self._read_at is None or self._clock() - self._since >= self._every:
            self._saying = True
            try:
                await self.say(workers, queue, line=self._read_at is not None)
            finally:
                self._saying = False

    async def _waiting(self, queue: Claimed) -> dict[str, dict[str, Any]]:
        """The kinds with rows waiting, paused or blocked, from the kept tallies, each with what
        the last claim said held it back; the waiting kinds are kept for `why`."""
        self._read_at = self._clock()
        try:
            tallies = await queue.counts_by_type()
        except Exception:
            return {}
        self._queued = {
            kind: states["queued"] for kind, states in tallies.items() if states.get("queued")
        }
        return {
            kind: {
                "queued": states.get("queued", 0),
                "paused": states.get("paused", 0),
                "blocked": states.get("blocked", 0),
                "held_by": queue.held_by.get(kind),
            }
            for kind, states in sorted(tallies.items())
            if states.get("queued") or states.get("paused") or states.get("blocked")
        }

    async def say(self, workers: int, queue: Claimed, *, line: bool = True) -> None:
        """The minute's line, when a job ran in it or work waited; the counts start again."""
        waiting = await self._waiting(queue)
        now = self._clock()
        seconds = now - self._since
        ran = {job_type: kind for job_type, kind in self._kinds.items() if kind.outcomes}
        if line and (ran or waiting):
            log.info(
                "jobs.minute",
                seconds=round(seconds, 1),
                workers=workers,
                busy_s=round(self._busy, 1),
                idle_s={reason: round(s, 1) for reason, s in sorted(self._idle.items())},
                kinds={job_type: kind.said() for job_type, kind in sorted(ran.items())},
                waiting=waiting,
            )
        if not line:
            return
        self._since = now
        self._busy = 0.0
        self._idle = {}
        # A job still running keeps its count into the next minute.
        kept = {job_type: kind.running for job_type, kind in self._kinds.items() if kind.running}
        self._kinds = {}
        for job_type, running in kept.items():
            kind = self._kind(job_type)
            kind.running = kind.peak = running

    def so_far(self) -> SoFar:
        """What this minute holds now, for the division (`jobs.pace`). Read only."""
        return SoFar(
            began=self._since,
            seconds=self._clock() - self._since,
            kinds={
                job_type: KindSoFar(
                    finished=kind.outcomes.get("done", 0),
                    # Past `KEPT_TIMES` the times are a sample of the jobs that ended.
                    wall_ms=sum(kind.times) * sum(kind.outcomes.values()) // len(kind.times),
                    peak_running=kind.peak,
                    writer_wait_ms=kind.summed["writer_wait_ms"],
                    storage_wait_ms=kind.summed["storage_wait_ms"],
                    step_wait_ms=kind.summed["step_wait_ms"],
                    model_wait_ms=kind.summed["model_wait_ms"],
                )
                for job_type, kind in self._kinds.items()
                if kind.times
            },
        )


@dataclass(frozen=True, slots=True)
class KindSoFar:
    """One job type in the minute: the time of its jobs that ended, and what they waited for."""

    finished: int
    wall_ms: int
    peak_running: int
    writer_wait_ms: int
    storage_wait_ms: int
    step_wait_ms: int
    model_wait_ms: int


@dataclass(frozen=True, slots=True)
class SoFar:
    """A minute as it stands: when it began, how long it has run, and the kinds that ended jobs."""

    began: float
    seconds: float
    kinds: Mapping[str, KindSoFar]


#: Files tallied per run before the rest are only counted, so a run's memory stays bounded.
TALLIED_FILES = 500_000

#: The files opened most, named in a run's last line.
WORST_NAMED = 3


class RunOpens:
    """Per run, how many times each file was opened, and by which job types."""

    def __init__(self, *, most: int = TALLIED_FILES) -> None:
        self._most = most
        self._runs: dict[str, dict[str, int]] = {}
        self._paths: dict[str, dict[str, str]] = {}
        self._by_kind: dict[str, dict[str, int]] = {}
        self._untallied: dict[str, int] = {}

    def add(
        self, run: str, asset_id: str | None, job_type: str, opens: int, path: str | None
    ) -> None:
        """A job of `run`'s family opened `asset_id`'s file `opens` times."""
        if not opens or asset_id is None:
            return
        kinds = self._by_kind.setdefault(run, {})
        kinds[job_type] = kinds.get(job_type, 0) + opens
        tally = self._runs.setdefault(run, {})
        if asset_id not in tally and len(tally) >= self._most:
            self._untallied[run] = self._untallied.get(run, 0) + 1
            return
        count = tally[asset_id] = tally.get(asset_id, 0) + opens
        # Only a file opened again keeps its path, so the memory follows the repeats.
        if count > 1 and path is not None:
            self._paths.setdefault(run, {})[asset_id] = path

    def said(self, run: str) -> dict[str, Any]:
        """The run's tally for its last line, and forgotten here."""
        tally = self._runs.pop(run, {})
        paths = self._paths.pop(run, {})
        kinds = self._by_kind.pop(run, {})
        untallied = self._untallied.pop(run, 0)
        if not tally:
            return {}
        counts = list(tally.values())
        worst = sorted(tally.items(), key=lambda one: (-one[1], one[0]))[:WORST_NAMED]
        return {
            "opened": {
                "once": sum(1 for one in counts if one == 1),
                "twice": sum(1 for one in counts if one == 2),
                "three_or_more": sum(1 for one in counts if one >= 3),
                "untallied": untallied,
                "by_kind": dict(sorted(kinds.items())),
                "most": [
                    {"asset_id": asset_id, "opens": count, "path": paths.get(asset_id)}
                    for asset_id, count in worst
                    if count > 1
                ],
            }
        }
