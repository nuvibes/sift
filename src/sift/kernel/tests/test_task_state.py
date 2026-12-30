# SPDX-License-Identifier: AGPL-3.0-or-later
"""The one record of a task: which state its facts are, and what goes with each state."""

from __future__ import annotations

import pytest

from sift.kernel.jobs import Ending, JobState, LaterFor
from sift.kernel.jobs.failure_words import retry_helps
from sift.kernel.jobs.task_state import (
    Doing,
    Ends,
    Facts,
    Failed,
    HeldBy,
    HeldWork,
    Later,
    Left,
    NoEnd,
    Outcome,
    TaskRecord,
    outcome_of,
    record_of,
    together,
    with_refused,
)

pytestmark = pytest.mark.unit

PAUSED = HeldWork(by=HeldBy.PAUSED)
QUIET = HeldWork(by=HeldBy.QUIET_HOURS)
TOMORROW = Later(at=90, why=LaterFor.SCHEDULE, said="Waiting for its scheduled time.")
ENDS = Ends(quick=60, slow=120)
FAILED = Failed(runs=2, why="It broke.", retry_helps=False)


@pytest.mark.parametrize(
    ("facts", "state"),
    [
        (Facts(), Doing.IDLE),
        (Facts(waiting=3), Doing.DUE),
        (Facts(waiting=3, running=1), Doing.WORKING),
        # Between two of its tasks, or two files the read hands it, it is still at work.
        (Facts(waiting=3, going_on=True), Doing.WORKING),
        (Facts(going_on=True, left=Left(coming=9)), Doing.WORKING),
        (Facts(left=Left(coming=9, on_request=2)), Doing.IDLE),
        (Facts(waiting=3, held=QUIET), Doing.HELD),
        # Finishing the files in hand, a pause is said; quiet hours are not.
        (Facts(running=1, held=PAUSED), Doing.HELD),
        (Facts(running=1, held=QUIET), Doing.WORKING),
        (Facts(later=TOMORROW), Doing.LATER),
        (Facts(later=TOMORROW, held=PAUSED), Doing.HELD),
        (Facts(on=False, waiting=1), Doing.OFF),
        # Resume would start nothing of these, so they do not say Paused.
        (Facts(on=False, held=PAUSED), Doing.OFF),
        (Facts(ready=False, held=PAUSED), Doing.CANNOT_RUN),
        (Facts(on=False, running=1), Doing.WORKING),
        (Facts(ready=False, problem="No models."), Doing.CANNOT_RUN),
    ],
)
def test_the_state_of_some_facts(facts: Facts, state: Doing) -> None:
    assert record_of(facts).state is state


def test_a_reason_is_said_with_its_state_alone() -> None:
    """What holds a task, when it starts and when it ends each go with one state: none is left
    beside another for a screen to choose between."""
    facts = Facts(
        problem="No models.",
        held=QUIET,
        later=TOMORROW,
        running=1,
        making=("faces", "faces"),
        left=Left(queued=4, coming=5, on_request=6),
        done=10,
        ends=ENDS,
        with_the_read=ENDS,
        failed=FAILED,
    )
    working = record_of(facts)
    assert (working.held, working.later, working.problem, working.failed) == (None,) * 4
    assert (working.ends, working.with_the_read, working.on) == (ENDS, ENDS, ["faces"])
    assert (working.total, working.left.total) == (25, 15), "done and what is left are the whole"

    from dataclasses import replace

    held = record_of(replace(facts, running=0))
    assert (held.held, held.ends, held.with_the_read, held.on) == (QUIET, None, None, [])
    assert held.failed == FAILED
    due = record_of(Facts(waiting=1, ends=ENDS, with_the_read=ENDS))
    assert due.with_the_read is None, "nothing is coming, so nothing ends with the read"


def test_a_task_at_rest_is_not_up_to_date_before_its_files_are_counted() -> None:
    counting = Ends(unknown=NoEnd.COUNTING)
    assert record_of(Facts(ends=counting)).ends == counting
    assert record_of(Facts(ends=Ends(unknown=NoEnd.MEASURING))).ends is None
    assert record_of(Facts(on=False, ends=counting)).ends is None


def test_a_task_at_rest_says_what_a_run_of_it_would_take_and_no_end() -> None:
    """A press's price is known before the press; nothing counts down to it."""
    left = Left(on_request=90)
    resting = record_of(Facts(left=left, ends=ENDS))
    assert (resting.ends, resting.would_take) == (None, ENDS)
    assert record_of(Facts(ends=ENDS)).would_take is None, "with nothing left there is no run"
    assert record_of(Facts(left=left, ends=Ends(unknown=NoEnd.MEASURING))).would_take is None
    # Something else of the task is queued: that has an end of its own, these files have none.
    beside = record_of(Facts(left=left, waiting=1, ends=ENDS))
    assert (beside.state, beside.ends, beside.would_take) == (Doing.DUE, None, None)
    slower = record_of(Facts(left=left, ends=Ends(quick=90, slow=400)))
    assert together([resting, slower]).would_take == Ends(quick=90, slow=400)


def _pass(**facts: object) -> TaskRecord:
    return record_of(Facts(**facts))  # type: ignore[arg-type]


def test_passes_that_make_products_of_the_same_files_are_one_task() -> None:
    pictures = _pass(running=2, left=Left(queued=7, coming=100), done=893, ends=ENDS)
    prints = _pass(
        waiting=1, left=Left(queued=6, on_request=3), done=991, ends=Ends(quick=5, slow=9)
    )
    one = together([prints, pictures])
    assert (one.state, one.running, one.waiting) == (Doing.WORKING, 2, 1)
    assert one.left == Left(queued=7, coming=100, on_request=3)
    assert (one.done, one.total) == (890, 1000), "done is done with every one of them"
    assert one.ends == ENDS, "it ends with the last of them"
    assert together([pictures], queued=5).left.queued == 5

    unknown = _pass(waiting=1, ends=Ends(unknown=NoEnd.COUNTING))
    assert together([pictures, unknown]).ends == Ends(unknown=NoEnd.COUNTING)


def test_together_a_task_says_what_can_be_acted_on_before_what_is_at_rest() -> None:
    rest, off = _pass(failed=FAILED), _pass(on=False)
    held = _pass(held=QUIET, waiting=1, failed=FAILED)
    assert together([rest, off]).state is Doing.IDLE
    assert together([off, _pass(ready=False)]).state is Doing.CANNOT_RUN
    both = together([rest, held])
    assert (both.state, both.held, both.ends) == (Doing.HELD, QUIET, None)
    assert both.failed is not None and both.failed.runs == 4
    assert together([rest, _pass(running=1)]).failed is None, "a run under way may make it good"


def test_a_task_of_two_passes_is_paused_where_its_press_would_wait() -> None:
    held = _pass(held=PAUSED, waiting=1, ends=ENDS)
    going = _pass(running=1, waiting=2, ends=ENDS)
    assert together([held, going]).state is Doing.WORKING
    assert together([held, _pass()]).state is Doing.IDLE, "its own press would start"
    assert together([held, held]).held is None
    paused = together([held, going], paused=True)
    assert (paused.state, paused.held, paused.ends) == (Doing.HELD, PAUSED, None)


def test_together_each_products_refused_files_are_kept_apart() -> None:
    faces = with_refused(_pass(), ["faces", "watermarks"], {"faces": 4, "meaning": 1})
    meaning = with_refused(_pass(), ["meaning"], {"faces": 4, "meaning": 1})
    assert (faces.refused, meaning.refused) == ({"faces": 4}, {"meaning": 1})
    assert together([faces, meaning]).refused == {"faces": 4, "meaning": 1}


def test_a_run_that_left_some_of_its_work_is_not_done() -> None:
    assert outcome_of(JobState.DONE, None) is Outcome.DONE
    assert outcome_of(JobState.DONE, Ending.PARTLY) is Outcome.PARTLY
    assert outcome_of(JobState.FAILED, None) is Outcome.FAILED


def test_every_way_a_done_run_ends_is_an_outcome() -> None:
    assert {one.value for one in Ending} <= {one.value for one in Outcome}


def test_another_try_does_not_help_where_the_cause_is_in_the_work() -> None:
    assert retry_helps("Sift was restarted while this job was running")
    assert retry_helps("something nobody has words for")
    assert not retry_helps("FolderIsGone: folder x was removed before its scan ran")
