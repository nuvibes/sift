# SPDX-License-Identifier: AGPL-3.0-or-later
"""A push runs the jobs its change can reach, and every job when anybody could doubt it.

A job wrongly left out is a red nobody sees until a whole run, so each kind of file that reaches
further than it looks is put to the chooser here, against the gates as they are listed today.
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

from tests.gates import posix_bash

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
CHOSEN = REPO / "scripts" / "chosen.py"
WORKFLOWS = REPO / ".github" / "workflows"
SHARDS = 16

JOBS = {
    "ungated",
    "authz",
    *(f"coverage-{shard}" for shard in range(1, SHARDS + 1)),
    "coverage-whole",
    "e2e",
    "shipped",
    "flaky",
}

HARDWARE = "src/sift/kernel/tests/test_hardware.py"
ACCESS = "src/sift/kernel/tests/test_a_collection_has_no_order.py"
NO_GATE = "tests/gates/test_versions.py"


def _bash(script: str) -> str:
    return subprocess.run(
        [posix_bash(), "-c", script],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
        env={"PATH": "/usr/bin:/bin"},
    ).stdout


@pytest.fixture(scope="module")
def chosen() -> ModuleType:
    spec = importlib.util.spec_from_file_location("chosen_under_test", CHOSEN)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def listed() -> str:
    return _bash(f"bash scripts/coverage_gates.sh --gates {SHARDS}")


@pytest.fixture(scope="module")
def gates(chosen: ModuleType, listed: str) -> list[Any]:
    found: list[Any] = chosen.read_gates(listed)
    return found


def _shard_of(gates: list[Any], label: str) -> str:
    (shard,) = [one.shard for one in gates if one.label == label]
    return f"coverage-{shard}"


def _run(decision: Any) -> set[str]:
    """The jobs that run. Every job is answered for, and one that does not run says why."""
    not_run: dict[str, str] = decision.not_run
    assert set(not_run) == JOBS
    return {job for job, why in not_run.items() if not why}


def test_the_chooser_reads_every_gate_there_is_in_its_own_shard(
    chosen: ModuleType, gates: list[Any]
) -> None:
    """A gate it could not see would never be chosen, and would turn red in nobody's push."""
    dealt = _bash(
        ". scripts/coverage_gates.sh; for k in $(seq 1 16); do "
        f'( cov_take_shard "$k" {SHARDS}; printf "$k\\t%s\\n" "${{COV_LABELS[@]}}" ); done'
    )
    seen = [f"{one.shard}\t{one.label}" for one in gates]
    assert sorted(seen) == sorted(dealt.splitlines()) and len(seen) > 100
    assert all(one.paths for one in gates)
    measured = {module for one in gates for module in one.measures}
    assert measured >= set(chosen.EVERY_SLICE_REACHES), "rule d keeps a gate that is not there"


def test_a_list_with_no_gate_in_it_chooses_nothing(chosen: ModuleType) -> None:
    with pytest.raises(ValueError, match="no gates"):
        chosen.read_gates("")


@pytest.mark.parametrize(
    "path",
    [
        "something/nobody/has/seen.txt",
        "a_new_file_at_the_top.toml",
        "src/sift/a_new_module.py",
        "src/sift/slices/a_file_in_no_slice.py",
        "src/sift/kernel/paths.py",
        "pyproject.toml",
        ".github/workflows/docs.yml",
        ".github/dependabot.yml",
        "scripts/ci_seconds.py",
        "scripts/chosen.py",
        "scripts/coverage_gates.sh",
        "scripts/coverage_gate_seconds.tsv",
        "conftest.py",
        "src/sift/conftest.py",
        "src/sift/slices/songs/tests/conftest.py",
        "src/sift/testing/statement_ledger.py",
        "src/sift/testing/tests/test_passed_output.py",
        # Not tests, though they are in a folder of them.
        "tests/gates/__init__.py",
        "tests/gates/data/vocabulary.json",
        "src/sift/slices/stash_boxes/tests/api_support.py",
        # Tests that others import, and the one with a job of its own.
        "src/sift/slices/backup/tests/test_restore.py",
        "src/sift/slices/swap/tests/test_session.py",
        "tests/gates/test_authz_matrix.py",
        # A test that is gone, and one outside every folder of tests.
        "src/sift/kernel/tests/test_that_was_removed.py",
        "src/sift/kernel/test_beside_the_code.py",
    ],
)
def test_whatever_reaches_further_than_it_looks_runs_everything(
    chosen: ModuleType, gates: list[Any], path: str
) -> None:
    beside = ["README.md", "frontend/src/app.html", HARDWARE, "src/sift/slices/songs/router.py"]
    for change in ([path], [path, *beside]):
        decision = chosen.choose(change, gates)
        assert _run(decision) == JOBS and decision.everything, change
        assert decision.kind.startswith("everything: "), "read as a slice's own code"


DOCS = ["docs/model-licences.md", "docs-site/src/content/docs/index.md", "CHANGELOG.md"]
#: Tests outside `quick` that read a document: a change to the docs alone still runs them.
READ_THE_DOCS = {
    "tests/gates/test_commit_message_and_root_entries.py",
    "tests/gates/test_gates.py",
    "tests/integration/test_release_publishes_a_signed_release.py",
}


def test_the_docs_run_the_jobs_whose_tests_read_them(chosen: ModuleType, gates: list[Any]) -> None:
    readers = set(chosen.read_by()["docs"])
    assert readers >= READ_THE_DOCS
    decision = chosen.choose(DOCS, gates)
    assert not decision.everything and not decision.would
    # No gate names these three, so the job of the files no gate names runs.
    assert _run(decision) >= {"ungated", "flaky"}
    assert _run(decision) == chosen._holding(readers, gates) | {"flaky"}
    assert not _run(decision) & {"e2e", "shipped"}


@pytest.mark.parametrize(
    ("change", "reaches"),
    [
        (["frontend/src/app.html"], {"e2e"}),
        (["desktop/src/backend.ts"], {"shipped"}),
        (["frontend/package.json", "docs/model-licences.md"], {"e2e"}),
        (["desktop/a", "frontend/b", "docs/c"], {"e2e", "shipped"}),
    ],
)
def test_the_client_and_the_shell_run_everything_and_say_what_they_would_leave_out(
    chosen: ModuleType, gates: list[Any], change: list[str], reaches: set[str]
) -> None:
    decision = chosen.choose(change, gates)
    assert _run(decision) == JOBS and decision.everything
    would = {job for job, why in decision.would.items() if not why}
    assert set(decision.would) == JOBS and reaches <= would < JOBS
    kinds = [kind for kind in ("client", "desktop") if kind in decision.kind]
    readers = {path for kind in kinds for path in chosen.read_by()[kind]}
    assert readers and chosen._holding(readers, gates) <= would
    said = chosen.not_yet(decision)
    assert "leaves nothing out yet" in said
    for job in JOBS:
        assert (f"| {job} | only " in said) == (job not in would), job


def test_a_test_that_names_a_tree_is_read_with_it(chosen: ModuleType, tmp_path: Path) -> None:
    """Outside `quick` only: a gate file marked for it runs on every push whatever changed."""
    files = {
        "tests/gates/test_quick.py": 'pytestmark = pytest.mark.unit\nAT = REPO / "frontend"\n',
        "tests/gates/test_later.py": 'AT = REPO / "frontend" / "src"\n',
        "src/sift/kernel/tests/test_notes.py": 'TEXT = (ROOT / "CHANGELOG.md").read_text()\n',
        "src/sift/kernel/tests/test_site.py": 'PAGES = "docs-site/src/content"\n',
        "src/sift/slices/songs/tests/test_shell.py": 'MAIN = ROOT / "desktop" / "main.ts"\n',
        "src/sift/slices/songs/tests/test_plain.py": "FRONT = 1  # the frontend is not read here\n",
        "tests/gates/helper.py": 'AT = REPO / "frontend"\n',
        # Through a helper, through a helper of that helper, and through a conftest.
        "src/sift/slices/faces/tests/support.py": 'SHELL = ROOT / "desktop" / "package.json"\n',
        "src/sift/slices/faces/tests/more.py": "from .support import SHELL\n",
        "src/sift/slices/faces/tests/test_by_hand.py": "from .more import SHELL\n",
        "src/sift/slices/faces/tests/test_alone.py": "ONE = 1\n",
        "src/sift/slices/tags/tests/conftest.py": 'NOTES = ROOT / "docs" / "model-licences.md"\n',
        "src/sift/slices/tags/tests/test_tags.py": "TWO = 2\n",
        "tests/gates/test_leans.py": "from tests.gates.helper import AT\n",
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    assert chosen.read_by(tmp_path) == {
        "docs": (
            "src/sift/kernel/tests/test_notes.py",
            "src/sift/kernel/tests/test_site.py",
            "src/sift/slices/tags/tests/test_tags.py",
        ),
        "client": ("tests/gates/test_later.py", "tests/gates/test_leans.py"),
        "desktop": (
            "src/sift/slices/faces/tests/test_by_hand.py",
            "src/sift/slices/songs/tests/test_shell.py",
        ),
    }


def test_a_test_file_runs_the_shards_whose_gates_name_it(
    chosen: ModuleType, gates: list[Any]
) -> None:
    hardware = _shard_of(gates, "coverage: hardware probe gate")
    assert _run(chosen.choose([HARDWARE], gates)) == {hardware, "flaky"}
    assert _run(chosen.choose([NO_GATE], gates)) == {"ungated", "flaky"}
    assert _run(chosen.choose([HARDWARE, NO_GATE], gates)) == {hardware, "ungated", "flaky"}
    # A folder a gate names holds the files in it.
    songs = _shard_of(gates, "coverage: songs gate")
    paced = "src/sift/slices/songs/tests/test_paced_pages.py"
    assert _run(chosen.choose([paced], gates)) >= {songs, "flaky"}


def test_a_test_of_a_gate_in_parts_runs_every_part_and_the_whole(
    chosen: ModuleType, gates: list[Any]
) -> None:
    """The figure is the parts' together, so one part alone would fail it."""
    parts = {f"coverage-{one.shard}" for one in gates if ", part " in one.label}
    assert len(parts) > 1
    assert _run(chosen.choose([ACCESS], gates)) >= {*parts, "coverage-whole", "flaky"}


def test_a_test_file_beside_a_document_runs_everything(
    chosen: ModuleType, gates: list[Any]
) -> None:
    assert chosen.choose([HARDWARE, "CHANGELOG.md"], gates).everything


def test_a_slices_change_runs_everything_and_says_what_rule_d_would_leave_out(
    chosen: ModuleType, gates: list[Any]
) -> None:
    decision = chosen.choose(
        ["src/sift/slices/songs/router.py", "src/sift/slices/songs/tests/test_paced_pages.py"],
        gates,
    )
    assert decision.everything and decision.kind == "one slice: songs"
    skipped = {one.label for one in chosen.left_out_by_rule_d(decision.slices, gates)}
    kept = {one.label for one in gates} - skipped
    assert "coverage: hardware probe gate" in skipped
    assert kept >= {
        "coverage: songs gate",
        "coverage: application assembly gate",
        "coverage: composition gate",
    }
    parts = {
        one.label for one in gates if one.label.startswith("coverage: access rules gate, part")
    }
    assert len(parts) > 1 and kept >= parts
    said = chosen.rule_d(decision, gates)
    assert "hardware probe gate" in said and f"{len(skipped)} of {len(gates)}" in said
    two = chosen.choose(["src/sift/slices/songs/a.py", "src/sift/slices/logs/b.py"], gates)
    assert two.everything and two.kind == "several slices: logs, songs"
    # Any other change has nothing to say under it.
    assert "| nothing | 0 of" in chosen.rule_d(chosen.choose(["uv.lock"], gates), gates)


def test_rule_d_keeps_the_gates_of_a_slice_that_imports_the_changed_one(
    chosen: ModuleType, tmp_path: Path
) -> None:
    files = {
        "a/service.py": "",
        "b/service.py": "from sift.slices.a import service\n",
        "c/service.py": "from sift.slices import (\n    a,\n)\n",
        "d/tests/test_d.py": "from sift.slices.a import service\n",
    }
    for name, text in files.items():
        path = tmp_path / "src" / "sift" / "slices" / name
        path.parent.mkdir(parents=True)
        path.write_text(text, encoding="utf-8")
    gates = [chosen.Gate(one, 1, [f"src/sift/slices/{one}/tests"]) for one in "abcd"]
    left = chosen.left_out_by_rule_d(["a"], gates, tmp_path)
    assert [one.label for one in left] == ["d"]


@pytest.fixture
def planted(chosen: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Three commits in a repository of their own: a file, that file moved, and one on a branch."""

    def git(*args: str) -> str:
        who = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
        done = subprocess.run(
            ["git", *who, *args], cwd=tmp_path, capture_output=True, text=True, check=True
        )
        return done.stdout.strip()

    git("init", "-q", "-b", "main")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("the same words\n" * 20, encoding="utf-8")
    git("add", ".")
    git("commit", "-q", "-m", "one")
    first = git("rev-parse", "HEAD")
    git("switch", "-q", "-c", "beside")
    git("commit", "-q", "--allow-empty", "-m", "beside")
    beside = git("rev-parse", "HEAD")
    git("switch", "-q", "main")
    (tmp_path / "docs").mkdir()
    git("mv", "src/a.py", "docs/a.py")
    git("commit", "-q", "-m", "two")
    monkeypatch.setattr(chosen, "ROOT", tmp_path)
    return [first, git("rev-parse", "HEAD"), beside]


def test_a_file_that_moved_is_both_of_its_names(chosen: ModuleType, planted: list[str]) -> None:
    """Told as a rename it is only the new one, and code moved into the docs would run nothing."""
    first, second, _ = planted
    assert chosen.changed(first) == ["docs/a.py", "src/a.py"]
    assert chosen.changed(second) == []


def test_a_base_nobody_can_compare_with_runs_everything(
    chosen: ModuleType, gates: list[Any], planted: list[str]
) -> None:
    first, second, beside = planted
    for base in ("", "0" * 40, beside):
        assert chosen.changed(base) is None
        assert _run(chosen.decide("push", base, gates)) == JOBS, base
    # A run of the same commit again has no changed file.
    assert _run(chosen.decide("push", second, gates)) == JOBS
    for event in ("schedule", "workflow_dispatch"):
        assert _run(chosen.decide(event, first, gates)) == JOBS


def test_a_night_runs_nothing_on_a_tree_that_already_passed_whole(
    chosen: ModuleType, gates: list[Any], planted: list[str]
) -> None:
    """Only a night: a push is asked about its change, and a start by hand is asked to run."""
    first, _, _ = planted
    run = "https://github.com/o/r/actions/runs/7"
    night = chosen.decide("schedule", first, gates, run)
    assert _run(night) == set() and not night.everything
    assert all(run in why for why in night.not_run.values())
    assert _run(chosen.decide("workflow_dispatch", first, gates, run)) == JOBS
    assert _run(chosen.decide("push", first, gates, run)) == JOBS
    script = _workflow("suite.yml")["jobs"]["chosen"]["steps"][1]["run"]
    assert "git rev-parse 'HEAD^{tree}'" in script and "whole_runs.py passed" in script
    assert '--passed "$passed"' in script


def test_what_runs_is_printed_and_handed_to_the_jobs(
    chosen: ModuleType,
    listed: str,
    planted: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(chosen, "changed", lambda base: ["CHANGELOG.md"])
    told, out = tmp_path / "gates.txt", tmp_path / "out.txt"
    told.write_text(listed, encoding="utf-8")
    asked = ["decide", str(told), "--event", "push", "--base", planted[0], "--output", str(out)]
    assert chosen.main(asked) == 0
    said = capsys.readouterr().out
    assert planted[0][:12] in said and "| quick | run |" in said
    outputs = dict(line.split("=", 1) for line in out.read_text(encoding="utf-8").splitlines())
    not_run = json.loads(outputs["not_run"])
    assert set(not_run) == JOBS and not_run["ungated"] == "" and not_run["e2e"]
    for job, why in not_run.items():
        row = f"| {job} | not run: only the docs changed" if why else f"| {job} | run |"
        assert row in said, job
    assert "Would have skipped under rule d" in said
    assert outputs["everything"] == "false" and outputs["base"] == planted[0]


# ------------------------------------------------------------------------- the reds of a whole run


def test_a_red_is_put_to_rule_d_on_every_push_since_the_base(
    chosen: ModuleType, gates: list[Any]
) -> None:
    hardware = "coverage: hardware probe gate"
    pushes = {
        "a" * 40: ["src/sift/slices/songs/router.py"],
        "b" * 40: ["src/sift/slices/songs/router.py", "uv.lock"],
        "c" * 40: ["src/sift/slices/songs/router.py", "desktop/src/backend.ts"],
    }
    failed = [hardware, "coverage: songs gate", chosen.SHIPPED]
    rows = [line for line in chosen.reds(failed, pushes, gates).splitlines() if "`" in line]
    skipped = [tuple(row.split(" | ")[:2]) for row in rows if row.endswith("| skips it |")]
    assert len(rows) == 9
    assert skipped == [
        (f"| {hardware}", f"`{'a' * 12}`"),
        (f"| {hardware}", f"`{'c' * 12}`"),
        (f"| {chosen.SHIPPED}", f"`{'a' * 12}`"),
    ]
    assert "None: no gate is red" in chosen.reds([], pushes, gates)
    assert f"Nothing to compare with. Red: {hardware}" in chosen.reds([hardware], {}, gates)


def test_the_red_gates_are_read_where_the_shards_leave_them(
    chosen: ModuleType,
    listed: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for shard in range(1, SHARDS):
        folder = tmp_path / f"outcomes-coverage-{shard}"
        folder.mkdir()
        red = "coverage: hardware probe gate\n" if shard == 3 else ""
        (folder / "shard.gate-failed").write_text(red, encoding="utf-8")
    told = tmp_path / "gates.txt"
    told.write_text(listed, encoding="utf-8")
    monkeypatch.setattr("sys.stdin", io.StringIO("aaaa\nbbbb\n"))
    # The one before the base is no push since it.
    after = {"bbbb": ["src/sift/slices/songs/router.py"]}
    monkeypatch.setattr(chosen, "changed", lambda base, head: after.get(head))
    assert chosen.main(["reds", str(told), "--base", "0" * 40, "--failed", str(tmp_path)]) == 0
    said = capsys.readouterr().out
    assert "| coverage: hardware probe gate | `bbbb` | one slice: songs | skips it |" in said
    assert "aaaa" not in said
    assert "1 shard(s) ended before naming what was red in them." in said


# ------------------------------------------------------------------------- the workflows


def _workflow(name: str) -> dict[str, Any]:
    found: dict[str, Any] = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    return found


def _triggers(name: str) -> dict[str, Any]:
    """The `on:` block. YAML 1.1 reads a bare `on` key as the boolean True."""
    body: dict[Any, Any] = _workflow(name)
    found: dict[str, Any] = body.get("on", body.get(True, {}))
    return found


def test_no_workflow_is_left_out_by_the_paths_a_push_changes() -> None:
    """A run that never started reads like one that passed, to a person and to a required check."""
    read = 0
    for path in WORKFLOWS.glob("*.yml"):
        for event, given in _triggers(path.name).items():
            read += 1
            filtered = {"paths", "paths-ignore"} & set(given or {}) if event != "schedule" else ()
            assert not filtered, f"{path.name} filters {event} by {filtered}"
    assert read > 10, "the reader has stopped finding the triggers"


def _skips() -> dict[str, dict[str, Any]]:
    """Every job the chooser answers for, by its name, as the workflow that holds its steps has it."""
    jobs = _workflow("suite.yml")["jobs"]
    return {
        name: _workflow("browser.yml")["jobs"]["e2e"] if name == "e2e" else jobs[name]
        for name in {job if job == "coverage-whole" else job.split("-")[0] for job in JOBS}
    }


def test_a_job_with_nothing_to_run_starts_and_says_so() -> None:
    """Every step but the first waits on the choice, and the first says why the rest were left."""
    jobs = _workflow("suite.yml")["jobs"]
    assert set(jobs) - {"quick", "chosen", "whole"} == set(_skips())
    for name, body in _skips().items():
        said, *rest = body["steps"]
        assert said["if"] == "env.NOT_RUN != ''" and "not run: $NOT_RUN" in said["run"], name
        assert rest, name
        for step in rest:
            assert "env.NOT_RUN == ''" in str(step.get("if")), f"{name}: {step} runs regardless"

        given = jobs[name]
        asked = given["with"]["not_run"] if name == "e2e" else body["env"]["NOT_RUN"]
        place = {
            "coverage": "[format('coverage-{0}', matrix.shard)]",
            "coverage-whole": "['coverage-whole']",
        }.get(name, f".{name}")
        assert asked == f"${{{{ fromJSON(needs.chosen.outputs.not_run){place} }}}}", name
        assert "chosen" in given["needs"], name
    assert _skips()["e2e"]["env"]["NOT_RUN"] == "${{ inputs.not_run }}"


def test_no_job_is_left_out_whole_by_the_choice() -> None:
    """Skipped at the job, a required check would read as passed with nothing said."""
    for name, job in _workflow("suite.yml")["jobs"].items():
        assert "chosen" not in str(job.get("if")) and "NOT_RUN" not in str(job.get("if")), name
    assert "NOT_RUN" not in str(_workflow("browser.yml")["jobs"]["e2e"].get("if"))
    # The browser run's own night hands it no choice at all.
    assert _triggers("browser.yml")["workflow_call"]["inputs"]["not_run"]["default"] == ""


def test_the_choice_is_made_from_every_commit_and_every_shard() -> None:
    jobs = _workflow("suite.yml")["jobs"]
    job = jobs["chosen"]
    assert "needs" not in job, "it waits for something, and everything waits for it"
    assert job["permissions"] == {"contents": "read", "actions": "read"}
    checkout, choice = job["steps"]
    assert checkout["with"]["fetch-depth"] == 0, "the base may not be there to compare with"
    script = choice["run"]
    assert "set -euo pipefail" in script, "a choice that failed reads as one that was made"
    assert "scripts/whole_runs.py last" in script and "scripts/chosen.py decide" in script
    assert '--event "$GITHUB_EVENT_NAME"' in script and '--output "$GITHUB_OUTPUT"' in script
    assert "$GITHUB_STEP_SUMMARY" in script
    assert set(job["outputs"]) == {"not_run", "everything", "base"}
    assert jobs["coverage"]["strategy"]["matrix"]["shard"] == list(range(1, SHARDS + 1))
    for name in ("chosen", "whole"):
        said = "\n".join(str(step.get("run", "")) for step in jobs[name]["steps"])
        assert f"coverage_gates.sh --gates {SHARDS} >" in said, f"{name} deals other shards"


def _record(everything: str, results: str, folder: Path) -> str:
    """What the last job's first script hands on, run as the workflow runs it."""
    steps = _workflow("suite.yml")["jobs"]["whole"]["steps"]
    (step,) = [one for one in steps if one.get("id") == "record"]
    out = folder / "output"
    out.write_text("", encoding="utf-8")
    subprocess.run(
        [posix_bash(), "-e", "-o", "pipefail", "-c", step["run"]],
        cwd=REPO,
        capture_output=True,
        check=True,
        env={
            **os.environ,
            "EVERYTHING": everything,
            "RESULTS": results,
            "GITHUB_SHA": "0" * 40,
            "RUNNER_TEMP": folder.as_posix(),
            "GITHUB_OUTPUT": out.as_posix(),
            "GITHUB_STEP_SUMMARY": (folder / "summary").as_posix(),
        },
    )
    return out.read_text(encoding="utf-8")


def test_every_whole_run_that_ends_leaves_the_record_a_release_reads(tmp_path: Path) -> None:
    """Red too: a release asks how the newest whole run of its tree ended."""
    jobs = _workflow("suite.yml")["jobs"]
    green = " ".join(["success"] * (len(jobs) - 1))
    kept = _record("true", green, tmp_path)
    assert re.fullmatch(r"tree=[0-9a-f]{40}\n", kept), kept
    assert _record("false", green, tmp_path) == ""
    assert _record("", green, tmp_path) == ""
    for other in ("failure", "skipped"):
        assert _record("true", f"{green} {other}", tmp_path) == kept, other
        assert "did not pass" in (tmp_path / "summary").read_text(encoding="utf-8")

    whole = jobs["whole"]
    assert set(whole["needs"]) == set(jobs) - {"whole"}, "a job's red would not be in the run"
    assert whole["if"].startswith("${{ !cancelled() "), "a run cut short says nothing of its tree"
    assert whole["env"]["RESULTS"] == "${{ join(needs.*.result, ' ') }}"
    (record,) = [one for one in whole["steps"] if "upload-artifact" in str(one.get("uses"))]
    assert record["if"] == "steps.record.outputs.tree != ''"
    named = record["with"]["name"].replace("${{ steps.record.outputs.tree }}", "")
    assert f'RECORD = "{named}"' in (REPO / "scripts" / "whole_runs.py").read_text("utf-8")


def test_the_gates_write_which_of_them_failed(tmp_path: Path) -> None:
    """Run whole with the gates replaced: the file holds the red one, and is empty when none is."""
    text = (REPO / "scripts" / "coverage_gates.sh").read_text(encoding="utf-8")
    lists = (
        "red() {{ echo what it said; false; }}\n"
        'COV_LABELS=("coverage: good" "coverage: bad"); COV_FNS=(true {bad})\n'
    )
    marker = 'if [ "${#COV_LABELS[@]}" -ne "${#COV_FNS[@]}" ]; then'
    assert text.count(marker) == 1
    for bad, said in (("red", "coverage: bad\n"), ("true", "")):
        script = tmp_path / f"gates-{bad}.sh"
        script.write_text(
            text.replace(marker, lists.format(bad=bad) + marker), encoding="utf-8", newline="\n"
        )
        out = tmp_path / f"{bad}.gate-failed"
        subprocess.run(
            [posix_bash(), script.as_posix()],
            cwd=REPO,
            capture_output=True,
            env={**os.environ, "UV": "true", "COV_FAILED_FILE": out.as_posix()},
        )
        assert out.read_text(encoding="utf-8") == said
    [printed] = tmp_path.glob("*.gate-failed.*")
    assert printed.name == "red.gate-failed.coverage--bad.txt"
    assert printed.read_text(encoding="utf-8") == "what it said\n"
    steps = _workflow("suite.yml")["jobs"]["coverage"]["steps"]
    assert any(
        'COV_FAILED_FILE="$RUNNER_TEMP/outcomes/shard.gate-failed"' in str(one.get("run"))
        for one in steps
    )
