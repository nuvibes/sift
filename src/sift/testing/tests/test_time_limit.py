# SPDX-License-Identifier: AGPL-3.0-or-later
"""A test past its limit is ended and named, with its stack, once; the others go on."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

#: A limit short enough to wait for, and a file allowed longer than it.
_SETTINGS = """
[pytest]
time_limit = 4
time_limits =
    test_long.py 30
"""

_TESTS = """
import sqlite3
import time


def test_quick():
    assert True


def test_sleeps(tmp_path):
    (tmp_path / "kept").write_text("what a test leaves when its process is ended")
    time.sleep(120)


def test_inside_one_statement():
    # It never gives the interpreter up: nothing written in Python could end it.
    endless = "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n) SELECT count(*) FROM n"
    sqlite3.connect(":memory:").execute(endless).fetchall()


def test_after_them():
    time.sleep(0.2)
"""

_LONG = """
import time


def test_allowed_longer():
    time.sleep(6)
"""

#: Long enough for a cold interpreter on a loaded machine to start workers twice over.
_PATIENCE_SECONDS = 170


def _run(folder: Path, *asked: str) -> subprocess.CompletedProcess[str]:
    (folder / "pytest.ini").write_text(_SETTINGS, encoding="utf-8")
    (folder / "test_made.py").write_text(_TESTS, encoding="utf-8")
    (folder / "test_long.py").write_text(_LONG, encoding="utf-8")
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "sift.testing.time_limit",
            "-p",
            "no:cacheprovider",
            "--rootdir",
            str(folder),
            "--basetemp",
            str(folder / "made"),
            *asked,
        ],
        cwd=folder,
        capture_output=True,
        text=True,
        timeout=_PATIENCE_SECONDS,
        check=False,
    )


def test_a_hang_under_workers_is_named_with_its_stack_and_run_once(tmp_path: Path) -> None:
    run = _run(tmp_path, "-n", "2", "--reruns", "2", "-rR")
    said = run.stdout
    assert run.returncode == 1, said[-3000:] + run.stderr[-3000:]
    # Once each: a hang run again is three limits long, and a rerun is counted in this line.
    counted = said.strip().splitlines()[-1]
    assert "2 failed, 3 passed" in counted and "rerun" not in counted, said[-3000:]
    for hung in ("test_sleeps", "test_inside_one_statement"):
        name = f"test_made.py::{hung}"
        assert f"timed out: {name} ran past its limit of 4 s" in said
        assert f"timed out: {name} after 4 s" in said
        assert f"in {hung}" in said, "the stack does not reach the test"
    assert said.count("Timeout (0:00:04)!") == 2
    # What an ended worker left is gone with the run.
    assert said.count("left by a worker that was ended") == 1
    for line in said.splitlines():
        if "left by a worker that was ended" in line:
            removed = line.split("removed ", 1)[1].split(", left by", 1)[0]
            assert not Path(removed).exists(), removed


def test_a_file_allowed_longer_has_its_own_limit(tmp_path: Path) -> None:
    run = _run(tmp_path, "-n", "0", "test_long.py")
    assert run.returncode == 0 and "1 passed" in run.stdout, run.stdout[-3000:] + run.stderr[-3000:]


def test_a_hang_with_no_workers_ends_the_run_with_its_stack(tmp_path: Path) -> None:
    run = _run(tmp_path, "-n", "0", "test_made.py", "-k", "quick or sleeps")
    assert run.returncode == 1
    assert "Timeout (0:00:04)!" in run.stderr and "in test_sleeps" in run.stderr, run.stderr[-3000:]


def test_a_hang_with_the_worker_plugin_off_ends_the_run_with_its_stack(tmp_path: Path) -> None:
    run = _run(tmp_path, "-p", "no:xdist", "test_made.py", "-k", "quick or sleeps")
    assert run.returncode == 1, run.stdout[-2000:] + run.stderr[-2000:]
    assert "Timeout (0:00:04)!" in run.stderr and "in test_sleeps" in run.stderr, run.stderr[-3000:]


def test_a_worker_that_dies_for_another_reason_is_not_called_a_hang(tmp_path: Path) -> None:
    (tmp_path / "test_dies.py").write_text(
        "import os\n\n\ndef test_dies():\n    os._exit(3)\n", encoding="utf-8"
    )
    run = _run(tmp_path, "-n", "2", "test_dies.py")
    assert run.returncode == 1, run.stdout[-3000:] + run.stderr[-3000:]
    assert "timed out" not in run.stdout and "crashed" in run.stdout, run.stdout[-3000:]
