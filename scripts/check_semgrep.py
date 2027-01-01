#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# quirk: Semgrep scans a target given by name even when .semgrepignore or its size limit leaves it out

from __future__ import annotations

import re
import sys
from collections.abc import Collection
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import venv_tool
from named_files import named

ROOT = Path(__file__).resolve().parents[1]
OWN_FILES = (
    "semgrep/",
    ".semgrepignore",
    "scripts/check_semgrep.py",
    "scripts/venv_tool.py",
    "scripts/tools/semgrep_pinned.py",
    "scripts/tools/semgrep_pinned.py.lock",
)
SCAN = (
    *("semgrep", "scan", "--config", "semgrep/"),
    *("--error", "--quiet", "--disable-version-check"),
)
# quirk: Windows refuses a command line past 32,767 characters
LONGEST = 24_000

_GLOB = re.compile(r"[\\*?\[\]!{}]")


def command(only: Collection[str] | None) -> list[str]:
    patterns = [
        part
        for name in sorted(only or ())
        for part in ("--include", "/" + _GLOB.sub(r"\\\g<0>", name))
    ]
    if sum(len(part) + 3 for part in patterns) > LONGEST:
        patterns = []
    return [*SCAN, *patterns]


def main(argv: list[str]) -> int:
    return venv_tool.main(command(named(argv, OWN_FILES, ROOT)))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
