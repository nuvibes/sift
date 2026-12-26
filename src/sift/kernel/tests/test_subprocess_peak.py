# SPDX-License-Identifier: AGPL-3.0-or-later
"""The most memory a tool committed, read from its own job when it ends, onto the job's line."""

from __future__ import annotations

import sys
from typing import Any

import pytest

from sift.kernel import subprocess as sp
from sift.kernel.log import JobCost, costing
from sift.kernel.subprocess_jobs import _EXTENDED_LIMIT_INFORMATION, _job_api
from sift.testing.tools import ON_WINDOWS, REAL_PYTHON

_MIB = 1 << 20
_ALLOCATED_MIB = 200
_ALLOCATES = f"held = bytearray({_ALLOCATED_MIB} * {_MIB}); print(len(held))"

windows_only = pytest.mark.skipif(not ON_WINDOWS, reason="the job calls are Windows' own")


async def _ran_once(argv: list[str]) -> dict[str, Any]:
    cost = JobCost()
    with costing(cost):
        result = await sp.run(argv, time_limit=60)
    assert result.returncode == 0
    return cost.summary()


@windows_only
@pytest.mark.parametrize("python", [REAL_PYTHON, sys.executable])
async def test_a_tools_peak_is_what_it_committed_through_a_launcher_or_not(python: str) -> None:
    """The venv's interpreter is a launcher whose real program is its child: the job holds both."""
    peak = (await _ran_once([python, "-c", _ALLOCATES]))["tool_peak_memory_mb"]
    assert _ALLOCATED_MIB <= peak < 2 * _ALLOCATED_MIB


@windows_only
async def test_the_largest_of_a_jobs_tools_is_its_lines_peak() -> None:
    cost = JobCost()
    with costing(cost):
        await sp.run([REAL_PYTHON, "-c", _ALLOCATES], time_limit=60)
        await sp.run([REAL_PYTHON, "-c", "print(1)"], time_limit=60)
    assert cost.summary()["tool_peak_memory_mb"] >= _ALLOCATED_MIB


@windows_only
async def test_a_peak_that_cannot_be_read_is_none_and_the_run_still_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api = _job_api()
    real = api.QueryInformationJobObject

    def refuses_the_limits(job: Any, kind: int, *rest: Any) -> int:
        return 0 if kind == _EXTENDED_LIMIT_INFORMATION else int(real(job, kind, *rest))

    monkeypatch.setattr(api, "QueryInformationJobObject", refuses_the_limits)
    said = await _ran_once([REAL_PYTHON, "-c", _ALLOCATES])
    assert said["tool_peak_memory_mb"] is None
    assert said["launches"] == 1


async def test_a_line_with_no_tool_says_no_peak() -> None:
    assert JobCost().summary()["tool_peak_memory_mb"] is None


def test_the_peak_is_carried_in_the_megabytes_the_screen_says() -> None:
    cost = JobCost()
    cost.launched(0.0, 1.0, 0, 300_000_001)
    cost.launched(1.0, 2.0, 0, None)
    cost.launched(2.0, 3.0, 0, 5_000_000)
    assert cost.summary()["tool_peak_memory_mb"] == 300
