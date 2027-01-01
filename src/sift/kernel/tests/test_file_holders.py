# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which programs hold a file open: asked of Windows, bounded in time, never raising."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from structlog.testing import capture_logs

from sift.kernel import file_holders
from sift.kernel.file_holders import Holder, described, started_at, who_holds
from sift.testing.eventually import EVENTUALLY_SECONDS, until

pytestmark = pytest.mark.unit

on_windows = pytest.mark.skipif(sys.platform != "win32", reason="the Restart Manager is Windows'")

#: Holds the file named on its command line open, says its own process id, waits for its input.
_HOLD = (
    "import os, sys\n"
    "held = open(sys.argv[1], 'rb')\n"
    "print(os.getpid(), flush=True)\n"
    "sys.stdin.read()\n"
)


@on_windows
async def test_a_file_held_by_a_child_names_the_child(tmp_path: Path) -> None:
    held = tmp_path / "held.mp4"
    held.write_bytes(b"\0" * 1024)
    child = await asyncio.to_thread(
        subprocess.Popen,
        [sys.executable, "-c", _HOLD, str(held)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout is not None
        # The interpreter that holds it, which a launcher may have started in its turn.
        holder_pid = int(await asyncio.to_thread(child.stdout.readline))
        found = await who_holds(held)
    finally:
        assert child.stdin is not None
        child.stdin.close()
        await asyncio.to_thread(child.wait, 30)
        assert child.stdout is not None
        child.stdout.close()

    assert found is not None
    mine = [one for one in found if one.pid == holder_pid]
    assert mine, found
    assert mine[0].program.lower() == "python.exe"
    assert mine[0].ours, "a process this one started is Sift's own"


@on_windows
async def test_a_file_nobody_holds_has_no_holders(tmp_path: Path) -> None:
    free = tmp_path / "free.mp4"
    free.write_bytes(b"\0" * 1024)

    assert await who_holds(free) == []


async def test_an_answer_slower_than_the_limit_is_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    let_go = threading.Event()
    answered = threading.Event()

    def slow(path: Path) -> list[Holder]:
        let_go.wait(EVENTUALLY_SECONDS)
        answered.set()
        return []

    monkeypatch.setattr(file_holders, "_WINDOWS", True)
    monkeypatch.setattr(file_holders, "_ask", slow)
    again = who_holds(tmp_path / "slow.mp4", limit=0.2)
    try:
        assert await who_holds(tmp_path / "slow.mp4", limit=0.2) is None
        assert not answered.is_set(), "the limit ended the wait, not the answer"
        # A question still unanswered is not asked again: the second returns on its first step.
        with pytest.raises(StopIteration) as returned:
            again.send(None)
        assert returned.value.value is None
    finally:
        again.close()
        let_go.set()
        await until(lambda: not file_holders._overdue.is_set(), "the overdue question ended")


async def test_a_failure_is_unknown_and_said_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing(path: Path) -> list[Holder]:
        raise OSError(5, "Access is denied")

    monkeypatch.setattr(file_holders, "_WINDOWS", True)
    monkeypatch.setattr(file_holders, "_ask", failing)
    monkeypatch.setattr(file_holders, "_said_failure", False)
    with capture_logs() as logs:
        assert await who_holds(tmp_path / "a.mp4") is None
        assert await who_holds(tmp_path / "b.mp4") is None

    said = [entry for entry in logs if entry["event"] == "file_holders.unknown"]
    assert len(said) == 1
    assert said[0]["log_level"] == "debug"


async def test_off_windows_the_answer_is_unknown_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[Path] = []

    def answering(path: Path) -> list[Holder]:
        asked.append(path)
        return []

    monkeypatch.setattr(file_holders, "_WINDOWS", False)
    monkeypatch.setattr(file_holders, "_ask", answering)

    assert await who_holds(tmp_path / "a.mp4") is None
    assert asked == []


def test_holders_are_described_by_program_and_process() -> None:
    assert described(None) == "unknown"
    assert described([]) == "none"
    assert (
        described([Holder(41, "ffmpeg.exe", ours=True), Holder(7, "Viewer.exe", ours=False)])
        == "ffmpeg.exe 41 (Sift); Viewer.exe 7"
    )


async def test_a_question_waiting_behind_another_is_unknown_and_marks_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(file_holders, "_WINDOWS", True)
    file_holders._asking.acquire()
    try:
        assert await who_holds(tmp_path / "a.mp4", limit=0.1) is None
        # Past the waiting question's own wait for its turn.
        await asyncio.sleep(0.3)
    finally:
        file_holders._asking.release()

    assert not file_holders._overdue.is_set(), "only a question put and unanswered is overdue"


class _Calls:
    """Stand-in Windows calls, each answering what it is given, and the names called in order."""

    def __init__(self, **answers: int) -> None:
        self.answers = answers
        self.called: list[str] = []

    def __getattr__(self, name: str) -> Any:
        def call(*_: Any) -> int:
            self.called.append(name)
            return self.answers.get(name, 0)

        return call


@on_windows
@pytest.mark.parametrize("refusing", ["RmStartSession", "RmRegisterResources", "RmGetList"])
def test_a_refusal_of_the_restart_manager_is_raised_and_its_session_ended(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, refusing: str
) -> None:
    calls = _Calls(**{refusing: 5})
    monkeypatch.setattr(file_holders, "_api", lambda: {"rstrtmgr": calls})

    with pytest.raises(OSError, match=refusing):
        file_holders._ask(tmp_path / "a.mp4")

    assert ("RmEndSession" in calls.called) is (refusing != "RmStartSession")


@on_windows
def test_a_process_windows_will_not_open_is_named_as_the_restart_manager_names_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(file_holders, "_api", lambda: {"kernel32": _Calls(OpenProcess=0)})

    assert file_holders._facts(5) is None
    assert file_holders._holder(5, "Viewer") == Holder(5, "Viewer", ours=False)


@on_windows
def test_a_process_that_says_nothing_has_no_parent_no_start_and_no_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    kernel32 = _Calls(OpenProcess=7, QueryFullProcessImageNameW=0, GetProcessTimes=0)
    ntdll = _Calls(NtQueryInformationProcess=-1)
    monkeypatch.setattr(file_holders, "_api", lambda: {"kernel32": kernel32, "ntdll": ntdll})

    assert file_holders._facts(5) == (0, 0, "")
    assert "CloseHandle" in kernel32.called


@pytest.mark.parametrize(
    ("known", "ours"),
    [
        ({}, False),
        ({20: (99, 50, "launcher.exe")}, False),
        ({20: (999, 200, "launcher.exe")}, False),
        ({20: (21, 50, "a.exe"), 21: (22, 40, "b.exe"), 22: (23, 30, "c.exe")}, False),
    ],
    ids=["gone", "parent-unknown", "parent-younger-than-child", "too-far-up"],
)
def test_a_holder_is_ours_only_through_parents_older_than_it(
    monkeypatch: pytest.MonkeyPatch, known: dict[int, tuple[int, int, str]], ours: bool
) -> None:
    monkeypatch.setattr(file_holders, "_facts", known.get)
    monkeypatch.setattr(file_holders, "_GENERATIONS", 3)

    assert file_holders._descends_from_us(10, (20, 100, "python.exe")) is ours
    assert file_holders._descends_from_us(10, None) is False


def test_this_process_is_its_own_holder() -> None:
    assert file_holders._descends_from_us(os.getpid(), None)


@on_windows
def test_a_process_says_when_it_started() -> None:
    before = datetime.now(UTC)
    child = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    try:
        started = started_at(child.pid)
    finally:
        child.communicate()
    # Windows' process clock ticks every sixteenth of a second or so.
    assert started is not None
    assert before - timedelta(seconds=1) <= started <= datetime.now(UTC) + timedelta(seconds=1)


def test_a_process_windows_will_not_open_has_no_start(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(file_holders, "_facts", lambda _pid: None)
    assert started_at(4) is None
