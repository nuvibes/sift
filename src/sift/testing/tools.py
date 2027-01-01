# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import shlex
import subprocess
import sys
from pathlib import Path
from textwrap import dedent

import pytest

ON_WINDOWS = sys.platform == "win32"

REAL_PYTHON = getattr(sys, "_base_executable", None) or sys.executable


def stand_in_tool(directory: Path, name: str, body: str) -> str:
    directory.mkdir(parents=True, exist_ok=True)
    program = directory / f"{name}-stand-in.py"
    program.write_text(dedent(body).lstrip("\n"), encoding="utf-8", newline="\n")

    if ON_WINDOWS:
        launcher = directory / f"{name}.cmd"
        launcher.write_text(
            f'@echo off\r\n"{REAL_PYTHON}" "{program}" %*\r\n', encoding="utf-8", newline="\n"
        )
        return str(launcher)

    launcher = directory / name
    launcher.write_text(
        f'#!/bin/sh\nexec {shlex.quote(REAL_PYTHON)} {shlex.quote(str(program))} "$@"\n',
        encoding="utf-8",
        newline="\n",
    )
    launcher.chmod(0o755)
    return str(launcher)


POSIX_ONLY = pytest.mark.skipif(
    ON_WINDOWS,
    reason=(
        "Set up with mechanisms Windows does not have: creating a symbolic link needs a privilege "
        "an ordinary account does not hold (WinError 1314), and chmod does not take a directory's "
        "read or write permission away there. Where the guarantee is about escaping a root it is "
        "proved on Windows by a junction instead, which needs no privilege."
    ),
)

WINDOWS_ONLY = pytest.mark.skipif(not ON_WINDOWS, reason="a junction is a Windows reparse point")


def junction(link: Path, target: Path) -> None:
    made = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert made.returncode == 0, made.stderr


def a_full_path(*parts: str) -> str:
    return str(Path(Path(sys.executable).anchor) / Path(*parts))
