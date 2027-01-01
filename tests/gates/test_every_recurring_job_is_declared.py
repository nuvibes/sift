# SPDX-License-Identifier: AGPL-3.0-or-later
from __future__ import annotations

import ast
import importlib
import textwrap
from pathlib import Path

import pytest

import sift.main  # noqa: F401
from sift.kernel.jobs.schedules import registered_schedules

pytestmark = [pytest.mark.gate, pytest.mark.unit]

_ENQUEUERS = frozenset({"enqueue", "enqueue_child", "enqueue_when_settled"})

NOT_A_SCHEDULE: dict[str, str] = {
    "face_subscription_check": (
        "one address's check, placed at random within the hour after the daily run of the "
        "scheduled task that queues it, so many installations do not ask at once; it never "
        "queues itself again"
    ),
}

COMPUTED_AND_NOT_A_SCHEDULE: dict[str, str] = {
    "kernel/jobs/clock.py": (
        "the one scheduler of every timed task. The type it queues is read off a DECLARED task "
        "(`registered_schedules`, filtered to those with an interval), so everything it puts on a "
        "clock is a scheduled task by construction: there is nothing undeclared for it to queue"
    ),
}


_THE_MECHANISM = "kernel/jobs/queue_enqueue.py"


def _source_root() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "src" / "sift"
        if candidate.is_dir():
            return candidate
    raise AssertionError("could not find src/sift from the test file")


def delayed_enqueues(source: str) -> tuple[set[str], int]:
    names: set[str] = set()
    unreadable = 0
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        function = node.func
        called = (
            function.attr
            if isinstance(function, ast.Attribute)
            else function.id
            if isinstance(function, ast.Name)
            else None
        )
        if called not in _ENQUEUERS:
            continue
        if not any(keyword.arg == "run_after" for keyword in node.keywords):
            continue
        first = node.args[0]
        if isinstance(first, ast.Name):
            names.add(first.id)
        elif isinstance(first, ast.Attribute):
            names.add(first.attr)
        else:
            unreadable += 1
    return names, unreadable


def _module_name(path: Path) -> str:
    return ".".join(path.relative_to(_source_root().parent).with_suffix("").parts)


def _delayed_across_the_tree() -> tuple[dict[str, str], list[str]]:
    root = _source_root()
    found: dict[str, str] = {}
    computed: list[str] = []
    for path in sorted(root.rglob("*.py")):
        where = str(path.relative_to(root)).replace("\\", "/")
        if "tests" in path.parts or where == _THE_MECHANISM:
            continue
        names, unreadable = delayed_enqueues(path.read_text(encoding="utf-8"))
        if not names and not unreadable:
            continue
        module = importlib.import_module(_module_name(path))
        for name in sorted(names):
            value = getattr(module, name, None)
            if isinstance(value, str):
                found[value] = where
            else:
                computed.append(where)
        if unreadable:
            computed.append(where)
    return found, sorted(set(computed))


@pytest.mark.regression
def test_every_delayed_job_type_is_a_declared_schedule() -> None:
    delayed, _computed = _delayed_across_the_tree()
    declared = {task.job_type for task in registered_schedules().values()}
    undeclared = sorted(
        f"{job_type}  (queued from {where})"
        for job_type, where in delayed.items()
        if job_type not in declared and job_type not in NOT_A_SCHEDULE
    )

    assert not undeclared, (
        "\nThese job types are queued with a time on them and no scheduled task declares them.\n\n"
        "Work that runs on a clock without anybody pressing it has to be visible on the Scheduled\n"
        "tasks screen, or it is a thing Sift does that nobody can see, switch off or find out the\n"
        "next run of. Declare it with `register_schedule`, or name it in NOT_A_SCHEDULE with the\n"
        "reason waiting is not the same as recurring.\n\n  " + "\n  ".join(undeclared) + "\n"
    )


@pytest.mark.regression
def test_nothing_delayed_is_queued_by_a_name_this_cannot_read() -> None:
    _delayed, computed = _delayed_across_the_tree()
    unread = [where for where in computed if where not in COMPUTED_AND_NOT_A_SCHEDULE]

    assert not unread, (
        "\nThese files queue a delayed job whose type this check cannot resolve, so the check\n"
        "above passed over them without looking. Either enqueue a named constant, or say in\n"
        "COMPUTED_AND_NOT_A_SCHEDULE why what is queued there is not a recurring task.\n\n  "
        + "\n  ".join(unread)
        + "\n"
    )


def test_the_excuses_are_all_still_delayed_job_types() -> None:
    delayed, computed = _delayed_across_the_tree()
    stale = sorted(set(NOT_A_SCHEDULE) - set(delayed))
    assert not stale, f"nothing queues these with a delay any more: {stale}"
    forgotten = sorted(set(COMPUTED_AND_NOT_A_SCHEDULE) - set(computed))
    assert not forgotten, f"these files no longer queue a computed delayed job: {forgotten}"


PROCESS_LOOPS: dict[str, str] = {
    "db.log_keeper": "folds the write-ahead log while the process lives",
    "db.statistics_keeper": "keeps the database's own statistics fresh",
    "db.statistics_owed": "the same, once, when a start ran no schema step",
    "insights.rollup": "a derived count whose only right time is soon",
    "tasks.keep_awake": "holds the computer awake while work runs",
    "performance.when_quiet": "looks for a quiet moment to measure in",
    "settings.applier": "puts a changed setting onto the running process",
    "boot.after_ready": "the work a start leaves until the first page is served",
    "client.files": "lists the client's files once",
    "jobs.say_time_left": "says the time left while a run lives",
    "organize.keep_going": "settles the moves a stop left",
}

_COMPOSITION_ROOT = "wiring/lifespan.py"


def loops_started(source: str) -> dict[str, int]:
    found: dict[str, int] = {}
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr != "create_task":
            continue
        for keyword in node.keywords:
            if (
                keyword.arg == "name"
                and isinstance(keyword.value, ast.Constant)
                and isinstance(keyword.value.value, str)
            ):
                found[keyword.value.value] = node.lineno
    return found


def unlisted_loops(started: dict[str, int]) -> list[str]:
    unlisted = []
    for name, line in sorted(started.items()):
        if name not in PROCESS_LOOPS:
            unlisted.append(f"{name} ({_COMPOSITION_ROOT}:{line}) is not in PROCESS_LOOPS")
    return unlisted


@pytest.mark.regression
def test_every_loop_the_process_starts_says_why_it_is_no_task() -> None:
    source = (_source_root() / _COMPOSITION_ROOT).read_text(encoding="utf-8")
    unlisted = unlisted_loops(loops_started(source))
    assert not unlisted, (
        "\nThese run on a clock inside the process, and nothing says why they are not scheduled\n"
        "tasks. Work on a clock that is not a job is invisible to the Scheduled tasks screen and to\n"
        "the check above, so either make it a task, or say in PROCESS_LOOPS why it is none.\n\n  "
        + "\n  ".join(unlisted)
        + "\n"
    )


def test_every_listed_loop_is_still_started() -> None:
    source = (_source_root() / _COMPOSITION_ROOT).read_text(encoding="utf-8")
    stale = sorted(set(PROCESS_LOOPS) - set(loops_started(source)))
    assert not stale, f"the process no longer starts these: {stale}"


def test_the_loop_check_refuses_an_unlisted_loop() -> None:
    source = textwrap.dedent("""
        folding = asyncio.create_task(keep_the_log_folded(db, stop), name="db.log_keeper")
        nightly = asyncio.create_task(back_up_every_night(db, stop), name="backup.nightly")
        adder = asyncio.create_task(insights.keep_the_days_added_up(db, stop), name="insights.rollup")
        worker = asyncio.create_task(self._work(n, stop), name=f"jobs.worker.{n}")
    """)
    started = loops_started(source)
    assert set(started) == {"db.log_keeper", "backup.nightly", "insights.rollup"}
    assert unlisted_loops(started) == [
        f"backup.nightly ({_COMPOSITION_ROOT}:3) is not in PROCESS_LOOPS"
    ]


def test_the_check_sees_a_delayed_enqueue_and_ignores_an_ordinary_one() -> None:
    source = textwrap.dedent("""
        await queue.enqueue(BACKUP_RUN, run_after=later)
        await queue.enqueue(THUMBNAIL, {"asset_id": one})
        await context.enqueue_child(jobs.SCAN_SETTLE, run_after=soon)
        await queue.enqueue(f"build_{suffix}", run_after=tonight)
    """)
    names, unreadable = delayed_enqueues(source)
    assert names == {"BACKUP_RUN", "SCAN_SETTLE"}
    assert unreadable == 1
