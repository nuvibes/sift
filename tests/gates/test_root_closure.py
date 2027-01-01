# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
ROOT_ENTRIES = Path(__file__).resolve().parent / "data" / "root_entries.txt"


def declared() -> set[str]:
    lines = ROOT_ENTRIES.read_text(encoding="utf-8").splitlines()
    return {line.strip() for line in lines if line.strip() and not line.startswith("#")}


def top_level(paths: list[str]) -> set[str]:
    return {path.split("/", 1)[0] for path in paths if path}


def _tracked() -> list[str]:
    listed = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO, capture_output=True, encoding="utf-8", check=True
    )
    return listed.stdout.split("\0")


def test_the_root_holds_only_what_is_declared() -> None:
    extra = top_level(_tracked()) - declared()
    assert not extra, (
        f"tracked at the repository root and not declared: {sorted(extra)}. A scratch file does "
        "not belong in the repository; a real new entry is a line in tests/gates/data/"
        "root_entries.txt."
    )


def test_nothing_declared_is_missing() -> None:
    gone = declared() - top_level(_tracked())
    assert not gone, f"declared in root_entries.txt and not tracked: {sorted(gone)}"


def test_a_scratch_file_at_the_root_is_refused() -> None:
    planted = ["msg.txt", "run.bat", "notes.tmp", "src/sift/main.py", "README.md"]
    assert top_level(planted) - declared() == {"msg.txt", "run.bat", "notes.tmp"}
