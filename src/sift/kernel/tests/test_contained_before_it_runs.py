# SPDX-License-Identifier: AGPL-3.0-or-later
"""A long-running child and the model's device question are held still until their job holds
them, like every tool: one that ran first could end, or start its own children, outside the job."""

from __future__ import annotations

import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import subprocess as sp
from sift.kernel.config import Settings
from sift.kernel.hardware import HardwareReport
from sift.kernel.long_lived import in_a_job
from sift.kernel.ml import child as ml_child
from sift.kernel.ml import steps
from sift.kernel.ml.runtime import DeviceUnavailable
from sift.kernel.ml.weights import WeightStore
from sift.testing.tools import ON_WINDOWS, REAL_PYTHON

pytestmark = pytest.mark.skipif(not ON_WINDOWS, reason="the job calls are Windows' own")

#: Long enough for an unheld child to have run; a held one never does while this waits.
_GRACE_SECONDS = 3.0

_MARK = "import sys, time; open(sys.argv[1], 'w').close(); time.sleep(float(sys.argv[2]))"


def _late(monkeypatch: pytest.MonkeyPatch, mark: Path) -> list[bool]:
    """Containment that comes late, as on a busy machine; says whether the child had run first."""
    ran_first: list[bool] = []
    real_contain = sp._contain

    def late(process: Any, *args: Any, **kwargs: Any) -> None:
        deadline = time.monotonic() + _GRACE_SECONDS
        while not mark.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        ran_first.append(mark.exists())
        real_contain(process, *args, **kwargs)

    monkeypatch.setattr(sp, "_contain", late)
    return ran_first


async def test_a_long_lived_child_runs_only_once_its_job_holds_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mark = tmp_path / "ran"
    ran_first = _late(monkeypatch, mark)

    child = await sp.start_long_lived([REAL_PYTHON, "-c", _MARK, str(mark), "60"])
    try:
        assert ran_first == [False]
        assert in_a_job(child._process)
    finally:
        child.kill()
        await child.wait(time_limit=30)


def test_the_device_question_s_child_runs_only_once_its_job_holds_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mark = tmp_path / "ran"
    ran_first = _late(monkeypatch, mark)
    monkeypatch.setattr(ml_child, "launch_prefix", lambda _priority: [])
    monkeypatch.setattr(
        ml_child, "worker_command", lambda *_args: [REAL_PYTHON, "-c", _MARK, str(mark), "0"]
    )
    held: list[bool] = []
    real_communicate = subprocess.Popen.communicate

    def communicate(self: Any, *args: Any, **kwargs: Any) -> Any:
        held.append(in_a_job(self))
        return real_communicate(self, *args, **kwargs)

    monkeypatch.setattr(subprocess.Popen, "communicate", communicate)
    settings = Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")

    with pytest.raises(DeviceUnavailable, match=r"^it stopped with code 0$"):
        ml_child._one_shot(settings)

    assert ran_first == [False]
    assert held[:1] == [True]


def _start_the_model_process(folder: Path) -> None:
    settings = Settings(data_dir=folder / "data", cache_dir=folder / "cache")
    machine = HardwareReport(
        cpu_count=4,
        total_ram_bytes=8 << 30,
        worker_concurrency=3,
        cuda=False,
        rocm=False,
        transcode_encoders=(),
        warnings=(),
    )
    ml_child.ChildRunner(WeightStore(settings, "probe"), machine)._start()


@pytest.mark.parametrize(
    ("module", "start"),
    [(ml_child, _start_the_model_process), (steps, lambda _folder: steps.start_worker())],
    ids=["the model process", "a preparation process"],
)
def test_a_model_s_process_runs_only_once_its_job_holds_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, module: Any, start: Callable[[Path], None]
) -> None:
    mark = tmp_path / "ran"
    ran_first = _late(monkeypatch, mark)
    monkeypatch.setattr(module, "launch_prefix", lambda _priority: [])
    monkeypatch.setattr(
        module, "worker_command", lambda *_args: [REAL_PYTHON, "-c", _MARK, str(mark), "0"]
    )

    # It ends without answering, once it has been let run.
    with pytest.raises(DeviceUnavailable):
        start(tmp_path)

    assert ran_first == [False]
    assert mark.exists()
