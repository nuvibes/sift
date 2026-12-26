# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every test file pytest would collect is run by the suite: by a coverage gate, in the job for the
files no gate names (`ungated`), or in the one that runs a file alone (`authz`).

The coverage gates are the suite's test run, and a gate runs only the paths it names. A new test
file is in no gate until somebody names it, and a file nothing runs is a test that passes by not
existing. So the rest is read off the gates themselves, and what the gates hand pytest is held here
to what they say they name.
"""

from __future__ import annotations

import importlib.util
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
        text=True,
        check=True,
        env={"PATH": "/usr/bin:/bin"},
    )
    return done.stdout.splitlines()


def _asked(gated: str) -> subprocess.CompletedProcess[bytes]:
    """`shard_tests.py --ungated` as the workflow runs it, given the gates' paths."""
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
    """The paths the gates say they name."""
    return _bash("bash scripts/coverage_gates.sh --paths")


@pytest.fixture(scope="module")
def handed(tmp_path_factory: pytest.TempPathFactory) -> list[str]:
    """What every gate hands pytest, with uv replaced by a line for each path. A gate in parts asks
    the real dealer for its share, so what is read is the parts' files and not the whole's."""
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
    """The test files pytest collects for these paths: a file is itself, a folder all it holds."""
    found = set()
    for path in set(paths):
        inside = {one for one in collected if one == path or one.startswith(f"{path}/")}
        assert inside, f"a gate names {path}, which holds no test file"
        found |= inside
    return found


def test_every_test_file_is_in_a_gate_or_among_the_rest(
    shards: ModuleType, handed: list[str]
) -> None:
    """A file in none of the three is a test that never runs."""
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
    """A path said and not run would leave its files to nobody."""
    collected = shards.collected_files()
    assert _files_of(named, collected) == _files_of(handed, collected)


def test_a_new_test_file_is_among_the_rest_until_a_gate_names_it(
    shards: ModuleType, named: list[str]
) -> None:
    beside = "src/sift/kernel/tests/test_nobody_named_yet.py"
    inside = "src/sift/slices/browse/tests/test_nobody_named_yet.py"
    assert "src/sift/slices/browse/tests" in named
    assert shards.ungated([beside, inside], named) == [beside]
    # A folder's name that another's begins with holds nothing of the other's.
    assert shards.ungated(["src/a_b/test_x.py"], ["src/a"]) == ["src/a_b/test_x.py"]


@pytest.mark.parametrize("gated", ["", "src/sift/no_such_folder/tests\n"], ids=["none", "gone"])
def test_a_list_of_paths_that_cannot_be_read_runs_nothing(gated: str) -> None:
    """Read as no gate at all, it would run the whole suite in the job for the rest."""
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
