# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a run's tests did, as lists a person reads.

    python .github/scripts/outcomes.py browser <report.json> <dir>   a Playwright JSON report, as
                                                                     the files pytest writes
    python .github/scripts/outcomes.py job <dir>                     one job's lists, as Markdown
    python .github/scripts/outcomes.py run <root>                    every job's flaky tests
    python .github/scripts/outcomes.py hunt <root> <copies>          every copy's failed tests

A folder of outcomes holds `<name>.failed` and `<name>.flaky` files, one test a line: `pytest
--outcomes` writes a pair a session, and `browser` writes one pair from a Playwright report. A
flaky test failed and then passed when it was run again. `run` and `hunt` read a root with one
such folder for each artifact of a workflow run, named `outcomes-<job>` and
`outcomes-<copy>-<job>`, print the combined list as Markdown and write it to `<root>/flaky-tests.txt`
or `<root>/failed-tests.txt`.

Standard library only: the jobs that combine the lists install nothing.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

PREFIX = "outcomes-"


def read(folder: Path, kind: str) -> set[str]:
    """Every test the folder's `.failed` or `.flaky` files name."""
    return {
        line
        for path in sorted(folder.glob(f"*.{kind}"))
        for line in path.read_text(encoding="utf-8").splitlines()
        if line
    }


def browser_tests(suite: dict[str, Any], above: tuple[str, ...] = ()) -> dict[str, set[str]]:
    """The tests of a Playwright report's suite by status, each named by file and titles."""
    found: dict[str, set[str]] = defaultdict(set)
    # A file's own suite is titled with the file's name, which every spec under it carries too.
    titles = above if suite.get("title") == suite.get("file") else (*above, suite.get("title", ""))
    for spec in suite.get("specs", []):
        name = " > ".join(part for part in (spec["file"], *titles, spec["title"]) if part)
        for test in spec.get("tests", []):
            found[test["status"]].add(name)
    for inner in suite.get("suites", []):
        for status, names in browser_tests(inner, titles).items():
            found[status] |= names
    return found


def browser(report: Path, folder: Path) -> None:
    body = json.loads(report.read_text(encoding="utf-8"))
    found: dict[str, set[str]] = defaultdict(set)
    for suite in body.get("suites", []):
        for status, names in browser_tests(suite).items():
            found[status] |= names
    folder.mkdir(parents=True, exist_ok=True)
    for kind, status in (("failed", "unexpected"), ("flaky", "flaky")):
        lines = "".join(f"{one}\n" for one in sorted(found[status]))
        (folder / f"browser.{kind}").write_text(lines, encoding="utf-8")


def listing(title: str, lines: list[str], none: str) -> str:
    body = "\n".join(f"- `{line}`" for line in lines) if lines else none
    return f"### {title}\n\n{body}\n\n"


def job(folder: Path) -> str:
    if not any(folder.glob("*.flaky")):
        return listing("Tests", [], "No test session reported: the lists are missing.")
    flaky, failed = sorted(read(folder, "flaky")), sorted(read(folder, "failed"))
    return listing(f"Passed only when run again: {len(flaky)}", flaky, "None.") + listing(
        f"Failed: {len(failed)}", failed, "None."
    )


def artifacts(root: Path) -> list[tuple[str, Path]]:
    """`(name without the prefix, folder)` for each downloaded artifact."""
    return [
        (path.name.removeprefix(PREFIX), path)
        for path in sorted(root.iterdir())
        if path.is_dir() and path.name.startswith(PREFIX)
    ]


def run(root: Path) -> str:
    where: dict[str, set[str]] = defaultdict(set)
    for name, folder in artifacts(root):
        for test in read(folder, "flaky"):
            where[test].add(name)
    lines = [f"{test}  ({', '.join(sorted(jobs))})" for test, jobs in sorted(where.items())]
    (root / "flaky-tests.txt").write_text("".join(f"{one}\n" for one in lines), encoding="utf-8")
    return listing(f"Passed only when run again: {len(lines)}", lines, "None.")


def hunt(root: Path, copies: int) -> str:
    """Each failed test with how many copies it failed in, the most often first."""
    failed_in: dict[str, set[str]] = defaultdict(set)
    for name, folder in artifacts(root):
        copy = name.split("-", 1)[0]
        for test in read(folder, "failed"):
            failed_in[test].add(copy)
    ranked = sorted(failed_in.items(), key=lambda item: (-len(item[1]), item[0]))
    lines = [f"{len(which)} of {copies}  {test}" for test, which in ranked]
    (root / "failed-tests.txt").write_text("".join(f"{one}\n" for one in lines), encoding="utf-8")
    return listing(f"Failed in at least one of {copies} copies: {len(lines)}", lines, "None.")


def main(argv: list[str]) -> int:
    match argv:
        case ["browser", report, folder]:
            browser(Path(report), Path(folder))
        case ["job", folder]:
            sys.stdout.write(job(Path(folder)))
        case ["run", root]:
            sys.stdout.write(run(Path(root)))
        case ["hunt", root, copies] if copies.isdigit():
            sys.stdout.write(hunt(Path(root), int(copies)))
        case _:
            sys.stderr.write(__doc__ or "")
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
