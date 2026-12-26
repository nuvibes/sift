# SPDX-License-Identifier: AGPL-3.0-or-later
"""A published release was built from a tree the whole suite, quick checks included, passed.

    python scripts/check_release_passed.py <owner/repository> <commit>

scripts/release.py refuses to publish a tree that did not pass. This asks the same question
again from outside, after the release is out, with the same rule (`whole_runs.against`),
so a release made any other way does not go unnoticed. Reads GitHub through `gh api`; an answer
that cannot be read is not a pass.

Standard library only.
"""

from __future__ import annotations

import sys

import whole_runs


def not_passed(repository: str, commit: str, ask: whole_runs.Ask | None = None) -> str | None:
    """What stands against `commit`, in a sentence, or None when its tree passed."""
    ask = ask or whole_runs.ask_github
    tree = (ask(f"repos/{repository}/git/commits/{commit}") or {}).get("tree")
    sha = tree.get("sha") if isinstance(tree, dict) else None
    if not isinstance(sha, str):
        return f"GitHub does not say which tree {commit[:12]} holds, so nothing says it passed."
    return whole_runs.against(repository, sha, ask)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        sys.stderr.write(__doc__ or "")
        return 2
    repository, commit = argv
    against = not_passed(repository, commit)
    if against is not None:
        print(f"::error::{commit[:12]}: {against}")
        return 1
    print(f"The whole suite passed on the tree of {commit[:12]}.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
