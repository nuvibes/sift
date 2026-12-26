# SPDX-License-Identifier: AGPL-3.0-or-later
"""After a release is published, a workflow asks whether its tree passed the whole suite.

scripts/release.py refuses to publish a tree that did not pass, and that holds only for a release
made by that script. The check from outside is the same rule asked again of whatever was
published, so the two cannot disagree. A push runs only what its change can reach, so a green run
is not enough: held here is that only a run that ran everything, was started by somebody who may
write here and finished green counts, on the very tree the release was built from.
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
TREE = "7ree" * 10
RUN = "https://github.com/o/r/actions/runs/7"


@pytest.fixture
def check(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    monkeypatch.delitem(sys.modules, "whole_runs", raising=False)
    spec = importlib.util.spec_from_file_location(
        "check_release_passed_under_test", SCRIPTS / "check_release_passed.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class GitHub:
    """Answers the reads of one repository that holds one run, and one record of it."""

    def __init__(self, run: dict[str, Any] | None = None, record: str = f"whole-run-{TREE}"):
        self.run = {
            "id": 7,
            "head_sha": COMMIT,
            "head_commit": {"id": COMMIT, "tree_id": TREE},
            "event": "push",
            "path": ".github/workflows/suite.yml",
            "conclusion": "success",
            "html_url": RUN,
            **(run or {}),
        }
        self.record = {"name": record, "workflow_run": {"id": 7}}
        self.others: dict[int, dict[str, Any]] = {}

    def also(self, run: int, began: str, **changed: Any) -> GitHub:
        """One more whole run of the same tree, with its record."""
        self.run.setdefault("run_started_at", "2026-01-02T00:00:00Z")
        self.others[run] = {**self.run, "id": run, "run_started_at": began, **changed}
        return self

    def __call__(self, path: str) -> dict[str, Any] | None:
        route, _, query = path.removeprefix("repos/o/r/").partition("?")
        if route == f"git/commits/{COMMIT}":
            return {"sha": COMMIT, "tree": {"sha": TREE}}
        if route in ("actions/artifacts", "actions/runs/7/artifacts"):
            asked = query.partition("&")[0] == f"name={self.record['name']}"
            more = [{**self.record, "workflow_run": {"id": run}} for run in self.others]
            return {"artifacts": [self.record, *more] if asked else []}
        if route == "actions/runs/7":
            return self.run
        if route.removeprefix("actions/runs/").isdigit():
            return self.others.get(int(route.removeprefix("actions/runs/")))
        if route == "actions/workflows/suite.yml/runs":
            assert query.startswith("branch=main&status=success&")
            return {"workflow_runs": [{**self.run, "id": 8, "head_commit": None}, self.run]}
        return None


def test_a_tree_the_whole_suite_passed_is_a_pass(
    check: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert check.not_passed("o/r", COMMIT, GitHub()) is None
    # GitHub may name the workflow with the branch it was read from.
    named = GitHub({"path": ".github/workflows/suite.yml@refs/heads/main", "event": "schedule"})
    assert check.not_passed("o/r", COMMIT, named) is None
    monkeypatch.setattr(check.whole_runs, "ask_github", GitHub())
    assert check.main(["o/r", COMMIT]) == 0
    assert "passed on the tree" in capsys.readouterr().out


@pytest.mark.parametrize(
    "github",
    [
        GitHub(record="outcomes-e2e"),
        GitHub(record=f"whole-run-{COMMIT}"),
        GitHub({"conclusion": "failure"}),
        GitHub({"conclusion": "cancelled"}),
        GitHub({"conclusion": None, "status": "in_progress"}),
        GitHub({"event": "pull_request"}),
        GitHub({"path": ".github/workflows/quick.yml"}),
        GitHub({"head_commit": {"id": COMMIT, "tree_id": "0" * 40}}),
        GitHub().also(9, "2026-01-03T00:00:00Z", conclusion="failure"),
        lambda path: None,
    ],
    ids=[
        "a green run that ran a part",
        "another tree's record",
        "red",
        "cancelled",
        "running",
        "a pull request's artifact",
        "another workflow's artifact",
        "a record of a tree it did not run on",
        "a later whole run of the tree that failed",
        "no answer",
    ],
)
def test_anything_but_a_whole_green_run_of_this_tree_is_refused(
    check: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    github: Any,
) -> None:
    monkeypatch.setattr(check.whole_runs, "ask_github", github)
    assert check.main(["o/r", COMMIT]) == 1
    said = capsys.readouterr().out
    assert said.startswith(f"::error::{COMMIT[:12]}: ") and "passed" in said
    assert check.main(["o/r"]) == 2


def test_the_newest_whole_run_of_a_tree_speaks_for_it(check: ModuleType) -> None:
    """Whichever GitHub lists first, and only a run of the suite started here counts as one."""
    runs = check.whole_runs
    later = "https://github.com/o/r/actions/runs/9"
    red_then_green = GitHub({"conclusion": "failure"}).also(
        9, "2026-01-03T00:00:00Z", conclusion="success", html_url=later
    )
    assert runs.passed("o/r", TREE, red_then_green) == later
    green_then_red = GitHub().also(9, "2026-01-03T00:00:00Z", conclusion="failure")
    assert runs.passed("o/r", TREE, green_then_red) is None
    earlier_red = GitHub().also(5, "2026-01-01T00:00:00Z", conclusion="failure")
    assert runs.passed("o/r", TREE, earlier_red) == RUN
    # A pull request's later red artifact is no run of the suite: it cannot refuse a release.
    not_ours = GitHub().also(9, "2026-01-03T00:00:00Z", conclusion="failure", event="pull_request")
    assert runs.passed("o/r", TREE, not_ours) == RUN


def test_the_last_whole_run_is_the_newest_that_left_a_record(
    check: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A green run with no record ran a part, and the next push is compared with an older one."""
    runs = check.whole_runs
    assert runs.last("o/r", GitHub()) == COMMIT
    assert runs.last("o/r", GitHub(record="outcomes-e2e")) is None
    assert runs.last("o/r", lambda path: None) is None
    monkeypatch.setattr(runs, "last", lambda repository: None)
    monkeypatch.setattr(runs, "passed", lambda repository, tree: RUN)
    assert runs.main(["last", "o/r"]) == 0 and capsys.readouterr().out == ""
    assert runs.main(["passed", "o/r", TREE]) == 0 and capsys.readouterr().out == f"{RUN}\n"
    assert runs.main([]) == 2


def test_an_answer_that_cannot_be_read_is_no_answer(
    check: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Done:
        def __init__(self, returncode: int, stdout: str) -> None:
            self.returncode, self.stdout = returncode, stdout

    runs = check.whole_runs
    for done in (Done(1, '{"artifacts": []}'), Done(0, "<html>"), Done(0, "[]")):
        monkeypatch.setattr(runs.subprocess, "run", lambda *args, done=done, **kept: done)
        assert runs.ask_github("repos/o/r/x") is None


def test_the_release_check_asks_with_the_commit_the_tag_names() -> None:
    jobs: dict[str, Any] = yaml.safe_load(VERIFY.read_text(encoding="utf-8"))["jobs"]
    job = jobs["passed"]
    assert job["permissions"] == {"contents": "read", "actions": "read"}
    (checkout,) = [one for one in job["steps"] if "checkout" in str(one.get("uses"))]
    assert "ref" not in checkout["with"], "an older tag carries no script to ask with"
    script = "\n".join(str(step.get("run", "")) for step in job["steps"])
    assert 'gh api "repos/$GITHUB_REPOSITORY/commits/$TAG" --jq .sha' in script
    assert 'check_release_passed.py "$GITHUB_REPOSITORY" "$commit"' in script
