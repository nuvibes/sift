# SPDX-License-Identifier: AGPL-3.0-or-later
"""A check that makes a throwaway repository cannot set up the one it was run from.

Git hands a hook `GIT_DIR`, and from a linked worktree it names the shared repository. A
`git init` that inherits it leaves the throwaway folder alone and initializes that repository
again, as a bare one, after which no command in its main checkout runs. So every `git init` in a
script a hook can run drops git's own variables first.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]

#: The shell's way to forget the repository a hook was started for.
FORGET = "unset $(git rev-parse --local-env-vars)"


def test_every_git_init_in_a_script_forgets_the_callers_repository() -> None:
    scripts = sorted((REPO / "scripts").glob("*.sh"))
    assert len(scripts) > 5, "the reader has stopped finding the scripts"
    found = 0
    for path in scripts:
        code = "\n".join(
            line
            for line in path.read_text(encoding="utf-8").splitlines()
            if not line.lstrip().startswith("#")
        )
        # One command: the lines a trailing backslash joins.
        for command in re.split(r"(?<!\\)\n", code):
            if re.search(r"\bgit init\b", command):
                found += 1
                assert FORGET in command.split("git init")[0], (
                    f"{path.name} runs `git init` with the caller's GIT_DIR still set"
                )
    assert found, "no script runs `git init` any more: this rule reads nothing"
