# SPDX-License-Identifier: AGPL-3.0-or-later
"""What every gate that reads the browser client's source tree shares."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def client_source(root: Path, *suffixes: str) -> list[Path]:
    """Every browser-client source file under `root`, in a stable order, without generated
    declarations or test files."""
    found = [path for suffix in suffixes for path in root.rglob(f"*{suffix}")]
    return sorted(path for path in found if not path.name.endswith((".test.ts", ".d.ts")))


def posix_bash() -> str:
    """The shell the repository's `.sh` scripts run with, as an absolute path: on Windows `bash` on
    PATH is usually the WSL launcher in System32, which cannot reach this checkout. SIFT_BASH
    overrides."""
    override = os.environ.get("SIFT_BASH")
    if override:
        return override
    if sys.platform != "win32":
        return "bash"
    for candidate in (
        Path(r"C:\Program Files\Git\bin\bash.exe"),
        Path(r"C:\Program Files (x86)\Git\bin\bash.exe"),
    ):
        if candidate.is_file():
            return str(candidate)
    found = shutil.which("bash")
    # Anything under the system directory is that launcher.
    if found and "system32" not in found.lower():
        return found
    raise RuntimeError("no POSIX bash was found. Install Git for Windows, or set SIFT_BASH to one.")
