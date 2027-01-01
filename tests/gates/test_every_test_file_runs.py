# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
import importlib.util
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
SHARDS = REPO / ".github" / "scripts" / "shard_tests.py"
SUITE = REPO / ".github" / "workflows" / "suite.yml"


def _bash(script: str) -> list[str]:
    done = subprocess.run(
        [posix_bash(), "-c", script],
        cwd=REPO,
        capture_output=True,
        encoding="utf-8",
        check=True,
        env={"PATH": "/usr/bin:/bin"},
    )
    return done.stdout.splitlines()


def _asked(gated: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, str(SHARDS), "--ungated"], input=gated.encode(), capture_output=True
    )


@pytest.fixture(scope="module")
def shards() -> ModuleType:
    spec = importlib.util.spec_from_file_location("shard_tests_under_test", SHARDS)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def named() -> list[str]:
    return _bash("bash scripts/coverage_gates.sh --paths")


@pytest.fixture(scope="module")
def handed(tmp_path_factory: pytest.TempPathFactory) -> list[str]:
    folder = tmp_path_factory.mktemp("gates").as_posix()
    return _bash(
        f'cd "{REPO.as_posix()}"; . scripts/coverage_gates.sh; '
        "uvstub() { shift; "
        f'if [ "$1" = python ]; then shift; "{Path(sys.executable).as_posix()}" "$@"; return; fi; '
        "shift; local one; "
        'for one in "$@"; do case "$one" in src/*|tests/*) echo "$one" ;; esac; done; }; '
        f'export UV=uvstub COVERAGE_FILE="{folder}/data" COV_PARTS="{folder}/parts"; '
        ': > "$COVERAGE_FILE"; for gate in "${COV_FNS[@]}"; do "$gate" || exit; done'
    )


def _files_of(paths: list[str], collected: list[str]) -> set[str]:
    found = set()
    for path in set(paths):
        inside = {one for one in collected if one == path or one.startswith(f"{path}/")}
        assert inside, f"a gate names {path}, which holds no test file"
        found |= inside
    return found


def test_every_test_file_is_in_a_gate_or_among_the_rest(
    shards: ModuleType, handed: list[str]
) -> None:
    collected = shards.collected_files()
    assert len(collected) > 300, f"only {len(collected)} test files: the reader stopped reading"
    gated = _files_of(handed, collected)
    assert len(gated) > 300, f"the gates run only {len(gated)} files: the reader stopped reading"
    said = _asked("\n".join(_bash("bash scripts/coverage_gates.sh --paths")))
    assert said.returncode == 0, said.stderr
    assert b"\r" not in said.stdout, "a carriage return would be read as part of a file's name"
    rest = said.stdout.decode().splitlines()

    nowhere = sorted(set(collected) - gated - set(rest) - set(shards.ALONE))
    assert not nowhere, f"test files the suite never runs: {nowhere}"
    assert len(set(rest)) == len(rest) and not set(rest) & gated, "a file runs in both"
    assert not set(rest) & set(shards.ALONE), "a file with a job of its own runs twice"


def test_the_gates_run_the_paths_they_say_they_name(
    shards: ModuleType, named: list[str], handed: list[str]
) -> None:
    collected = shards.collected_files()
    assert _files_of(named, collected) == _files_of(handed, collected)


def test_a_new_test_file_is_among_the_rest_until_a_gate_names_it(
    shards: ModuleType, named: list[str]
) -> None:
    beside = "src/sift/kernel/tests/test_nobody_named_yet.py"
    inside = "src/sift/slices/browse/tests/test_nobody_named_yet.py"
    assert "src/sift/slices/browse/tests" in named
    assert shards.ungated([beside, inside], named) == [beside]
    assert shards.ungated(["src/a_b/test_x.py"], ["src/a"]) == ["src/a_b/test_x.py"]


@pytest.mark.parametrize("gated", ["", "src/sift/no_such_folder/tests\n"], ids=["none", "gone"])
def test_a_list_of_paths_that_cannot_be_read_runs_nothing(gated: str) -> None:
    said = _asked(gated)
    assert said.returncode == 1 and not said.stdout


def test_the_suite_runs_the_gates_the_rest_and_the_file_kept_alone() -> None:
    jobs: dict[str, Any] = yaml.safe_load(SUITE.read_text(encoding="utf-8"))["jobs"]
    scripts = {
        name: "\n".join(str(step.get("run", "")) for step in job.get("steps", []))
        for name, job in jobs.items()
    }
    rest = " ".join(scripts["ungated"].replace("\\\n", " ").split())
    assert "set -euo pipefail" in rest, "a list that fails to be read does not stop the job"
    assert (
        "bash scripts/coverage_gates.sh --paths | uv run python .github/scripts/shard_tests.py "
        '--ungated > "$RUNNER_TEMP/ungated.txt"'
    ) in rest
    assert 'mapfile -t files < "$RUNNER_TEMP/ungated.txt"' in rest and '"${files[@]}"' in rest
    assert "coverage_gates.sh --shard" in scripts["coverage"]
    assert "shard_tests.py --alone" in scripts["authz"], "nothing runs the file kept alone"


DENIES = re.compile(r"""["']/deny["']""")


def test_every_test_that_denies_a_folder_runs_first_in_the_first_windows_job() -> None:
    jobs: dict[str, Any] = yaml.safe_load(SUITE.read_text(encoding="utf-8"))["jobs"]
    runs = [str(step.get("run", "")) for step in jobs["authz"]["steps"]]
    early = next(at for at, run in enumerate(runs) if "kernel/tests/test_paths.py" in run)
    assert early < next(at for at, run in enumerate(runs) if "shard_tests.py --alone" in run)
    named = {
        path: test
        for path, _, test in (one.partition("::") for one in re.findall(r"src/\S+", runs[early]))
    }
    denying = {
        path.relative_to(REPO).as_posix(): text
        for path in sorted((REPO / "src" / "sift").rglob("test_*.py"))
        if DENIES.search(text := path.read_text(encoding="utf-8"))
    }
    assert named.keys() == denying.keys(), "the step and the tests that deny a folder differ"
    for path, test in named.items():
        for one in ast.parse(denying[path]).body if test else ():
            if DENIES.search(ast.get_source_segment(denying[path], one) or ""):
                assert getattr(one, "name", "") == test, f"{path} denies a folder outside {test}"
