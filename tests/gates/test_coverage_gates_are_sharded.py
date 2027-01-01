# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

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
GATES = REPO / "scripts" / "coverage_gates.sh"
SECONDS = REPO / "scripts" / "coverage_gate_seconds.tsv"
SUITE = REPO / ".github" / "workflows" / "suite.yml"

_NOT_GATES = {"_cov", "_cov_gate_worker"}


def _bash(script: str) -> list[str]:
    done = subprocess.run(
        [posix_bash(), "-c", ". scripts/coverage_gates.sh; " + script],
        cwd=REPO,
        capture_output=True,
        encoding="utf-8",
        check=True,
        env={"PATH": "/usr/bin:/bin"},
    )
    return done.stdout.splitlines()


def _shard(k: int, n: int, before: str = "") -> list[str]:
    return _bash(f"{before} cov_take_shard {k} {n} && printf '%s\\n' \"${{COV_LABELS[@]}}\"")


def _recorded() -> dict[str, int]:
    lines = [line for line in SECONDS.read_text(encoding="utf-8").splitlines() if line[:1] != "#"]
    return {label: int(seconds) for seconds, label in (line.split("\t") for line in lines)}


def _matrix_width() -> int:
    text = SUITE.read_text(encoding="utf-8")
    job = text[text.index("\n  coverage:") :]
    listed = re.search(r"shard: \[([0-9, ]+)\]", job)
    said = re.search(r'--shard "\$\{\{ matrix\.shard \}\}/(\d+)"', job)
    assert listed is not None and said is not None, "the coverage job is not a shard matrix"
    shards = [int(one) for one in listed.group(1).split(",")]
    assert shards == list(range(1, len(shards) + 1)), shards
    assert int(said.group(1)) == len(shards), "the matrix and its `/N` disagree"
    return len(shards)


def test_every_defined_gate_is_listed_once_and_the_lists_agree() -> None:
    defined = set(re.findall(r"^(_cov_[a-z0-9_]+)\(\)", GATES.read_text(encoding="utf-8"), re.M))
    labels = _bash("printf '%s\\n' \"${COV_LABELS[@]}\"")
    functions = _bash("printf '%s\\n' \"${COV_FNS[@]}\"")
    assert len(labels) == len(functions)
    assert len(set(labels)) == len(labels) and len(set(functions)) == len(functions)
    assert set(functions) == defined - _NOT_GATES


@pytest.mark.parametrize("n", [1, 2, 5])
def test_every_gate_is_in_exactly_one_shard(n: int) -> None:
    everything = _bash("printf '%s\\n' \"${COV_LABELS[@]}\"")
    dealt = [label for k in range(1, n + 1) for label in _shard(k, n)]
    assert sorted(dealt) == sorted(everything)


def test_the_workflows_shards_deal_every_gate_once() -> None:
    n = _matrix_width()
    everything = _bash("printf '%s\\n' \"${COV_LABELS[@]}\"")
    dealt = [label for k in range(1, n + 1) for label in _shard(k, n)]
    assert sorted(dealt) == sorted(everything)


def test_the_workflows_shards_end_together() -> None:
    n = _matrix_width()
    recorded = _recorded()
    middle = sorted(recorded.values())[len(recorded) // 2]
    loads = [sum(recorded.get(label, middle) for label in _shard(k, n)) for k in range(1, n + 1)]
    even = sum(loads) / n
    longest = max(recorded, key=lambda label: recorded[label])
    assert recorded[longest] <= even, f"cut it into parts, it is longer than a shard: {longest}"
    assert max(loads) <= even * 7 / 6, loads


def test_every_recorded_time_names_a_gate_there_is() -> None:
    everything = set(_bash("printf '%s\\n' \"${COV_LABELS[@]}\""))
    assert set(_recorded()) <= everything, sorted(set(_recorded()) - everything)


def test_a_gate_nobody_has_timed_is_still_dealt_once() -> None:
    everything = _bash("printf '%s\\n' \"${COV_LABELS[@]}\"")
    untimed = "COV_SECONDS_FILE=/nowhere/at/all;"
    dealt = [label for k in range(1, 5) for label in _shard(k, 4, untimed)]
    assert sorted(dealt) == sorted(everything)
    sizes = {len(_shard(k, 4, untimed)) for k in range(1, 5)}
    assert max(sizes) - min(sizes) <= 1


def test_a_shard_that_does_not_exist_is_refused() -> None:
    for spec in ("0 6", "7 6", "a 6", "1 0"):
        refused = subprocess.run(
            [posix_bash(), "-c", f". scripts/coverage_gates.sh; cov_take_shard {spec}"],
            cwd=REPO,
            capture_output=True,
            encoding="utf-8",
            env={"PATH": "/usr/bin:/bin"},
        )
        assert refused.returncode == 2, spec


def _cov_with_a_stub_uv(before: str) -> list[str]:
    return _bash(
        'export TMPDIR="$PWD"; uvstub() { echo "$COVERAGE_FILE"; }; export UV=uvstub; '
        f'{before} _cov a; echo "after=${{COVERAGE_FILE:-unset}}"'
    )


def test_a_gate_sourced_alone_measures_into_a_file_of_its_own_and_clears_it_up() -> None:
    handed, after = _cov_with_a_stub_uv("")
    assert "sift-cov." in handed, handed
    assert not Path(handed).exists(), "the lone call's data file was not cleared up"
    assert after == "after=unset"


def test_a_data_file_already_chosen_is_the_one_a_gate_measures_into() -> None:
    handed, after = _cov_with_a_stub_uv("export COVERAGE_FILE=chosen/data.cov;")
    assert handed == "chosen/data.cov"
    assert after == "after=chosen/data.cov"


def _asked_of_pytest(inner: int) -> str:
    (line,) = _bash(f'uvstub() {{ echo "$*"; }}; export UV=uvstub COV_INNER={inner}; _cov a')
    return line


def test_a_gates_workers_are_handed_one_test_at_a_time() -> None:
    assert " -n 4 --maxschedchunk 1 " in _asked_of_pytest(4)
    assert " -n " not in _asked_of_pytest(1) and "maxschedchunk" not in _asked_of_pytest(1)


def _part_gates() -> dict[str, int]:
    return {
        name: int(count)
        for name, count in (one.split() for one in _bash("printf '%s\\n' \"${COV_PART_GATES[@]}\""))
    }


def test_every_part_of_a_gate_in_parts_is_a_gate_in_the_lists() -> None:
    functions = _bash("printf '%s\\n' \"${COV_FNS[@]}\"")
    parts = _part_gates()
    assert parts, "no gate runs in parts, and this file still holds one to it"
    for name, count in parts.items():
        listed = sorted(one for one in functions if re.fullmatch(rf"_cov_{name}_\d+", one))
        assert listed == [f"_cov_{name}_{k}" for k in range(1, count + 1)], name
        assert _bash(f"cov_parts_of {name}") == [str(count)]


@pytest.fixture(scope="module")
def shards() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "shard_tests_under_test", REPO / ".github" / "scripts" / "shard_tests.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_HANDED = (
    f'uvstub() {{ shift 2; "{Path(sys.executable).as_posix()}" "$@"; }}; export UV=uvstub; '
    'COVERAGE_FILE="$(mktemp)" COV_PARTS="$(mktemp -d)"; '
    'trap \'rm -rf "$COVERAGE_FILE" "$COV_PARTS"\' EXIT; '
    'cov_measured() { shift; local one; for one in "$@"; do '
    'case "$one" in --*) ;; *) echo "$one" ;; esac; done; }; '
)


def _held_once(shards: ModuleType, parts: list[list[str]], whole: list[str]) -> None:
    files = sorted(one for part in parts for one in part)
    assert all(parts), "a part with nothing to run"
    assert len(set(files)) == len(files), "a file runs in two parts"
    collected = shards.collected_files()
    named = {path.rstrip("/") for path in whole}
    assert set(files) == {
        one for one in collected if named & {one, *(at.as_posix() for at in Path(one).parents)}
    }


def test_the_parts_of_each_gate_in_parts_are_the_gates_files_once_each(shards: ModuleType) -> None:
    for name, count in _part_gates().items():
        parts = [_bash(f"{_HANDED} _cov_{name}_{k}") for k in range(1, count + 1)]
        whole = _bash(f'{_HANDED} cov_part() {{ shift 3; cov_measured 0 "$@"; }}; _cov_{name}_1')
        _held_once(shards, parts, whole)


def test_a_folder_a_gate_in_parts_names_is_dealt_file_by_file(shards: ModuleType) -> None:
    whole = [
        "src/sift/slices/messages/tests",
        "src/sift/slices/messages/tests/test_messages_kinds.py",
        "src/sift/slices/logs/tests/",
        "src/sift/kernel/tests/test_paths.py",
    ]
    asked = " ".join(whole)
    parts = [_bash(f"{_HANDED} cov_part mixed {k} 3 {asked} --cov=sift") for k in (1, 2, 3)]
    _held_once(shards, parts, whole)
    assert all(one.endswith(".py") for part in parts for one in part)


def test_a_folder_with_no_test_file_is_not_a_part_that_passed() -> None:
    said = _bash(f"{_HANDED} cov_part none 1 1 src/sift/slices/gone/tests --cov=sift; echo rc=$?")
    assert said == ["rc=2"]


def test_the_parts_of_a_list_of_files_are_every_file_once(shards: ModuleType) -> None:
    files = [f"t/test_{at}.py" for at in range(11)]
    timed = {"t/test_3.py": 90.0, "t/test_7.py": 40.0, "t/test_9.py": 1.0}
    for seconds in ({}, timed):
        parts = [shards.deal(files, index, 3, seconds) for index in range(3)]
        assert sorted(one for part in parts for one in part) == sorted(files)
        assert all(parts)
    alone = shards.deal(files, 0, 3, timed)
    assert "t/test_3.py" in alone and "t/test_7.py" not in alone, "the two longest share a part"


def _wholes(functions: str, given: str) -> list[str]:
    return _bash(
        'COV_DIR="$(mktemp -d)"; COV_PART_GATES=("slow 2"); '
        f"COV_FNS=({functions}); COV_RCS=(); "
        'for at in "${!COV_FNS[@]}"; do COV_RCS+=(0); : > "$COV_DIR/$at.out"; done; '
        'cov_whole() { echo "whole of $1"; }; '
        f'cov_wholes_here "{given}"; '
        'echo "rcs=${COV_RCS[*]}"; cat "$COV_DIR"/*.out; rm -rf "$COV_DIR"'
    )


def test_a_gates_whole_is_taken_where_every_part_ran() -> None:
    assert _wholes("_cov_other _cov_slow_1 _cov_slow_2", "") == ["rcs=0 0 0", "whole of slow"]


def test_parts_kept_for_another_job_are_left_to_it() -> None:
    assert _wholes("_cov_slow_1 _cov_other", "kept/here") == ["rcs=0 0"]


def test_a_part_whose_whole_nothing_takes_fails() -> None:
    rcs, said = _wholes("_cov_slow_2 _cov_other", "")
    assert rcs == "rcs=1 0"
    assert "only 1 of the 2 parts of the slow gate ran here" in said


@pytest.mark.parametrize(("live", "said"), [("", []), ("1", [">> running a gate", "one", "two"])])
def test_a_gate_asked_for_live_is_printed_as_it_runs_and_kept_the_same(
    live: str, said: list[str]
) -> None:
    printed = _bash(
        'COV_DIR="$(mktemp -d)"; COV_FNS=(gate); COV_LABELS=("a gate"); '
        f"COV_LIVE={live}; gate() {{ echo one; echo two >&2; return 3; }}; _cov_gate_worker 0; "
        'echo "kept: $(paste -sd, "$COV_DIR/0.out") $(cut -d" " -f1 "$COV_DIR/0.meta")"; '
        'rm -rf "$COV_DIR"'
    )
    assert [one for one in printed if one] == [*said, "kept: one,two 3"]


def test_the_suite_keeps_each_shards_parts_and_one_job_takes_the_whole() -> None:
    jobs: dict[str, Any] = yaml.safe_load(SUITE.read_text(encoding="utf-8"))["jobs"]
    shard = "\n".join(str(step.get("run", "")) for step in jobs["coverage"]["steps"])
    assert 'COV_PARTS="$RUNNER_TEMP/coverage-parts"' in shard
    kept = [
        step["with"]
        for step in jobs["coverage"]["steps"]
        if "upload-artifact" in str(step.get("uses"))
    ]
    assert [one["name"] for one in kept] == ["coverage-parts-${{ matrix.shard }}"]
    whole = jobs["coverage-whole"]
    assert whole["needs"] == ["chosen", "coverage"]
    assert whole["runs-on"] == jobs["coverage"]["runs-on"]
    steps = "\n".join(str(step.get("run", "")) for step in whole["steps"])
    assert "--pattern 'coverage-parts-*'" in steps
    assert 'coverage_gates.sh --whole "$RUNNER_TEMP/coverage-parts"' in steps


def test_a_shard_that_runs_out_still_keeps_what_its_finished_gates_left() -> None:
    job = yaml.safe_load(SUITE.read_text(encoding="utf-8"))["jobs"]["coverage"]
    steps = job["steps"]
    (gates,) = [one for one in steps if "coverage_gates.sh --shard" in str(one.get("run"))]
    assert gates["timeout-minutes"] < job["timeout-minutes"], "the job is cancelled first"
    kept = steps[steps.index(gates) + 1 :]
    assert kept, "nothing is kept after the gates"
    assert all("!cancelled()" in str(one.get("if")) for one in kept), kept
