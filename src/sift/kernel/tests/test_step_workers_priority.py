# SPDX-License-Identifier: AGPL-3.0-or-later
"""The app's preparation workers give way to everything else; a test session's do not."""

from __future__ import annotations

import subprocess
from typing import Any

import pytest

from sift.kernel import foreground
from sift.kernel.ml import steps
from sift.kernel.ml.runtime import DeviceUnavailable
from sift.kernel.subprocess import Priority
from sift.testing.tools import ON_WINDOWS

WHERE = steps.Step("sift.kernel.tests.steps_probe", "where")


@pytest.fixture
def asked_for(monkeypatch: pytest.MonkeyPatch) -> list[Priority]:
    """The priority each way of setting one was given for a worker whose start is refused."""
    given: list[Priority] = []

    def prefix(priority: Priority) -> list[str]:
        given.append(priority)
        return []

    def flags(priority: Priority) -> int:
        given.append(priority)
        return 0

    def refused(*_args: Any, **_kwargs: Any) -> Any:
        raise OSError("not here")

    monkeypatch.setattr(steps, "launch_prefix", prefix)
    monkeypatch.setattr(steps, "creation_flags", flags)
    monkeypatch.setattr(subprocess, "Popen", refused)
    return given


def test_a_test_starts_its_workers_at_normal_priority(asked_for: list[Priority]) -> None:
    with pytest.raises(DeviceUnavailable):
        steps.start_worker()
    assert asked_for == [Priority.NORMAL, Priority.NORMAL]


@pytest.mark.usefixtures("step_workers_as_shipped")
def test_the_app_starts_its_workers_in_the_background(asked_for: list[Priority]) -> None:
    with pytest.raises(DeviceUnavailable):
        steps.start_worker()
    assert asked_for == [Priority.BACKGROUND, Priority.BACKGROUND]


@pytest.mark.integration
@pytest.mark.skipif(not ON_WINDOWS, reason="a running process's class is read on Windows")
def test_a_tests_worker_stays_at_normal_priority_while_a_request_is_answered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(foreground, "answering", lambda: 1)
    pool = steps.StepPool(1)
    try:
        pool.run(WHERE, None, {})
        (worker,) = pool._idle
        assert worker.priority.read() == subprocess.NORMAL_PRIORITY_CLASS
    finally:
        pool.stop()
