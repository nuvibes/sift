# SPDX-License-Identifier: AGPL-3.0-or-later
"""A test that passes only on another try is named, and only the hosted suite and the browser run it
calls give it one.

The suite runs a failed test again so that one slow moment on a shared machine does not fail a
run, and that is safe only while every test that needed it is listed where somebody reads it. So
the pieces are pinned together: what `--outcomes` records, how the lists combine, that the suite
asks for both in every job that runs tests, and that nothing else asks for a second try.
"""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
import yaml

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO / ".github" / "workflows"
SUITE = WORKFLOWS / "suite.yml"
#: The browser run, which the suite calls and every night starts.
BROWSER = WORKFLOWS / "browser.yml"
HUNT = WORKFLOWS / "hunt.yml"

#: What asks for a failed test to be run again: pytest's flag, and the browser run's variable.
SECOND_TRY = re.compile(r"--reruns|E2E_RETRIES")


def load(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def outcomes() -> ModuleType:
    return load(REPO / ".github" / "scripts" / "outcomes.py", "outcomes_under_test")


def jobs(path: Path) -> dict[str, Any]:
    found: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"]
    return found


def scripts(job: dict[str, Any]) -> str:
    return "\n".join(str(step.get("run", "")) for step in job["steps"])


def uses(job: dict[str, Any], action: str) -> bool:
    return any(step.get("uses") == action for step in job["steps"])


# ------------------------------------------------------------------------------ what is recorded


def session(folder: Path | None, *, worker: bool = False) -> Any:
    config = SimpleNamespace(getoption=lambda name: str(folder) if folder else None)
    if worker:
        config.workerinput = {}
    return SimpleNamespace(config=config)


def test_a_session_writes_what_failed_and_what_passed_on_another_try(tmp_path: Path) -> None:
    recorder = load(REPO / "conftest.py", "conftest_under_test")

    def report(**said: Any) -> SimpleNamespace:
        return SimpleNamespace(duration=0.25, **said)

    again = {"outcome": "rerun", "failed": False}
    recorder.pytest_runtest_logreport(report(nodeid="t.py::slow", longreprtext="late\n", **again))
    recorder.pytest_runtest_logreport(report(nodeid="t.py::slow", longreprtext="later", **again))
    recorder.pytest_runtest_logreport(report(nodeid="t.py::slow", outcome="passed", failed=False))
    recorder.pytest_runtest_logreport(report(nodeid="t.py::broken", longreprtext="no", **again))
    recorder.pytest_runtest_logreport(report(nodeid="t.py::broken", outcome="failed", failed=True))
    recorder.pytest_runtest_logreport(report(nodeid="t.py::fine", outcome="passed", failed=False))
    recorder.pytest_collectreport(report(nodeid="unread.py", failed=True))

    recorder.pytest_sessionfinish(session(None))
    recorder.pytest_sessionfinish(session(tmp_path, worker=True))
    assert not list(tmp_path.iterdir()), "a session not asked, or a worker, wrote lists"

    recorder.pytest_sessionfinish(session(tmp_path))
    recorder.pytest_sessionfinish(session(tmp_path))
    flaky = sorted(tmp_path.glob("*.flaky"))
    failed = sorted(tmp_path.glob("*.failed"))
    assert len(flaky) == len(failed) == 2, "two sessions in one folder share a file"
    assert flaky[0].read_text(encoding="utf-8") == "t.py::slow\n"
    assert failed[0].read_text(encoding="utf-8") == "t.py::broken\nunread.py\n"
    said = sorted(tmp_path.glob("*.why"))
    assert len(said) == 2
    assert said[0].read_text(encoding="utf-8") == "== t.py::slow\nlate\n\n", "the first failure"
    timed = sorted(tmp_path.glob("*.file-seconds"))
    assert len(timed) == 2
    assert timed[0].read_text(encoding="utf-8") == "1.5\tt.py\n", "every try of every test"


def test_a_browser_report_becomes_the_same_lists(outcomes: ModuleType, tmp_path: Path) -> None:
    def spec(title: str, status: str) -> dict[str, Any]:
        return {"title": title, "file": "a.spec.ts", "tests": [{"status": status}]}

    report = {
        "suites": [
            {
                "title": "a.spec.ts",
                "file": "a.spec.ts",
                "specs": [spec("opens", "expected"), spec("hovers", "flaky")],
                "suites": [
                    {
                        "title": "a dialog",
                        "file": "a.spec.ts",
                        "specs": [spec("shuts", "unexpected")],
                    }
                ],
            }
        ]
    }
    (tmp_path / "report.json").write_text(json.dumps(report), encoding="utf-8")
    outcomes.browser(tmp_path / "report.json", tmp_path / "out")
    assert outcomes.read(tmp_path / "out", "flaky") == {"a.spec.ts > hovers"}
    assert outcomes.read(tmp_path / "out", "failed") == {"a.spec.ts > a dialog > shuts"}


def lists(root: Path, artifact: str, *, flaky: str = "", failed: str = "") -> None:
    folder = root / artifact
    folder.mkdir()
    (folder / "x.flaky").write_text(flaky, encoding="utf-8")
    (folder / "x.failed").write_text(failed, encoding="utf-8")


def test_a_run_names_each_flaky_test_with_the_jobs_it_was_flaky_in(
    outcomes: ModuleType, tmp_path: Path
) -> None:
    lists(tmp_path, "outcomes-tests-3", flaky="t.py::slow\n", failed="t.py::broken\n")
    lists(tmp_path, "outcomes-coverage-9", flaky="t.py::slow\nu.py::late\n")
    said = outcomes.run(tmp_path)
    assert (tmp_path / "flaky-tests.txt").read_text(encoding="utf-8") == (
        "t.py::slow  (coverage-9, tests-3)\nu.py::late  (coverage-9)\n"
    )
    assert "Passed only when run again: 2" in said and "broken" not in said

    one = outcomes.job(tmp_path / "outcomes-tests-3")
    assert "run again: 1" in one and "`t.py::slow`" in one and "Failed: 1" in one
    assert "missing" in outcomes.job(tmp_path), (
        "a job with no lists reads as a job with no flaky tests"
    )


_FIRST = """== t.py::slow
tmp = 1

    def test_slow():
>       assert gone() is None
E       AssertionError: assert <Database object> is None
E        +  where <Database object> = gone()

src\\t.py:58: AssertionError

"""


def test_a_run_says_where_each_flaky_test_first_failed_and_its_first_line(
    outcomes: ModuleType, tmp_path: Path
) -> None:
    lists(tmp_path, "outcomes-coverage-9", flaky="t.py::slow\nu.py::late\n")
    (tmp_path / "outcomes-coverage-9" / "x.why").write_text(_FIRST, encoding="utf-8")

    said = outcomes.run(tmp_path)

    assert (
        "- `t.py::slow  (coverage-9)`\n"
        "  - `src\\t.py:58 AssertionError: assert <Database object> is None`\n"
    ) in said
    assert "- `u.py::late  (coverage-9)`\n\n" in said, "a test that said nothing has its name alone"
    assert (tmp_path / "flaky-tests.txt").read_text(encoding="utf-8") == (
        "t.py::slow  (coverage-9)\nu.py::late  (coverage-9)\n"
    ), "the kept list is names and jobs, as before"


def test_what_a_test_said_may_hold_the_mark_that_begins_a_part(
    outcomes: ModuleType, tmp_path: Path
) -> None:
    folder = tmp_path / "outcomes-coverage-9"
    folder.mkdir()
    (folder / "x.why").write_bytes(
        b"== t.py::sums\r\n>       assert 3 == 4\r\nE       assert 3 == 4\r\n\r\nsrc\\t.py:9: AssertionError\r\n"
        b"\r\n== t.py::next\r\nE       ValueError: no\r\n\r\n"
    )

    assert outcomes.why(folder) == {
        "t.py::sums": "src\\t.py:9 assert 3 == 4",
        "t.py::next": "ValueError: no",
    }


@pytest.mark.parametrize(
    "written",
    ["D:\\a\\e2e\\a.spec.ts", "/work/e2e/a.spec.ts", "e2e/sub\\a.spec.ts", "a.spec.ts"],
)
def test_a_browser_report_keeps_what_a_flaky_test_first_said(
    outcomes: ModuleType, tmp_path: Path, written: str
) -> None:
    tries = [
        {
            "status": "failed",
            "error": {
                "message": "\x1b[31mError: expect(locator).toHaveCount(expected) failed\x1b[39m\nmore",
                "location": {"file": written, "line": 405, "column": 3},
            },
        },
        {"status": "passed"},
    ]
    spec = {
        "title": "hovers",
        "file": "a.spec.ts",
        "tests": [{"status": "flaky", "results": tries}],
    }
    report = {"suites": [{"title": "a.spec.ts", "file": "a.spec.ts", "specs": [spec]}]}
    (tmp_path / "report.json").write_text(json.dumps(report), encoding="utf-8")

    outcomes.browser(tmp_path / "report.json", tmp_path / "outcomes-e2e-1")

    assert outcomes.why(tmp_path / "outcomes-e2e-1") == {
        "a.spec.ts > hovers": "a.spec.ts:405 Error: expect(locator).toHaveCount(expected) failed"
    }
    assert "a.spec.ts:405 Error: expect(locator)" in outcomes.run(tmp_path)


def test_a_hunt_counts_the_copies_a_test_failed_in(outcomes: ModuleType, tmp_path: Path) -> None:
    lists(tmp_path, "outcomes-1-tests-3", failed="t.py::often\nt.py::once\n")
    lists(tmp_path, "outcomes-2-tests-3", failed="t.py::often\n")
    # The same test in two jobs of one copy is one copy.
    lists(tmp_path, "outcomes-2-authz", failed="t.py::often\n", flaky="t.py::never\n")
    lists(tmp_path, "outcomes-3-e2e")
    said = outcomes.hunt(tmp_path, 3)
    assert (tmp_path / "failed-tests.txt").read_text(encoding="utf-8") == (
        "2 of 3  t.py::often\n1 of 3  t.py::once\n"
    )
    assert "Failed in at least one of 3 copies: 2" in said


# -------------------------------------------------------------------------- who asks for another try


@pytest.mark.parametrize(
    ("path", "name"),
    [(SUITE, "ungated"), (SUITE, "authz"), (SUITE, "coverage"), (BROWSER, "e2e")],
    ids=["ungated", "authz", "coverage", "e2e"],
)
def test_every_suite_job_that_runs_tests_retries_and_lists(path: Path, name: str) -> None:
    job = jobs(path)[name]
    asked = scripts(job) + json.dumps(job.get("env", {}))
    assert SECOND_TRY.search(asked), f"{path.name}:{name} gives a failed test no second try"
    assert "outcomes" in scripts(job), f"{path.name}:{name} records no outcomes"
    assert uses(job, "./.github/actions/outcomes"), f"{path.name}:{name} uploads no lists"


def test_the_suite_combines_every_jobs_lists() -> None:
    job = jobs(SUITE)["flaky"]
    assert set(job["needs"]) == {"chosen", "ungated", "authz", "coverage", "e2e"}
    assert "outcomes.py run" in scripts(job)
    assert "!cancelled()" in job["if"], "a failed job would skip the list of what was flaky"


def test_nothing_but_the_suite_and_its_browser_run_runs_a_failed_test_again() -> None:
    """A second try anywhere else hides a failure from whoever is looking at it."""
    quiet = [*sorted(WORKFLOWS.glob("*.yml")), REPO / "scripts" / "ci-local.sh"]
    assert len(quiet) > 5, "the reader has stopped finding the workflows"
    asking = [
        path.name
        for path in quiet
        if path not in (SUITE, BROWSER) and SECOND_TRY.search(path.read_text("utf-8"))
    ]
    assert not asking, f"these ask for a failed test to be run again: {asking}"

    config = (REPO / "frontend" / "playwright.config.ts").read_text(encoding="utf-8")
    assert "retries: Number(process.env.E2E_RETRIES ?? 0)" in config
    options = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    assert "--reruns" not in options.split("[tool.pytest.ini_options]")[1]


def test_the_hunt_runs_what_the_suite_runs_with_no_second_try() -> None:
    # The hunt deals every file into shards of its own, with no coverage measured, so what it copies
    # is the command of the suite's one job that measures none.
    suite, hunt = {**jobs(SUITE), "e2e": jobs(BROWSER)["e2e"]}, jobs(HUNT)
    suite["tests"] = suite["ungated"]
    for name in ("tests", "authz", "e2e"):
        assert hunt[name]["runs-on"] == suite[name]["runs-on"], name
        assert uses(hunt[name], "./.github/actions/prepare-suite"), name
    # The same pytest command once the suite's second try is taken out of it.
    for name in ("tests", "authz"):
        strict = re.search(r"uv run pytest .*", scripts(hunt[name]))
        retried = re.search(r"uv run pytest .*", scripts(suite[name]))
        assert strict and retried, name
        assert strict.group() == retried.group().replace(" --reruns 2 -rR", ""), name
    assert "npm run test:e2e" in scripts(hunt["e2e"]) and "npm run test:e2e" in scripts(
        suite["e2e"]
    )
    assert hunt["e2e"]["env"]["E2E_WORKERS"] == suite["e2e"]["env"]["E2E_WORKERS"]

    shards = hunt["tests"]["strategy"]["matrix"]["shard"]
    assert shards == list(range(len(shards)))
    assert f'"${{{{ matrix.shard }}}}" {len(shards)} >' in scripts(hunt["tests"])
    assert "outcomes.py hunt" in scripts(hunt["failed"])


def test_what_only_a_failed_try_reached_is_not_covered(tmp_path: Path) -> None:
    (tmp_path / "measured.py").write_text(
        "def answer(first):\n    if first:\n        return 1\n    return 2\n", encoding="utf-8"
    )
    (tmp_path / "test_measured.py").write_text(
        "import sqlite3\n\nimport measured\n\ntries = []\n\n\ndef test_answer(monkeypatch):\n"
        "    def refuse(*_args, **_named):\n        raise sqlite3.OperationalError('refused')\n\n"
        "    monkeypatch.setattr(sqlite3, 'connect', refuse)\n"
        "    tries.append(1)\n    assert measured.answer(len(tries) == 1) == 2\n",
        encoding="utf-8",
    )
    coverage = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["tool"][
        "coverage"
    ]
    left_out = coverage["report"]["contexts"][0]
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (tmp_path / ".coveragerc").write_text(f"[report]\ncontexts = {left_out}\n", encoding="utf-8")

    asked = ("-p", "no:cacheprovider", "--reruns", "1", "--cov=measured")
    asked += ("--cov-report=term-missing", "--cov-config=.coveragerc")

    def missing(*more: str) -> str:
        said = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", *asked, *more],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        ).stdout
        assert "1 passed, 1 rerun" in said, said
        line = next(one for one in said.splitlines() if one.startswith("measured.py"))
        return line.partition("%")[2].strip()

    assert missing() == "", "both tries counted together reach every line"
    assert missing("-p", "sift.testing.failed_tries") == "3"
    assert missing("-p", "sift.testing.failed_tries", "-n", "1") == "3", "a worker's too"
