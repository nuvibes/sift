# SPDX-License-Identifier: AGPL-3.0-or-later
"""The model process runs in a job of its own: it cannot outlive Sift, and its peak is read at its end."""

from __future__ import annotations

import subprocess

import pytest
from structlog.testing import capture_logs

from sift.kernel import device_load, long_lived
from sift.kernel import subprocess as sp
from sift.kernel.config import Settings
from sift.kernel.ml import child as ml_child
from sift.kernel.ml.child import ChildRunner
from sift.kernel.ml.weights import WeightStore
from sift.kernel.subprocess_jobs import _job_api, _job_ids
from sift.kernel.tests.test_child import _example_model, machine
from sift.testing.logs import uncached_log
from sift.testing.tools import ON_WINDOWS

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not ON_WINDOWS, reason="the job calls are Windows' own"),
]


async def test_the_model_process_and_the_interpreter_doing_its_work_are_in_one_job(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = WeightStore(settings, "probe")
    weight = await _example_model(store)
    runner = ChildRunner(store, machine(), device="cpu", feature="Probe")
    uncached_log(monkeypatch, ml_child)
    peaks: list[int | None] = []

    def let_go(ended: subprocess.Popen[bytes]) -> int | None:
        peaks.append(long_lived.let_go(ended))
        return peaks[-1]

    monkeypatch.setattr(ml_child, "let_go", let_go)
    try:
        runner.load(weight)
        child = runner._child
        assert child is not None
        held = sp._job_of(child)
        assert held is not None, "the model process was started outside a job"
        # The id the work is done under, which under a launcher is the launcher's child.
        assert runner._pid in _job_ids(_job_api(), held[1])
        # Its processor time is the job's, with the tools'; never counted a second time.
        assert child not in device_load._CHILDREN
    finally:
        with capture_logs() as logs:
            runner.unload()
    (stopped,) = [line for line in logs if line["event"] == "ml.child.stopped"]
    (peak,) = peaks
    assert peak is not None and peak > 10_000_000
    assert abs(stopped["peak_memory_mb"] - peak / 1_000_000) <= 0.5
    assert sp._job_of(child) is None, "its job was left open"


async def test_the_running_model_process_says_the_most_it_has_committed(settings: Settings) -> None:
    store = WeightStore(settings, "probe")
    weight = await _example_model(store)
    runner = ChildRunner(store, machine(), device="cpu", feature="Probe")
    assert runner.peak_memory() is None, "no process has started"
    try:
        runner.load(weight)
        peak = runner.peak_memory()
        assert peak is not None and peak > 10 << 20, "an interpreter and the runtime take more"
    finally:
        runner.unload()
    assert runner.peak_memory() is None, "its job closed with it"


async def test_a_model_process_with_no_job_says_no_memory(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What a system with no jobs answers: nothing, never nought."""
    monkeypatch.setattr(sp, "_job_api", lambda: None)
    store = WeightStore(settings, "probe")
    weight = await _example_model(store)
    runner = ChildRunner(store, machine(), device="cpu", feature="Probe")
    try:
        runner.load(weight)
        assert runner.peak_memory() is None
    finally:
        runner.unload()
