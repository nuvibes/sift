# SPDX-License-Identifier: AGPL-3.0-or-later
"""After a release is published, a workflow asks whether its commit passed the suite and the
quick checks.

scripts/release.py refuses to publish a commit that did not pass, and that holds only for a
release made by that script. The check from outside is the same rule asked again of whatever was
published, so the two cannot disagree: one function decides, and it is held here that the
workflow reaches it, with the commit the tag names, and that an answer nobody could read fails.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / "scripts"
VERIFY = REPO / ".github" / "workflows" / "release-verify.yml"

COMMIT = "c0ffee" * 6 + "c0ff"


@pytest.fixture
def check(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    monkeypatch.delitem(sys.modules, "release_gates", raising=False)
    spec = importlib.util.spec_from_file_location(
        "check_release_passed_under_test", SCRIPTS / "check_release_passed.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def runs(conclusion: str | None, status: str = "completed") -> dict[str, object]:
    return {
        "workflow_runs": [{"id": 7, "head_sha": COMMIT, "status": status, "conclusion": conclusion}]
    }


def test_a_commit_every_needed_workflow_passed_is_a_pass(check: ModuleType) -> None:
    asked: list[str] = []

    def green(path: str) -> dict[str, object]:
        asked.append(path)
        return runs("success")

    assert check.not_passed("o/r", COMMIT, green) == []
    needed = check.release_gates.NEEDED
    assert asked == [check.release_gates.runs_path("o/r", COMMIT, one) for one in needed]
    assert set(needed) >= {"suite.yml"}


@pytest.mark.parametrize(
    "answer",
    [runs("failure"), runs("cancelled"), runs(None, "in_progress"), {"workflow_runs": []}, None],
)
def test_anything_but_a_finished_green_run_is_named(
    check: ModuleType, answer: dict[str, object] | None
) -> None:
    against = check.not_passed("o/r", COMMIT, lambda path: answer)
    assert len(against) == len(check.release_gates.NEEDED)
    assert all(COMMIT[:12] in said for said in against)


def test_one_red_workflow_among_green_ones_fails_the_check(
    check: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    red = check.release_gates.NEEDED[-1]

    def one_red(path: str) -> dict[str, object]:
        return runs("failure" if red in path else "success")

    monkeypatch.setattr(check, "ask_github", one_red)
    assert check.main(["o/r", COMMIT]) == 1
    said = capsys.readouterr().out
    assert said.startswith(f"::error::{red} on ")
    assert not [one for one in check.release_gates.NEEDED if one != red and one in said]
    assert check.main(["o/r"]) == 2


def test_an_answer_that_cannot_be_read_is_no_answer(
    check: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Done:
        def __init__(self, returncode: int, stdout: str) -> None:
            self.returncode, self.stdout = returncode, stdout

    for done in (Done(1, '{"workflow_runs": []}'), Done(0, "<html>"), Done(0, "[]")):
        monkeypatch.setattr(check.subprocess, "run", lambda *args, done=done, **kept: done)
        assert check.ask_github("repos/o/r/x") is None


def test_the_release_check_asks_with_the_commit_the_tag_names() -> None:
    jobs: dict[str, Any] = yaml.safe_load(VERIFY.read_text(encoding="utf-8"))["jobs"]
    job = jobs["passed"]
    assert job["permissions"] == {"contents": "read", "actions": "read"}
    (checkout,) = [one for one in job["steps"] if "checkout" in str(one.get("uses"))]
    assert "ref" not in checkout["with"], "an older tag carries no script to ask with"
    script = "\n".join(str(step.get("run", "")) for step in job["steps"])
    assert 'gh api "repos/$GITHUB_REPOSITORY/commits/$TAG" --jq .sha' in script
    assert 'check_release_passed.py "$GITHUB_REPOSITORY" "$commit"' in script
