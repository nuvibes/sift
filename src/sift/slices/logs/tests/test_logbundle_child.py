# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from sift.slices.logs.tests.test_logbundle import PLANTED, read, write

pytestmark = pytest.mark.integration


def test_run_as_a_child_it_makes_the_archive_with_the_accounts_folder_taken_out(
    tmp_path: Path,
) -> None:
    home = tmp_path / "Wrenfield"
    home.mkdir()
    lines = ["could not open D:\\Wrenfield\\clip.mp4", *(line for line, _value in PLANTED.values())]
    write(tmp_path / "app", "backend.log", lines)
    out, app = tmp_path / "logs.zip", str(tmp_path / "app")
    env = {**os.environ, "USERPROFILE": str(home), "HOME": str(home)}

    done = subprocess.run(
        [sys.executable, "-I", "-m", "sift.logbundle", "--out", str(out), "--app-logs", app],
        env=env,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )

    assert done.returncode == 0, done.stderr
    held = read(out)["app/backend.log"]
    assert "D:\\[redacted]\\clip.mp4" in held
    assert not [value for _line, value in PLANTED.values() if value in held]


def test_it_imports_nothing_but_the_standard_library_and_the_redaction_rules() -> None:
    probe = (
        "import sys; before = set(sys.modules); import sift.logbundle; "
        "print(*sorted(m for m in set(sys.modules) - before "
        "if m.split('.')[0] not in sys.stdlib_module_names))"
    )

    done = subprocess.run(
        [sys.executable, "-I", "-c", probe],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=True,
    )

    assert done.stdout.split() == [
        "sift",
        "sift.kernel",
        "sift.kernel.long_paths",
        "sift.kernel.redaction",
        "sift.logbundle",
    ]
