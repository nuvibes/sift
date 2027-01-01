# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def client_source(root: Path, *suffixes: str) -> list[Path]:
    found = [path for suffix in suffixes for path in root.rglob(f"*{suffix}")]
    return sorted(path for path in found if not path.name.endswith((".test.ts", ".d.ts")))


def posix_bash() -> str:
    # quirk: On Windows bash on the PATH is usually the WSL launcher in System32, not Git's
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
    if found and "system32" not in found.lower():
        return found
    raise RuntimeError("no POSIX bash was found. Install Git for Windows, or set SIFT_BASH to one.")
