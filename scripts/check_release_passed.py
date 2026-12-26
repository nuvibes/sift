# SPDX-License-Identifier: AGPL-3.0-or-later
"""A published release was built from a commit the suite, quick checks included, passed.

    python scripts/check_release_passed.py <owner/repository> <commit>

scripts/release.py refuses to publish a commit that did not pass. This asks the same question
again from outside, after the release is out, with the same rule (`release_gates.suite_verdict`),
so a release made any other way does not go unnoticed. Reads GitHub through `gh api`; an answer
that cannot be read is not a pass.

Standard library only.
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable

import release_gates

Ask = Callable[[str], dict[str, object] | None]


def ask_github(path: str) -> dict[str, object] | None:
    """One API read, or None when GitHub did not answer with an object."""
    done = subprocess.run(["gh", "api", path], capture_output=True, text=True, check=False)
    if done.returncode != 0:
        return None
    try:
        found = json.loads(done.stdout)
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


def not_passed(repository: str, commit: str, ask: Ask | None = None) -> list[str]:
    """What stands against each needed workflow on `commit`, a sentence each; empty when all passed."""
    ask = ask or ask_github
    found = []
    for workflow in release_gates.NEEDED:
        said = release_gates.suite_verdict(
            ask(release_gates.runs_path(repository, commit, workflow)), commit, workflow
        )
        if said is not None:
            found.append(said)
    return found


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        sys.stderr.write(__doc__ or "")
        return 2
    repository, commit = argv
    against = not_passed(repository, commit)
    for said in against:
        print(f"::error::{said}")
    if not against:
        print(f"{', '.join(release_gates.NEEDED)} passed on {commit[:12]}.")
    return 1 if against else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
