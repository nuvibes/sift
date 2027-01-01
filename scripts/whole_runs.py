# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whether the whole suite passed on a tree, and where it last did on main.

    python scripts/whole_runs.py passed <owner/repository> <tree>   the run's address, or nothing
    python scripts/whole_runs.py last <owner/repository>            its commit, or nothing
    python scripts/whole_runs.py pushes <owner/repository>          the newest hundred pushes to
                                                                    main, the oldest first

A green run of suite.yml is not a whole one: a push runs only what its change can reach
(scripts/chosen.py). A run that ran every job leaves an artifact named after its tree when it ends,
red or green, so a commit that changes nothing in the tree owes no second run, and the newest whole
run of a tree is the one that speaks for it. An artifact alone proves nothing, since a pull
request's run can leave one of any name: the run that left it is read too.

Standard library only.
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable

SUITE = "suite.yml"
RECORD = "whole-run-"
STARTED_HERE = ("push", "schedule", "workflow_dispatch")

Ask = Callable[[str], dict[str, object] | None]


def ask_github(path: str) -> dict[str, object] | None:
    done = subprocess.run(["gh", "api", path], capture_output=True, encoding="utf-8", check=False)
    if done.returncode != 0:
        return None
    try:
        found = json.loads(done.stdout)
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


def records_path(repository: str, tree: str) -> str:
    return f"repos/{repository}/actions/artifacts?name={RECORD}{tree}&per_page=100"


def run_path(repository: str, run: object) -> str:
    return f"repos/{repository}/actions/runs/{run}"


def _listed(answer: dict[str, object] | None, key: str) -> list[dict[str, object]]:
    listed = (answer or {}).get(key)
    return [one for one in listed if isinstance(one, dict)] if isinstance(listed, list) else []


def _tree_of(run: dict[str, object]) -> object:
    commit = run.get("head_commit")
    return commit.get("tree_id") if isinstance(commit, dict) else None


def _of_the_suite(run: dict[str, object]) -> bool:
    return (
        run.get("event") in STARTED_HERE
        and str(run.get("path")).partition("@")[0] == f".github/workflows/{SUITE}"
    )


def _green(run: dict[str, object]) -> bool:
    return run.get("conclusion") == "success" and _of_the_suite(run)


def _began(run: dict[str, object]) -> str:
    return str(run.get("run_started_at") or run.get("created_at") or "")


def passed(repository: str, tree: str, ask: Ask = ask_github) -> str | None:
    ended = []
    for record in _listed(ask(records_path(repository, tree)), "artifacts"):
        by = record.get("workflow_run")
        if record.get("name") != RECORD + tree or not isinstance(by, dict):
            continue
        run = ask(run_path(repository, by.get("id")))
        if run is not None and _of_the_suite(run) and _tree_of(run) == tree:
            ended.append(run)
    if not ended:
        return None
    newest = max(ended, key=_began)
    return str(newest.get("html_url")) if newest.get("conclusion") == "success" else None


def against(repository: str, tree: str, ask: Ask = ask_github) -> str | None:
    return None if passed(repository, tree, ask) is not None else not_passed(tree)


def not_passed(tree: str) -> str:
    return (
        f"the newest whole run of {SUITE} on the tree {tree[:12]} has not passed, or there is "
        "none, or this login cannot see the repository's runs. One still running says nothing "
        "until it ends: wait for it, or start one by hand on the branch or the tag, then publish."
    )


def last(repository: str, ask: Ask = ask_github) -> str | None:
    runs = f"repos/{repository}/actions/workflows/{SUITE}/runs"
    for run in _listed(ask(f"{runs}?branch=main&status=success&per_page=50"), "workflow_runs"):
        name = f"{RECORD}{_tree_of(run)}"
        if not _green(run):
            continue
        kept = ask(f"{run_path(repository, run.get('id'))}/artifacts?name={name}")
        if any(one.get("name") == name for one in _listed(kept, "artifacts")):
            return str(run.get("head_sha"))
    return None


def pushes(repository: str, ask: Ask = ask_github) -> list[str]:
    runs = f"repos/{repository}/actions/workflows/{SUITE}/runs"
    found = _listed(ask(f"{runs}?branch=main&event=push&per_page=100"), "workflow_runs")
    return [str(run.get("head_sha")) for run in reversed(found)]


def main(argv: list[str]) -> int:
    found: list[str | None]
    match argv:
        case ["passed", repository, tree]:
            found = [passed(repository, tree)]
        case ["last", repository]:
            found = [last(repository)]
        case ["pushes", repository]:
            found = [*pushes(repository)]
        case _:
            sys.stderr.write(__doc__ or "")
            return 2
    print("".join(f"{one}\n" for one in found if one), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
