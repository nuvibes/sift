# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every hosted run keeps how long its test files and its coverage gates took, and one script
turns a run's record into the two files the shards are dealt by.

The shards are dealt by recorded times, and times nobody can record again go stale without
anything going red: the shards drift apart and the run gets longer. So the pieces are pinned
together: what the suite keeps, where, and that the script reads exactly that.
"""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

from tests.gates import posix_bash

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
SUITE = REPO / ".github" / "workflows" / "suite.yml"


@pytest.fixture
def seconds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """scripts/ci_seconds.py, writing into this test's folder."""
    spec = importlib.util.spec_from_file_location(
        "ci_seconds_under_test", REPO / "scripts" / "ci_seconds.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "FILES", tmp_path / "files.tsv")
    monkeypatch.setattr(module, "GATES", tmp_path / "gates.tsv")
    return module


def kept(run: Path, artifact: str, name: str, text: str) -> None:
    folder = run / artifact
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text, encoding="utf-8")


def test_a_runs_record_becomes_the_two_files(seconds: ModuleType, tmp_path: Path) -> None:
    first, second, third = (tmp_path / name for name in ("one", "two", "three"))
    kept(first, "outcomes-tests-1", "a.file-seconds", "10.0\tsrc/t_a.py\n")
    kept(first, "outcomes-authz", "b.file-seconds", "30.0\ttests/t_z.py\n")
    kept(first, "outcomes-coverage-2", "c.file-seconds", "999.0\tsrc/t_a.py\n")
    kept(first, "outcomes-coverage-2", "shard.gate-seconds", "40\tcoverage: a gate\n")
    kept(second, "outcomes-tests-1", "a.file-seconds", "20.0\tsrc/t_a.py\n")
    kept(second, "outcomes-coverage-2", "shard.gate-seconds", "60\tcoverage: a gate\n")
    kept(third, "outcomes-tests-1", "a.file-seconds", "90.0\tsrc/t_a.py\n")
    kept(third, "outcomes-coverage-2", "shard.gate-seconds", "45\tcoverage: a gate\n")
    seconds.GATES.write_text("# Kept.\n7\tcoverage: gone\n", encoding="utf-8")

    assert seconds.main([str(first), str(second), str(third)]) == 0
    files = seconds.FILES.read_text(encoding="utf-8")
    assert files.startswith("# How long each test file took")
    assert files.endswith("\n20.0\tsrc/t_a.py\n30.0\ttests/t_z.py\n"), "a coverage session counted"
    assert seconds.GATES.read_text(encoding="utf-8") == "# Kept.\n45\tcoverage: a gate\n"


def test_a_checkouts_own_record_is_one_run_of_the_tests(
    seconds: ModuleType, tmp_path: Path
) -> None:
    run = tmp_path / "local"
    run.mkdir()
    (run / "a.file-seconds").write_text("3.0\tsrc/t_a.py\n", encoding="utf-8")
    (run / "b.file-seconds").write_text("4.5\tsrc/t_b.py\n", encoding="utf-8")
    assert seconds.main([str(run)]) == 0
    assert seconds.FILES.read_text(encoding="utf-8").endswith(
        "\n3.0\tsrc/t_a.py\n4.5\tsrc/t_b.py\n"
    )
    assert not seconds.GATES.exists(), "no gate was timed, and the file was written anyway"


def test_nothing_to_read_is_said_and_writes_nothing(seconds: ModuleType, tmp_path: Path) -> None:
    (tmp_path / "empty").mkdir()
    assert seconds.main([str(tmp_path / "empty")]) == 1
    assert seconds.main([]) == 2 and seconds.main([str(tmp_path / "absent")]) == 2
    assert not seconds.FILES.exists() and not seconds.GATES.exists()


def test_the_gates_write_their_times_in_the_shape_they_are_read_in(tmp_path: Path) -> None:
    script = (
        '. scripts/coverage_gates.sh; COV_LABELS=("coverage: a gate" "coverage: b gate"); '
        f'COV_SECS=(12 345); cov_write_times "{(tmp_path / "in" / "t.gate-seconds").as_posix()}"'
    )
    subprocess.run(
        [posix_bash(), "-c", script], cwd=REPO, check=True, env={"PATH": "/usr/bin:/bin"}
    )
    written = (tmp_path / "in" / "t.gate-seconds").read_text(encoding="utf-8")
    assert written == "12\tcoverage: a gate\n345\tcoverage: b gate\n"


def test_the_suite_keeps_the_times_where_the_script_reads_them() -> None:
    jobs: dict[str, Any] = yaml.safe_load(SUITE.read_text(encoding="utf-8"))["jobs"]

    def runs(name: str) -> str:
        return "\n".join(str(step.get("run", "")) for step in jobs[name]["steps"])

    def kept_as(name: str) -> str:
        found = [
            step["with"]["name"]
            for step in jobs[name]["steps"]
            if "outcomes" in str(step.get("uses"))
        ]
        assert len(found) == 1, name
        return "outcomes-" + str(found[0])

    for name in ("tests", "authz"):
        assert '--outcomes "$RUNNER_TEMP/outcomes"' in runs(name), name
        assert kept_as(name).startswith(("outcomes-tests-", "outcomes-authz")), name
    assert 'COV_TIMES_FILE="$RUNNER_TEMP/outcomes/shard.gate-seconds"' in runs("coverage")
    assert kept_as("coverage").startswith("outcomes-coverage-")
