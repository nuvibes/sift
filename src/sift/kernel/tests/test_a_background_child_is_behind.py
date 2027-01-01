# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import os
import subprocess as std
import sys
import weakref
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import foreground
from sift.kernel import subprocess as sp
from sift.kernel.ml import child as ml_child
from sift.kernel.ml import runtime, session, steps
from sift.kernel.ml.child import ChildRunner
from sift.kernel.ml.weights import WeightStore
from sift.kernel.tests.test_child import machine

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.name != "nt", reason="disk and memory priorities are Windows'"),
]

BEHIND = (std.BELOW_NORMAL_PRIORITY_CLASS, (sp.IO_PRIORITY_VERY_LOW, sp.MEMORY_PRIORITY_VERY_LOW))

_SAYS = (
    "import ctypes, json\n"
    "from sift.kernel import subprocess as sp\n"
    "k = ctypes.windll.kernel32\n"
    "k.GetCurrentProcess.restype = ctypes.c_void_p\n"
    "me = k.GetCurrentProcess()\n"
    "print(json.dumps([k.GetPriorityClass(ctypes.c_void_p(me)), sp.read_disk_and_memory(me)]))\n"
)


def standing(pid: int) -> tuple[int | None, tuple[int, int] | None]:
    held = sp.PriorityHandle(pid)
    try:
        return held.read(), held.disk_and_memory()
    finally:
        held.close()


async def test_a_python_tool_run_in_the_background_is_behind_from_its_first_instruction() -> None:
    result = await sp.run(
        [sys.executable, "-c", _SAYS], time_limit=120, priority=sp.Priority.BACKGROUND
    )
    said = json.loads(result.stdout)
    assert (said[0], tuple(said[1])) == BEHIND


def test_the_model_process_is_behind_once_it_has_answered(
    settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runtime, "loader", session)
    monkeypatch.setattr(ml_child, "_RUNNING", weakref.WeakSet())
    model = ChildRunner(WeightStore(settings, "probe"), machine(), device="cpu", feature="Probe")
    try:
        model._start()
        assert model._pid
        assert model.devices() is not None
        assert standing(model._pid) == BEHIND
    finally:
        model.unload()


@pytest.mark.usefixtures("step_workers_as_shipped")
def test_a_pool_worker_is_behind_while_a_request_is_answered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(foreground, "answering", lambda: 1)
    pool = steps.StepPool(1)
    try:
        answer = pool.run(steps.Step("sift.kernel.tests.steps_probe", "where"), None, {})
        assert standing(answer["pid"]) == BEHIND
    finally:
        pool.stop()


def test_a_launched_interpreter_is_not_the_process_popen_holds_here() -> None:
    child = std.Popen([sys.executable, "-c", "import os; print(os.getpid())"], stdout=std.PIPE)
    out, _ = child.communicate(timeout=60)
    if Path(sys.executable).parent.name.lower() == "scripts":
        assert int(out) != child.pid
