# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SRC = Path(__file__).resolve().parents[2] / "src" / "sift"

ALLOWED = {
    "kernel/subprocess.py": "the streaming runner a person waits on, one tool at a time",
}

ON_LOOP_LAUNCH = re.compile(r"create_subprocess_(exec|shell)\(")


def _launches() -> dict[str, int]:
    found: dict[str, int] = {}
    for path in SRC.rglob("*.py"):
        if "tests" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        count = sum(
            1
            for line in text.splitlines()
            if ON_LOOP_LAUNCH.search(line) and not line.lstrip().startswith("#")
        )
        if count:
            found[path.relative_to(SRC).as_posix()] = count
    return found


def test_no_new_on_loop_launch() -> None:
    launches = _launches()
    strays = sorted(set(launches) - set(ALLOWED))
    assert not strays, (
        "these files launch a tool on the event loop, which on Windows holds every request for "
        "the length of the operating system's process creation. Launch through "
        "`kernel.subprocess.run` or `capture` instead:\n  " + "\n  ".join(strays)
    )


def test_the_allowed_launches_are_still_there() -> None:
    launches = _launches()
    gone = sorted(one for one in ALLOWED if one not in launches)
    assert not gone, f"allowed but no longer launching, so take them off the list: {gone}"
    assert launches["kernel/subprocess.py"] == 1
