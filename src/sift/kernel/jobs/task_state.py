# SPDX-License-Identifier: AGPL-3.0-or-later
"""How one task stands: the one record every screen prints, decided here and nowhere else.

What a screen says of a state is the screen's; what the state is, how much is left and when it
ends are read from here, so two screens can't answer the same question by two rules."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

from pydantic import Field

from sift.kernel.jobs.failure_words import in_plain_words
from sift.kernel.jobs.queue_rows import Ending, JobState, TaskRun
from sift.kernel.jobs.run_records import RunRecord, own_part
from sift.kernel.jobs.schedules import LaterFor
from sift.kernel.wire import MayQuoteAPath, Wire

if TYPE_CHECKING:
    from sift.kernel.access import Viewer


class Doing(StrEnum):
    """What a task is doing. Each value is one answer, with its reason beside it."""

    WORKING = "working"
    DUE = "due"
    LATER = "later"
    HELD = "held"
    IDLE = "idle"
    OFF = "off"
    CANNOT_RUN = "cannot_run"


class HeldBy(StrEnum):
    """What keeps a task's waiting work from starting."""

    PAUSED = "paused"
    QUIET_HOURS = "quiet_hours"
    WINDOW = "window"
    BENCHMARK = "benchmark"
    DATABASE_CHECK = "database_check"
    NO_ROOM = "no_room"
    PASSWORD = "password"  # noqa: S105 (a reason, not a secret)
    OTHER_TASKS = "other_tasks"


class NoEnd(StrEnum):
    """Why nothing can say when a task's work ends."""

    COUNTING = "counting"
    FIRST_FILES = "first_files"
    MEASURING = "measuring"
    STALLED = "stalled"
    A_PERSON = "a_person"
    NOT_PRICED = "not_priced"


class Outcome(StrEnum):
    """How a run ended."""

    DONE = "done"
    PARTLY = "partly"
    NOTHING_TO_DO = "nothing_to_do"
    NO_LONGER_APPLIES = "no_longer_applies"
    FAILED = "failed"
    CANCELED = "canceled"


def outcome_of(state: JobState, ending: Ending | None) -> Outcome:
    """How a finished run ended, from its row."""
    return Outcome(state.value if ending is None else ending.value)


class NamedFolder(Wire):
    """A library folder a row names."""

    id: str | None = Field(
        default=None, description="The folder's id for the link to it, null before its first scan."
    )
    name: str


class Later(Wire):
    """When waiting work starts, where that is a moment of its own, and what it waits for."""

    at: int = Field(description="The moment it may start, as unix seconds; the soonest of several.")
    why: LaterFor = Field(
        description="`schedule`: its schedule's next run. `quiet_hours`: when they begin. `settling`: it runs once the changes that "
        "asked for it have stopped, and `at` moves while they go on. `put_off`: it was put off, or "
        "is tried again, for the reason in `said`."
    )
    said: str = Field(description="What it waits for, in one sentence, with no time in it.")
    folders: list[NamedFolder] = Field(
        default_factory=list,
        description="The library folders that do not answer, where all of it waits for them.",
    )


class HeldWork(Wire):
    """What keeps waiting work from starting."""

    by: HeldBy
    opens: str | None = Field(
        default=None, description="For `window`, the hour it opens, HH:MM, where it is known."
    )
    tasks: list[str] = Field(
        default_factory=list, description="For `other_tasks`, the tasks ahead of it, by name."
    )
    room: str | None = Field(
        default=None, description="For `no_room`, how much has to be free on the disk, in words."
    )


class Left(Wire):
    """What a task still has to do, in files (in runs, for a task that is not files). The three
    are apart, and together they are all of it."""

    queued: int = Field(default=0, description="What a task is queued or running for.")
    coming: int = Field(
        default=0,
        description="What is handed out by itself later: files not read yet, and files a run going "
        "over the library has yet to reach.",
    )
    on_request: int = Field(default=0, description="What starts only when somebody runs the task.")

    @property
    def total(self) -> int:
        return self.queued + self.coming + self.on_request


class Ends(Wire):
    """When some work ends: a range in seconds from now, or the one reason there is none."""

    quick: int | None = None
    slow: int | None = None
    unknown: NoEnd | None = None


class Failed(Wire):
    """The failed runs a person can still act on."""

    runs: int
    why: MayQuoteAPath | None = Field(description="Why the newest of them failed, in plain words.")
    retry_helps: bool = Field(
        description="Whether running it again may end another way: no for a failure of a kind that "
        "stays (a file that is damaged)."
    )


class LastRun(Wire):
    """How a task's last run ended."""

    ended_at: int = Field(description="When it ended, in seconds since the epoch.")
    seconds: int | None = Field(description="How long it took, or null where that is not known.")
    outcome: Outcome
    said: MayQuoteAPath | None = Field(
        default=None,
        description="What it did in its own sentence, or why it failed; null where it said nothing.",
    )


def last_run_of(run: TaskRun) -> LastRun | None:
    """A finished run of one job and what it started, or None while it goes."""
    if run.finished_at is None:
        return None
    return LastRun(
        ended_at=run.finished_at,
        seconds=run.seconds,
        outcome=outcome_of(run.state, run.ending),
        said=run.note if run.error is None else in_plain_words(run.error),
    )


def last_of_pass(run: RunRecord | None, products: Sequence[str] = ()) -> LastRun | None:
    """How a pass's last run ended, from the work ledger, or None for none finished: of one shared
    with other tasks, the part of it that made these `products`."""
    if run is None or run.finished_at is None:
        return None
    # A run stopped part way is canceled, never done.
    outcome = Outcome.DONE
    if run.stopped:
        outcome = Outcome.CANCELED
    elif run.jobs_failed and not run.jobs_done:
        outcome = Outcome.FAILED
    began, ended = own_part(run.spans, products) or (None, run.finished_at)
    seconds = run.seconds if began is None else ended - began
    return LastRun(ended_at=ended, seconds=seconds, outcome=outcome)


class TaskRecord(Wire):
    """One task as it stands, the same on every screen."""

    state: Doing = Field(
        description="`working`: under way. `due`: queued, and next to start. `later`: starts at a "
        "moment of its own (`later`). `held`: kept from starting (`held`). `idle`: nothing it would "
        "start by itself now; `left` says what waits. `off`: turned off. `cannot_run`: this device "
        "can't run it (`problem`)."
    )
    held: HeldWork | None = None
    later: Later | None = None
    problem: str | None = Field(
        default=None, description="Why it can't run here, in its feature's own words, or null."
    )
    on: list[str] = Field(
        default_factory=list, description="What its running tasks are making, by product key."
    )
    running: int = Field(default=0, description="How many of its tasks are running now.")
    waiting: int = Field(default=0, description="How many of its tasks are queued and due.")
    left: Left = Field(default_factory=Left)
    done: int = Field(default=0, description="Files that have this work, counted.")
    total: int = Field(default=0, description="`done` and all of `left`: every file that wants it.")
    refused: dict[str, int] = Field(
        default_factory=dict,
        description="Files this work was tried on and can't be done for, by product key: in no "
        "part of `left`, `done` or `total`. Counted as this user sees the library.",
    )
    ends: Ends | None = Field(
        default=None,
        description="When what is queued ends, or null where nothing counts down to an end. On an "
        "`idle` task only `counting`: what it has left is not known yet.",
    )
    would_take: Ends | None = Field(
        default=None,
        description="On an `idle` task with files left, how long a run of it would take, or null "
        "where that is not known.",
    )
    with_the_read: Ends | None = Field(
        default=None,
        description="While the scan has files still to bring, when the last of those is done too: "
        "never before the scan is. Null with none to come from it.",
    )
    last: LastRun | None = None
    failed: Failed | None = None


@dataclass(frozen=True, slots=True)
class Facts:
    """What is known of a task at one moment, before any of it is judged."""

    on: bool = True
    ready: bool = True
    problem: str | None = None
    held: HeldWork | None = None
    later: Later | None = None
    running: int = 0
    waiting: int = 0
    #: Whether its run goes on between two of its tasks: more of its files are on their way.
    going_on: bool = False
    making: Sequence[str] = ()
    left: Left = field(default_factory=Left)
    done: int = 0
    ends: Ends | None = None
    with_the_read: Ends | None = None
    last: LastRun | None = None
    failed: Failed | None = None


def _doing(facts: Facts) -> Doing:
    paused = facts.held is not None and facts.held.by is HeldBy.PAUSED
    if paused and (facts.running or (facts.on and facts.ready)):
        # Said while it finishes the files in hand, too: nothing new of it starts. One turned off,
        # or not able to run here, says that: Resume would start nothing.
        return Doing.HELD
    if facts.running:
        return Doing.WORKING
    if not facts.on:
        return Doing.OFF
    if not facts.ready:
        return Doing.CANNOT_RUN
    if facts.held is not None:
        return Doing.HELD
    if facts.later is not None:
        return Doing.LATER
    if facts.going_on:
        return Doing.WORKING
    return Doing.DUE if facts.waiting else Doing.IDLE


#: The states with an end to count down to.
_ENDING = frozenset({Doing.WORKING, Doing.DUE})


def record_of(facts: Facts) -> TaskRecord:
    """The record: the state, and only what goes with it. A reason is there with its state alone,
    and an end only where something counts down to it."""
    state = _doing(facts)
    # Of files only a press starts, none has begun: nothing counts down to their end.
    begun = not 0 < facts.left.total == facts.left.on_request
    timed = state in _ENDING
    # At rest only as far as is counted: nothing says up to date before the count has landed.
    priced = facts.ends is not None and facts.ends.unknown is None
    counting = facts.ends is not None and facts.ends.unknown is NoEnd.COUNTING
    return TaskRecord(
        state=state,
        held=facts.held if state is Doing.HELD else None,
        later=facts.later if state is Doing.LATER else None,
        problem=facts.problem if state is Doing.CANNOT_RUN else None,
        on=sorted(set(facts.making)) if facts.running else [],
        running=facts.running,
        waiting=facts.waiting,
        left=facts.left,
        done=facts.done,
        total=facts.done + facts.left.total,
        ends=facts.ends if (timed and begun) or (counting and state is Doing.IDLE) else None,
        would_take=facts.ends if state is Doing.IDLE and facts.left.total and priced else None,
        with_the_read=facts.with_the_read if timed and facts.left.coming else None,
        last=facts.last,
        failed=facts.failed if not timed else None,
    )


#: Of several records together, the one state said: work under way before work that waits, and
#: what somebody could act on before what is at rest.
_FIRST = (
    Doing.WORKING,
    Doing.DUE,
    Doing.HELD,
    Doing.LATER,
    Doing.IDLE,
    Doing.CANNOT_RUN,
    Doing.OFF,
)


def _last_to_end(ends: Sequence[Ends | None]) -> Ends | None:
    """The end of several pieces of work: the last one's; unknown while any one's is."""
    known = [one for one in ends if one is not None]
    if not known:
        return None
    unknown = next((one.unknown for one in known if one.unknown is not None), None)
    if unknown is not None:
        return Ends(unknown=unknown)
    return Ends(
        quick=max(one.quick or 0 for one in known), slow=max(one.slow or 0 for one in known)
    )


def together(
    records: Sequence[TaskRecord],
    *,
    paused: bool = False,
    queued: int | None = None,
    last: LastRun | None = None,
) -> TaskRecord:
    """Several passes that make products of the same files, as the one task they are: a file is
    done when every one of them is done with it, so the files left are the most any one has left.
    `queued` is the files with a task, each once, where that was counted. `paused` is whether a
    press of the task would wait for Resume: one pass of it paused beside another that is not
    leaves the task as the other stands."""
    by_pause = [one for one in records if one.held and one.held.by is HeldBy.PAUSED]
    others = [one for one in records if one not in by_pause]
    standing = (by_pause if paused else others) or records
    first = min(standing, key=lambda one: _FIRST.index(one.state))
    if first in by_pause and not paused:
        first = first.model_copy(update={"state": Doing.IDLE, "held": None})
    timed = [] if paused else [one for one in records if one.state in _ENDING]
    left = Left(
        queued=max(one.left.queued for one in records) if queued is None else queued,
        coming=max(one.left.coming for one in records),
        on_request=max(one.left.on_request for one in records),
    )
    whole = max(one.total for one in records)
    failed = [one.failed for one in records if one.failed is not None]
    refused: dict[str, int] = {}
    for one in records:
        refused |= one.refused
    return first.model_copy(
        update={
            "on": sorted({key for one in records for key in one.on}),
            "running": sum(one.running for one in records),
            "waiting": sum(one.waiting for one in records),
            "left": left,
            "done": max(0, whole - left.total),
            "total": max(whole, left.total),
            "refused": refused,
            "ends": _last_to_end([one.ends for one in timed]),
            "would_take": None if timed else _last_to_end([one.would_take for one in records]),
            "with_the_read": _last_to_end(
                [one.with_the_read or one.ends for one in timed]
                if any(one.with_the_read for one in timed)
                else []
            ),
            "last": last,
            "failed": None
            if timed or not failed
            else failed[0].model_copy(
                update={
                    "runs": sum(one.runs for one in failed),
                    "retry_helps": any(one.retry_helps for one in failed),
                }
            ),
        }
    )


@dataclass(frozen=True, slots=True)
class Standings:
    """Every pass's and every chore's record, all from one reading: what both screens print."""

    passes: Mapping[str, TaskRecord]
    chores: Mapping[str, TaskRecord]


#: How many files each product was tried on and can't be made for, as one user sees the library.
Refused = Callable[["Viewer"], Awaitable[Mapping[str, int]]]


def with_refused(
    record: TaskRecord, products: Sequence[str], refused: Mapping[str, int]
) -> TaskRecord:
    """The record with what this user is told its `products` could not be made for."""
    mine = {key: refused[key] for key in products if refused.get(key)}
    return record.model_copy(update={"refused": mine}) if mine else record
