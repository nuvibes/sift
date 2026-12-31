# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the Activity screen's routes answer with: a page of work, its rows, and its passes."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from sift.kernel.attention import Cause
from sift.kernel.budget import STEP_BACK_SHARE
from sift.kernel.jobs import (
    Ending,
    JobState,
)
from sift.kernel.jobs.glance import Importing as Importing
from sift.kernel.jobs.task_state import Later as Later
from sift.kernel.jobs.task_state import NamedFolder as NamedFolder
from sift.kernel.jobs.task_state import TaskRecord
from sift.kernel.wire import HistoryDetail, HistoryPiece, MayQuoteAPath, Wire


class NamedTask(Wire):
    """One task by what it does and what it was about, for a sentence about one."""

    name: str = Field(description="What the task does, in its handler's words.")
    subject: str | None = Field(
        default=None,
        description="The file or library folder it was about, by name, or null for a task about "
        "neither and for a file this user may not see.",
    )
    subject_kind: Literal["asset", "folder"] | None = None
    subject_id: str | None = Field(
        default=None, description="Its id for the link to it, null for a folder not scanned yet."
    )


class Stopped(Wire):
    """How many jobs were stopped, and which where it was one."""

    stopped: int
    runs: int | None = Field(
        default=None,
        description="After `cancel-all`, how many runs those were, as the page counts runs, and "
        "`task` names the one where it was one; null after a cancel of one row's work.",
    )
    task: NamedTask | None = None


class FailureLine(Wire):
    """Why a family failed, in one line: the newest failed row's name, reason, file and tries."""

    name: str = Field(description="What the failed row was doing, in its handler's words.")
    reason: MayQuoteAPath = Field(
        description="Why, in plain words where the failure is a kind Sift knows, else the last "
        "line of the tool's own words."
    )
    subject: str | None = Field(
        default=None, description="The file it was on, or null for work about no one file."
    )
    attempts: int = Field(description="How many times it was tried.")


class StepSummary(Wire):
    """A top row's family, folded: what it started, counted, and the one state the row shows.

    Sent on every top row of a folded page (`GET /jobs?fold=true`) and on nothing else. The steps
    themselves are not here: they are asked for when somebody opens the row (`GET /jobs/{id}/steps`),
    so a page of fifty downloads costs fifty counts rather than four hundred rows.
    """

    count: int = Field(
        description="How many steps the top started, however deep: a download's probe and the "
        "seven steps under it are 8. The top itself is not one. A floor when `at_least` is true."
    )
    by_state: dict[str, int] = Field(
        description="The steps by state, e.g. {'done': 7, 'running': 1}. A state with no step in "
        "it is absent. Each count stops at `cap`."
    )
    at_least: bool = Field(
        description="True when a count reached `cap` and stopped, so it and `count` are floors: "
        "'1,000+ steps'. Only a whole-library pass is that big."
    )
    cap: int = Field(description="Where each count stops. See `at_least`.")
    state: JobState = Field(
        description="The ONE state the folded row shows, from its own state and every step's: "
        "failed if the top failed, else running, paused, blocked, queued in that order while "
        "anything is still to finish, else failed if a step was, else canceled if the top itself "
        "was, else done. `by_state` counts the failed ones all the while."
    )
    subject: str | None = Field(
        default=None,
        description="The file the row is about, named once: the top's own subject when it has "
        "one, else the one file its steps are all about (a download names the file it made). "
        "Null when the steps are about more than one file, or none.",
    )
    subject_id: str | None = Field(
        default=None, description="That file's id, for the link on the name. Null as `subject` is."
    )
    failure: FailureLine | None = Field(
        default=None, description="The family's newest failure, or null when nothing in it failed."
    )


class RowNames(Wire):
    """A row's lines as pieces, where a line names a file or a folder. An empty one is said by the
    row's own words, which name nothing the reader may not be shown."""

    title: list[HistoryPiece] = Field(default_factory=list)
    note: list[HistoryPiece] = Field(default_factory=list)
    reason: list[HistoryPiece] = Field(default_factory=list)
    which: list[HistoryDetail] = Field(
        default=[], description="The files or folders the line counts, at most 100 of them."
    )


class JobView(Wire):
    """One row of the dashboard: what the job is, what it is about, and how it is going.

    `subject` is the file or folder's name now, read by the payload's id: a name copied into the
    payload would be the one it had when the job was queued.
    """

    id: str
    parent_id: str | None
    type: str
    #: What this job is called on screen, from the declaration beside its handler.
    name: str
    #: The file or folder it is about, or null for whole-library work that is about no one thing.
    subject: str | None
    #: The file that name belongs to, when it is a file. What it is for is the link on a finished
    #: row: work that has ended is work whose result somebody wants to look at, and the name is the
    #: thing on the row they would reach for. Null for a folder, and null while the file is gone.
    subject_id: str | None = None
    state: JobState
    progress: float
    attempts: int
    max_attempts: int
    error: MayQuoteAPath | None
    #: What the job did, when it has something to say a progress bar cannot. Mostly absent.
    note: MayQuoteAPath | None
    #: When a job becomes eligible to be taken, as unix SECONDS, or null for one eligible now.
    run_after: int | None
    #: WHERE IT IS IN THE LINE: 1 is the next job a free worker takes. Null for anything not
    #: waiting in the line (running, finished, blocked, or waiting for its moment), because
    #: those are not positions and a nought would read as "next".
    #: Counted in the order the queue is claimed in, so it can go UP as well as down.
    position: int | None = None
    created_at: int
    updated_at: int
    #: The family folded under this row, on a folded page only (`?fold=true`); null on every other
    #: read. See `StepSummary`.
    steps: StepSummary | None = None
    #: Parked until somebody gives the password (`WaitingForPassword`): `error` is the sentence that
    #: says what is sealed, and the row offers the password field beside it. False for every other
    #: wait, which keeps its own words and its own door.
    waits_for_password: bool = False
    #: Why it failed, in one line (see `FailureLine.reason`); null for a row that did not fail.
    reason: MayQuoteAPath | None = None
    #: How a done row ended, or null where it did what it was asked: it left some of its work
    #: (`partly`), had none (`nothing_to_do`), or was about what has left the library
    #: (`no_longer_applies`). `note` says which files and why.
    ending: Ending | None = None
    #: When it starts and what it waits for, on a queued row whose moment is still ahead (its own, or
    #: the start of the quiet hours it waits for); null on every other.
    later: Later | None = None
    #: The files and folders its lines name, for the row to link; null on most.
    names: RowNames | None = None
    #: Whether it runs on only to finish what it has in hand, with a pause waiting for it.
    pausing: bool = False


class StepsOfJob(Wire):
    """A page of one top row's steps, for the row somebody opened. See `GET /jobs/{id}/steps`."""

    jobs: list[JobView] = Field(
        description="The steps in the order they were handed out, each with its own `parent_id` "
        "(so the tree can be drawn) and its own file name (so a step reads on its own)."
    )
    total: int = Field(description="How many steps there are. A floor when `at_least` is true.")
    at_least: bool = Field(description="True when the count stopped at its cap.")


class KindOfWork(Wire):
    """One kind of job in the run being watched: what is done, what is left, and how quickly."""

    done: int
    outstanding: int
    failed: int
    later: int = Field(
        default=0, description="Of `outstanding`, how many are put off to a later moment."
    )
    waiting: int | None = Field(
        default=None,
        description="Files that still need this work, counted from the library rather than from "
        "the queue, so it INCLUDES the outstanding jobs and everything that has no job yet. "
        "Null where nothing can count this kind, in which case a screen falls back to the queue.",
    )
    left_units: float = Field(
        default=0.0,
        description="How many files the outstanding jobs still have in front of them, weighed by"
        " what each has reported done. Files, not rows.",
    )
    total: int | None = Field(
        default=None,
        description="How many files want this kind of work at all, done or not, counted from the "
        "library. The denominator of a bar, and defined whether anything is running or not. Null "
        "where nothing can count it: the folder walk, which has no record of a file nobody has "
        "seen yet.",
    )
    # No rate of finished jobs is sent: a client dividing "files left" by it would be a second
    # estimate of time remaining beside the one a pass's record carries from the ledger
    # (`TaskRecord.ends`). A family with no pace yet says nothing about time.


class PartOfWork(Wire):
    """One kind of work inside a family, counted on its own: what its bar and its line say. One
    figure over two kinds (the faces and the watermarks of Identify) is a figure about neither."""

    type: str
    product: str | None = Field(
        default=None,
        description="What it makes, by the key a record's `refused` counts it under, or null.",
    )
    caption: str = Field(
        description="What one file of this work is called, declared beside its handler: 'files "
        "looked at for faces'. The job's own name where the handler declared no words."
    )
    done: int = Field(description="Files that have this work, counted from the library.")
    total: int = Field(description="Files that want this work at all, done or not.")
    on: bool = Field(
        default=True,
        description="False for a sub-task nothing starts by itself (switched off, or run only on "
        "a press) with none of its work queued: left out of its family's status, count and time "
        "left, and no word on whether it is turned off.",
    )
    paused: bool = Field(default=False, description="Whether somebody paused this sub-task.")


class RunPress(Wire):
    """One task Run now presses for a pass: its id on Tasks, and the parts of it, or all of it."""

    task: str
    parts: list[str] | None = None


class PassView(Wire):
    """One of the long passes as a whole: which job types it is, and how it stands.

    The families are declared where each handler is registered, so the screen draws whatever the
    server says the families are rather than keeping a list of its own: a list kept on the screen
    can leave a stage in no family, and a stage that takes a worker continuously is then invisible
    on the screen that answers "what is Sift doing".
    """

    label: str
    record: TaskRecord = Field(
        description="How this pass stands, the same record its task has on Tasks."
    )
    types: list[str] = Field(description="The job types this pass is.")
    parts: list[PartOfWork] = Field(
        default_factory=list,
        description="Each kind of this family's work that has a count of its own, in the order "
        "the family's types are listed; a screen drawing more than one draws each on its own line.",
    )
    task: str | None = Field(
        description="The task this pass IS on the Tasks screen, by its id (where it is run and "
        "when it runs is chosen), or null for a pass that is more than one task (Identify is "
        "faces and watermarks) or none.",
    )
    pace: str | None = Field(
        default=None,
        description="What sets the pace, in one sentence, or null: on a pass with a task running, "
        "the network share whose readers waited most of the last minute; on a pass after the "
        "read, the share whose files are read first. Each named by its library folders, two of "
        "them and the rest counted. A line of the row's own, never part of the time left.",
    )
    runs: list[RunPress] = Field(
        default=[],
        description="What Run now on this pass presses: each task, or the part of it that is this "
        "pass's, leaving out a sub-task switched off.",
    )


class Chore(Wire):
    """One piece of housekeeping on the Activity screen: what it is and how it stands.

    Beside the passes rather than among them: a pass is measured against the library, and a
    duplicate sweep or a folder pass is measured against nothing at all, so a chore's `left` counts
    runs and its row says how its last run went rather than how far through it is.
    """

    job_type: str
    label: str
    record: TaskRecord = Field(
        description="How this work stands, the same record its task has on Tasks."
    )
    task: str | None = Field(
        description="The task this chore IS on the Tasks screen, by its id, or null for work that "
        "is no task (a download, a transcode).",
    )


class RunsLeft(Wire):
    """The runs that have not ended, which Pause all, Resume all and Cancel all count."""

    unfinished: int = Field(
        description="Runs still to finish: what Cancel all reaches. A timed task's "
        "next run, placed for its moment, is not one."
    )
    paused: int = Field(
        description="Of them, the ones a pause holds some work of: what Resume all reaches."
    )
    to_pause: int = Field(
        description="Of them, the ones Pause all would hold: none held already, and no work "
        "somebody started to watch (a swap), which goes on."
    )


class JobsPage(Wire):
    jobs: list[JobView]
    total: int
    #: Every ROW the list could draw, by its own state: a step of a run counted on its own. What
    #: the bulk actions act on and say ("Clear the 1,200 canceled"), which is rows. Not the
    #: tallies above the list, which are `tallies`.
    counts: dict[str, int]
    tallies: dict[str, int] = Field(
        default={},
        description="The numbers above the list, in the one universe the list itself draws: on a "
        "folded page (`fold`), FAMILIES, each counted once under the state its folded row shows "
        "and never a step on its own; on a page of rows, the rows of the kind asked for (`type`, "
        "`older`) or of every kind. Never narrowed by `state`, so every tab reads one answer, and "
        "`all` is the states added together, so All is always their sum. Empty beside "
        "`parent_id`, whose rows no tally is drawn over.",
    )
    runs: RunsLeft | None = Field(
        default=None,
        description="The runs still to finish, whichever state or kind is asked for; null on a read "
        "that neither folds nor names a kind.",
    )
    failed_task: NamedTask | None = Field(
        default=None,
        description="The one failed run, where `tallies` counts exactly one, whichever page or "
        "state is asked for.",
    )
    #: The same tally split by kind of work, for the summary bars above the table.
    #:
    #: The whole queue, not the page: with fifty rows on screen and the queue holding tens of
    #: thousands, a count of the page is a number nobody asked for (see `counts` below).
    by_type: dict[str, dict[str, int]]
    #: What each kind in `by_type` is called on screen, from the declaration beside its handler: the
    #: choices of the list's Type narrowing, which has no row to read a name off for a kind that is
    #: not on the page in hand.
    names: dict[str, str] = Field(default={})
    #: The kinds in `by_type` this version of Sift has no handler for: rows older releases left
    #: in the table. The Type choice offers them as ONE entry, "Runs from older versions" (`?older=true`),
    #: never by their stored ids, and `names` does not name them.
    older: list[str] = Field(default=[])
    #: What each kind of job has to do IN THE CURRENT RUN, and how fast it is going.
    #:
    #: The batch, not every row the table remembers (`by_type`): everything created since the
    #: oldest unfinished, due job, so the queue draining completely starts a new one.
    work: dict[str, KindOfWork]
    #: The long passes, each with the kinds it is made of and its estimate of time left.
    families: dict[str, PassView] = Field(default={})
    #: The housekeeping beside them, in the order the screen draws it. See `Chore`.
    housekeeping: list[Chore] = Field(default=[])
    importing: Importing = Field(
        default_factory=lambda: Importing(), description="What the line over a wall says."
    )
    stepping_back: bool = Field(
        default=False,
        description="Whether fewer tasks are running than usual because somebody is using the "
        "computer (Settings > Performance). See `kernel.attention`.",
    )
    turbo_mode: bool = Field(
        default=False,
        description="Whether every task is running although somebody is using the computer, "
        "because a person pressed for turbo mode (`POST /jobs/turbo-mode`). Never true "
        "beside `stepping_back`; both are false while nobody is at the keyboard.",
    )
    step_back_share: int = Field(
        default=STEP_BACK_SHARE,
        description="The share of this device, in percent, background work keeps to while it "
        "steps back (Settings > Performance). What the leaf and the Activity line say.",
    )
    step_back_for: Cause | None = Field(
        default=None,
        description="Why Sift is in eco mode while `stepping_back` or `turbo_mode` is true: "
        "somebody at this device (input), somebody using Sift on any device (using), a video "
        "playing in Sift on any device or a Theater wall open (playing), or other programs busy "
        "(others). The first that holds, in that order.",
    )
    step_back_over: list[Literal["processor", "graphics", "memory"]] = Field(
        default_factory=list,
        description="What other programs keep busy while `step_back_for` is others: the CPU "
        "(processor), the GPU (graphics) or memory. What the leaf and the Activity line name.",
    )
    paused: bool = Field(
        default=False,
        description="Whether somebody paused the whole queue: no new task starts until Resume.",
    )
    checking_database: bool = Field(
        default=False,
        description="Whether Sift is still checking its database after a start: no task starts "
        "until it has, one a person just pressed too.",
    )
