#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The commit hook's semgrep scan: the files named, or the whole tree.

    python scripts/check_semgrep.py src/sift/main.py

Every rule under `semgrep/` matches inside one file, so a commit needs only its own files. They are
passed as `--include` patterns over the whole scan rather than as targets: semgrep scans a target it
is given by name even when `.semgrepignore` or its size limit leaves that file out of the tree's scan.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Collection
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import venv_tool
from named_files import named

ROOT = Path(__file__).resolve().parents[1]
#: What this check is made of: a change to one can change the verdict on any file.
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
#: Windows refuses a command line past 32,767 characters, so a longer list reads the whole tree.
LONGEST = 24_000

_GLOB = re.compile(r"[\\*?\[\]!{}]")


def command(only: Collection[str] | None) -> list[str]:
    """The scan of the tree, or of the files in `only`, each a pattern anchored at the root."""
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
