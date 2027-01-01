# SPDX-License-Identifier: AGPL-3.0-or-later
"""A test that runs past its limit ends its process, with every thread's stack printed first.

The limit is for a hang, not a stopwatch: `time_limit` in the project file for every test, and a
line of `time_limits` ("<test file> <seconds>") for each file allowed longer. It covers a test's
set-up, its call and its tear-down. The watchdog is the standard library's, which needs no turn of the interpreter:
a test stuck inside a call that never gives the interpreter up is ended like any other.

The process ends without clean-up. Under `-n` that is one worker: it writes the stacks where the
run can read them, and the run names the test as timed out with them, never runs it again, and
removes the folder the worker left. With no workers the stacks go to standard error.
"""

from __future__ import annotations

import faulthandler
import os
import shutil
import sys
import time
from collections.abc import Generator
from pathlib import Path
from typing import Final

import pytest

#: The setting that is every test's limit, and the one that lists the files allowed longer.
NAME = "time_limit"
LONGER = "time_limits"
#: How pytest names a setting of one value a line.
_LINES: Final = "linelist"
#: The longer limits by test file, read once.
_LONGER = pytest.StashKey[dict[str, float]]()
#: Where each worker says what it is running, for the process that outlives it.
_ARMED = pytest.StashKey[Path]()
#: Where the stacks go: a worker's own file beside its note, else the run's standard error as it
#: was before any test's output was captured.
_STACKS = pytest.StashKey[int]()
#: What a worker's file of stacks is called after its note.
_STACKS_SUFFIX = ".stacks"
#: The tests that ran past their limit, with the limit, and the folders their workers left.
_TIMED_OUT = pytest.StashKey[dict[str, float]]()
_LEFT = pytest.StashKey[list[Path]]()


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addini(NAME, "Seconds a test may take, set-up and tear-down included.", default="0")
    parser.addini(LONGER, "A test file and its tests' own limit, a line each.", _LINES)


def longer(lines: list[str]) -> dict[str, float]:
    """The files allowed longer, by their path from the top of the tree."""
    found = {}
    for line in lines:
        path, _, seconds = line.rpartition(" ")
        found[path.strip()] = float(seconds)
    return found


def limit_of(item: pytest.Item) -> float:
    """A test's limit in seconds: its file's own, else the project's. None at all is 0."""
    path = item.nodeid.partition("::")[0]
    return item.config.stash[_LONGER].get(path, float(item.config.getini(NAME) or 0))


def _is_worker(config: pytest.Config) -> bool:
    return hasattr(config, "workerinput")


def pytest_configure(config: pytest.Config) -> None:
    config.stash[_LONGER] = longer(config.getini(LONGER))
    if _is_worker(config):
        folder = Path(config.workerinput[NAME])  # type: ignore[attr-defined]
        note = folder / str(config.workerinput["workerid"])  # type: ignore[attr-defined]
        config.stash[_ARMED] = note
        stacks = note.with_name(note.name + _STACKS_SUFFIX)
        config.stash[_STACKS] = os.open(stacks, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
        return
    config.stash[_STACKS] = os.dup(sys.__stderr__.fileno() if sys.__stderr__ else 2)
    config.stash[_TIMED_OUT] = {}
    config.stash[_LEFT] = []


def pytest_unconfigure(config: pytest.Config) -> None:
    faulthandler.cancel_dump_traceback_later()
    if _STACKS in config.stash:
        os.close(config.stash[_STACKS])
        del config.stash[_STACKS]


@pytest.hookimpl(wrapper=True, trylast=True)
def pytest_runtest_protocol(item: pytest.Item) -> Generator[None, object, object]:
    seconds = limit_of(item)
    if seconds <= 0:
        return (yield)
    armed = item.config.stash.get(_ARMED, None)
    if armed is not None:
        armed.write_text(f"{time.time()}\t{seconds}\t{item.nodeid}", encoding="utf-8", newline="\n")
    faulthandler.dump_traceback_later(seconds, file=item.config.stash[_STACKS], exit=True)
    try:
        return (yield)
    finally:
        faulthandler.cancel_dump_traceback_later()
        if armed is not None:
            armed.write_text("", encoding="utf-8", newline="\n")


# ------------------------------------------------------------------ the process that outlives it


def _folder(config: pytest.Config) -> Path:
    return Path(config._tmp_path_factory.getbasetemp()) / "time-limit"  # type: ignore[attr-defined]


# The two hooks below are the worker plugin's: optional, so a run with it off still starts.
@pytest.hookimpl(optionalhook=True)
def pytest_configure_node(node: object) -> None:
    """Tell each worker where to say what it is running."""
    folder = _folder(node.config)  # type: ignore[attr-defined]
    folder.mkdir(parents=True, exist_ok=True)
    node.workerinput[NAME] = str(folder)  # type: ignore[attr-defined]


def _ran_out(config: pytest.Config, nodeid: str) -> tuple[float, Path] | None:
    """The limit a dead worker's test ran out of, and the worker's note; None for another death."""
    for note in sorted(_folder(config).glob("gw*")):
        if note.name.endswith(_STACKS_SUFFIX):
            continue
        started, _, rest = note.read_text(encoding="utf-8").partition("\t")
        seconds, _, running = rest.partition("\t")
        if running == nodeid and time.time() - float(started) >= float(seconds):
            return float(seconds), note
    return None


@pytest.hookimpl(tryfirst=True, optionalhook=True)
def pytest_handlecrashitem(crashitem: str, report: pytest.TestReport, sched: object) -> None:
    """A worker that died at a test's limit: say so, and leave nothing to run it again."""
    config: pytest.Config = sched.config  # type: ignore[attr-defined]
    found = _ran_out(config, crashitem)
    if found is None:
        return
    seconds, note = found
    config.stash[_TIMED_OUT][crashitem] = seconds
    config.stash[_LEFT].append(_folder(config).parent / f"popen-{note.name}")
    stacks = note.with_name(note.name + _STACKS_SUFFIX)
    said = stacks.read_text(encoding="utf-8", errors="replace") if stacks.is_file() else ""
    note.unlink()
    report.longrepr = (
        f"timed out: {crashitem} ran past its limit of {seconds:g} s, and its worker was ended. "
        f"A hang is not run again. Every thread's stack as it ended:\n\n{said}"
    )
    # What the rerun plugin reads to decide: none are left for this one.
    reruns = getattr(config, "failures_db", None)
    if reruns is not None:
        reruns.set_test_reruns(crashitem, 0)


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    """Each test that ran past its limit, and the folder its worker left, which goes with the run:
    a worker ended at a limit removed nothing."""
    config = terminalreporter.config
    for nodeid, seconds in config.stash.get(_TIMED_OUT, {}).items():
        terminalreporter.write_line(f"timed out: {nodeid} after {seconds:g} s", red=True)
    for left in config.stash.get(_LEFT, []):
        if left.is_dir():
            shutil.rmtree(left, ignore_errors=True)
            terminalreporter.write_line(
                f"time limit: removed {left}, left by a worker that was ended"
            )
