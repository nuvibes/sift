# SPDX-License-Identifier: AGPL-3.0-or-later
"""A test run that is cut leaves no program behind, one started and not yet running included."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from sift.testing.eventually import until_here

pytestmark = pytest.mark.integration

_CUT = """
import os, subprocess, sys
from pathlib import Path

def test_cut():
    suspended = 0x4
    child = subprocess.Popen([sys.executable, "-c", "pass"], creationflags=suspended)
    Path("child").write_text(str(child.pid))
    os._exit(7)
"""


def _running(pid: int) -> bool:
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32")
    may_wait, still_running = 0x0010_0000, 0x102
    kernel32.OpenProcess.restype = ctypes.c_void_p
    handle = kernel32.OpenProcess(may_wait, False, pid)
    if not handle:
        return False
    try:
        return bool(kernel32.WaitForSingleObject(ctypes.c_void_p(handle), 0) == still_running)
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


@pytest.mark.skipif(sys.platform != "win32", reason="Windows holds a running program's file")
def test_a_run_that_is_cut_takes_what_it_started_with_it(tmp_path: Path) -> None:
    (tmp_path / "test_cut.py").write_text(_CUT, encoding="utf-8")
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    plugins = ("-p", "no:cacheprovider", "-p", "sift.testing.own_children")
    ran = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", *plugins],
        cwd=tmp_path,
        capture_output=True,
        check=False,
    )
    assert ran.returncode == 7, ran.stdout
    child = int((tmp_path / "child").read_text())
    until_here(lambda: not _running(child), "the program ends with the run that started it")
