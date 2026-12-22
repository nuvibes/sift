# SPDX-License-Identifier: AGPL-3.0-or-later
"""A passed test's text is let go, and a failed test's is still shown whole."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

#: Counts, as the run ends, the texts its reports and its tests still hold.
_CONFTEST = """
def pytest_sessionfinish(session):
    kept = session.config.pluginmanager.get_plugin("terminalreporter").stats
    reports = sum(len(one.sections) for kind in ("", "passed") for one in kept.get(kind, ()))
    tests = sum(len(item._report_sections) for item in session.items)
    print(f"held: {reports} by reports, {tests} by tests")
"""

_SPEAKS = """
import pytest

@pytest.fixture
def speaks():
    print("said in setup")
    yield
    print("said in teardown")

def test_one(speaks):
    print("said by the test")
    assert {holds}
"""

#: Long enough for a cold interpreter importing the kernel on a loaded machine.
_PATIENCE_SECONDS = 120


def _said(folder: Path, *asked: str, holds: bool) -> str:
    (folder / "conftest.py").write_text(_CONFTEST, encoding="utf-8")
    (folder / "test_speaks.py").write_text(_SPEAKS.format(holds=holds), encoding="utf-8")
    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "sift.testing.passed_output",
            "-p",
            "no:cacheprovider",
            "--rootdir",
            str(folder),
            *asked,
            "test_speaks.py",
        ],
        cwd=folder,
        capture_output=True,
        text=True,
        timeout=_PATIENCE_SECONDS,
        check=False,
    )
    assert run.returncode == (0 if holds else 1), run.stdout[-3000:] + run.stderr[-3000:]
    return run.stdout


def test_a_passed_tests_text_is_let_go(tmp_path: Path) -> None:
    assert "held: 0 by reports, 0 by tests" in _said(tmp_path, holds=True)


def test_a_failed_tests_text_is_shown_from_every_phase(tmp_path: Path) -> None:
    said = _said(tmp_path, holds=False)
    for phase in ("said in setup", "said by the test", "said in teardown"):
        assert phase in said


def test_a_passed_tests_text_is_shown_to_a_run_that_asks(tmp_path: Path) -> None:
    said = _said(tmp_path, "-rP", holds=True)
    for phase in ("said in setup", "said by the test", "said in teardown"):
        assert phase in said
