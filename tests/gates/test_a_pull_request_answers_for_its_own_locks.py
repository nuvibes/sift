# SPDX-License-Identifier: AGPL-3.0-or-later
"""A pull request is asked about known vulnerabilities only in a lock file it changes.

An advisory lands against a version nobody touched, and every open pull request then fails on it
whatever it changes, so a red pull request stops meaning anything. The question is still asked of
every lock on every push to main and every week (advisories.yml). What is held here: each step
that asks reads the lock it is skipped by, anything but a pull request asks always, and the
comparison answers "touched" whenever git cannot say otherwise.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.gates import posix_bash

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
QUICK = REPO / ".github" / "workflows" / "quick.yml"

#: Each step that asks, by job: the lock file it reads, and the output it is skipped by.
ASKS = {
    ("checks", "Known vulnerabilities in the Python set"): ("uv.lock", "uv_lock"),
    ("checks", "Known vulnerabilities in the client"): (
        "frontend/package-lock.json",
        "frontend_package_lock_json",
    ),
    ("desktop", "Known vulnerabilities in the shell"): (
        "desktop/package-lock.json",
        "package_lock_json",
    ),
}


def jobs() -> dict[str, Any]:
    found: dict[str, Any] = yaml.safe_load(QUICK.read_text(encoding="utf-8"))["jobs"]
    return found


def step(job: str, *, name: str | None = None, ident: str | None = None) -> dict[str, Any]:
    (found,) = [
        one
        for one in jobs()[job]["steps"]
        if (name and one.get("name") == name) or (ident and one.get("id") == ident)
    ]
    return dict(found)


def test_every_step_that_asks_is_skipped_only_by_its_own_lock() -> None:
    asking = {
        (job, one["name"])
        for job, body in jobs().items()
        for one in body["steps"]
        if str(one.get("name", "")).startswith("Known vulnerabilities")
    }
    assert asking == set(ASKS), asking
    for (job, name), (lock, output) in ASKS.items():
        condition = step(job, name=name)["if"]
        assert condition == f"${{{{ !cancelled() && steps.locks.outputs.{output} == 'true' }}}}"
        compared = step(job, ident="locks")
        assert compared["env"] == {"BASE": "${{ github.event.pull_request.base.sha }}"}, job
        # The shell job runs in its own folder, so it names its lock from there.
        inside = jobs()[job].get("defaults", {}).get("run", {}).get("working-directory", "")
        assert lock.removeprefix(f"{inside}/" if inside else "") in compared["run"], (job, lock)


def test_the_jobs_that_compare_have_the_commit_to_compare_with() -> None:
    for job in {job for job, _ in ASKS}:
        (checkout,) = [one for one in jobs()[job]["steps"] if "checkout" in str(one.get("uses"))]
        assert checkout["with"]["fetch-depth"] == 0, f"{job} cannot see a pull request's base"


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        [
            "git",
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.com",
            "-c",
            "core.hooksPath=",
            *args,
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


@pytest.fixture
def history(tmp_path: Path) -> tuple[Path, str]:
    """A repository of its own: a base commit, then one that changes the Python lock only."""
    repo = tmp_path / "repo"
    (repo / "frontend").mkdir(parents=True)
    _git(repo, "init", "--quiet")
    (repo / "uv.lock").write_text("one\n", encoding="utf-8")
    (repo / "frontend" / "package-lock.json").write_text("{}\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "--quiet", "-m", "base")
    base = _git(repo, "rev-parse", "HEAD")
    (repo / "uv.lock").write_text("two\n", encoding="utf-8")
    _git(repo, "commit", "--quiet", "-am", "change")
    return repo, base


def _answers(repo: Path, base: str) -> dict[str, str]:
    """The checks job's comparison, run as the workflow runs it."""
    output = repo / "output"
    output.write_text("", encoding="utf-8")
    subprocess.run(
        [posix_bash(), "-c", step("checks", ident="locks")["run"]],
        cwd=repo,
        check=True,
        capture_output=True,
        env={**os.environ, "BASE": base, "GITHUB_OUTPUT": output.as_posix()},
    )
    lines = output.read_text(encoding="utf-8").split()
    return dict(line.split("=") for line in lines)


def test_a_pull_request_is_asked_about_the_lock_it_changed_and_no_other(
    history: tuple[Path, str],
) -> None:
    repo, base = history
    assert _answers(repo, base) == {"uv_lock": "true", "frontend_package_lock_json": "false"}


@pytest.mark.parametrize("base", ["", "0000000000000000000000000000000000000000"])
def test_with_nothing_to_compare_with_every_lock_is_asked_about(
    history: tuple[Path, str], base: str
) -> None:
    """A push or a weekly run has no pull request, and a base git does not have proves nothing."""
    repo, _ = history
    assert _answers(repo, base) == {"uv_lock": "true", "frontend_package_lock_json": "true"}


def test_the_comparison_runs_in_bash_on_every_runner() -> None:
    """A job's own `defaults.run` replaces the workflow's, shell included."""
    for job in {job for job, _ in ASKS}:
        own = jobs()[job].get("defaults", {}).get("run", {})
        if own and "shell" not in own:
            assert step(job, ident="locks").get("shell") == "bash", job
