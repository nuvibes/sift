# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.gates import posix_bash

pytestmark = pytest.mark.gate

REPO = Path(__file__).resolve().parents[2]

KNOBS = ("SIFT_CI_JOBS", "SIFT_CI_RESERVE", "SIFT_CI_CHECKOUTS")


def _bash(script: str, **env: str) -> str:
    done = subprocess.run(
        [posix_bash(), "-c", script],
        cwd=REPO,
        capture_output=True,
        encoding="utf-8",
        check=True,
        env={"PATH": "/usr/bin:/bin", **env},
    )
    return done.stdout.strip()


@pytest.mark.parametrize("knob", KNOBS)
def test_the_budget_knobs_do_not_survive_into_the_environment(knob: str) -> None:
    left = _bash(
        ". scripts/coverage_gates.sh; sift_ci_take_env; env | grep '^SIFT_CI' || true",
        **{knob: "1"},
    )
    assert left == "", f"{knob} is still in the environment; the application will refuse to boot"


ON_24_THREADS = "nproc() { echo 24; }; "


def test_the_number_of_checkouts_still_changes_the_answer() -> None:
    script = ON_24_THREADS + ". scripts/coverage_gates.sh; sift_ci_take_env; sift_ci_jobs"
    one = _bash(script, SIFT_CI_CHECKOUTS="1")
    three = _bash(script, SIFT_CI_CHECKOUTS="3")
    assert int(one) > int(three)


def test_an_explicit_job_count_wins_outright() -> None:
    assert (
        _bash(". scripts/coverage_gates.sh; sift_ci_take_env; sift_ci_jobs", SIFT_CI_JOBS="7")
        == "7"
    )


def test_the_resolved_budget_survives_a_second_question() -> None:
    answers = _bash(
        ". scripts/coverage_gates.sh; sift_ci_take_env; sift_ci_jobs; sift_ci_jobs",
        SIFT_CI_CHECKOUTS="1",
    ).split()
    assert answers[0] == answers[1]
