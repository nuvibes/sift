# SPDX-License-Identifier: AGPL-3.0-or-later
"""A preparation worker is held still until its job holds it, and no start leaves that out."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest

import sift
from sift.kernel import device_load
from sift.kernel import subprocess as sp
from sift.kernel.long_lived import in_a_job
from sift.kernel.ml import steps
from sift.kernel.ml.runtime import DeviceUnavailable
from sift.kernel.subprocess_jobs import _job_api, _job_ids
from sift.kernel.tests.test_contained_before_it_runs import _MARK, _late
from sift.testing.tools import ON_WINDOWS, REAL_PYTHON

_on_windows = pytest.mark.skipif(not ON_WINDOWS, reason="the job calls are Windows' own")


@_on_windows
def test_a_worker_runs_only_once_its_job_holds_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mark = tmp_path / "ran"
    ran_first = _late(monkeypatch, mark)
    monkeypatch.setattr(steps, "launch_prefix", lambda _priority: [])
    monkeypatch.setattr(
        steps, "worker_command", lambda *_args: [REAL_PYTHON, "-c", _MARK, str(mark), "0"]
    )

    with pytest.raises(DeviceUnavailable):
        steps.start_worker()

    assert ran_first == [False]


@_on_windows
@pytest.mark.integration
def test_a_worker_and_the_interpreter_doing_its_work_are_in_one_job_until_it_ends() -> None:
    pool = steps.StepPool(1)
    try:
        answer = pool.run(steps.Step("sift.kernel.tests.steps_probe", "where"), None, {})
        (worker,) = pool._idle
        process = worker.process
        held = sp._job_of(process)
        assert held is not None, "the worker was started outside a job"
        ids = _job_ids(_job_api(), held[1])
        assert {process.pid, int(answer["pid"])} <= set(ids)
        # Its processor time is Sift's own, counted with the tools' and never twice.
        assert set(ids) <= sp.tools_time()[1]
        assert process not in device_load._CHILDREN
    finally:
        pool.stop()
    assert not in_a_job(process), "its job was left open"


def _starts(tree: ast.AST) -> list[ast.Call]:
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in {"Popen", "create_subprocess_exec", "create_subprocess_shell"}
    ]


def _held_still(call: ast.Call) -> bool:
    """Whether the start is handed the flag that holds a child until its job holds it."""
    flags: list[Any] = [one.value for one in call.keywords if one.arg == "creationflags"]
    return any(
        isinstance(node, ast.Name) and node.id == "paused"
        for one in flags
        for node in ast.walk(one)
    )


def test_every_process_sift_starts_is_started_held_still() -> None:
    source = Path(sift.__file__).parent
    found = [
        (module.relative_to(source).as_posix(), call)
        for module in sorted(source.rglob("*.py"))
        if not {"tests", "testing"} & set(module.relative_to(source).parts)
        for call in _starts(ast.parse(module.read_text(encoding="utf-8")))
    ]
    assert len(found) >= 6
    assert [f"{name}:{call.lineno}" for name, call in found if not _held_still(call)] == []
