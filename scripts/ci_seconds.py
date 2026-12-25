# SPDX-License-Identifier: AGPL-3.0-or-later
"""Record again how long each test file and each coverage gate takes, from real runs.

    python scripts/ci_seconds.py <run>...

Each <run> is a folder holding one suite run's `outcomes-*` artifacts, as
`gh run download <id> --pattern 'outcomes-*' --dir <run>` leaves them. The test shards' and the
authz job's folders carry `*.file-seconds` (written by `pytest --outcomes`), the coverage shards'
`*.gate-seconds` (written by scripts/coverage_gates.sh). A folder that holds `*.file-seconds`
itself, as `pytest --outcomes <run>` on a checkout leaves it, is read as one run of the tests.

Rewrites scripts/test_file_seconds.tsv and scripts/coverage_gate_seconds.tsv, each below its own
leading comment, with the middle time over the runs given. A kind no run carries is left as it is.

Standard library only.
"""

from __future__ import annotations

import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = ROOT / "scripts" / "test_file_seconds.tsv"
GATES = ROOT / "scripts" / "coverage_gate_seconds.tsv"

#: The jobs whose sessions run each test file once, without coverage.
PLAIN = ("outcomes-tests-", "outcomes-authz")
COVERAGE = "outcomes-coverage-"


def lines(folder: Path, kind: str) -> dict[str, float]:
    """One folder's seconds by name: a name several sessions timed is their sum."""
    found: dict[str, float] = defaultdict(float)
    for path in sorted(folder.glob(f"*.{kind}")):
        for line in path.read_text(encoding="utf-8").splitlines():
            seconds, _, name = line.partition("\t")
            if name:
                found[name] += float(seconds)
    return dict(found)


def one_run(run: Path) -> tuple[dict[str, float], dict[str, float]]:
    """A run's test files and its gates, each with its seconds."""
    files: dict[str, float] = dict(lines(run, "file-seconds"))
    gates: dict[str, float] = {}
    for folder in sorted(one for one in run.iterdir() if one.is_dir()):
        if folder.name.startswith(PLAIN):
            for name, seconds in lines(folder, "file-seconds").items():
                files[name] = files.get(name, 0.0) + seconds
        elif folder.name.startswith(COVERAGE):
            gates.update(lines(folder, "gate-seconds"))
    return files, gates


def middle(runs: list[dict[str, float]]) -> dict[str, float]:
    """Each name's middle time over the runs that timed it."""
    seen: dict[str, list[float]] = defaultdict(list)
    for run in runs:
        for name, seconds in run.items():
            seen[name].append(seconds)
    return {name: statistics.median(times) for name, times in seen.items()}


def rewrite(path: Path, times: dict[str, float], heading: str, places: int) -> None:
    """The file's leading comment, or `heading` for a new file, then a line a name."""
    kept = heading
    if path.is_file():
        text = path.read_text(encoding="utf-8").splitlines(keepends=True)
        kept = "".join(line for line in text if line.startswith("#")) or heading
    body = "".join(f"{times[name]:.{places}f}\t{name}\n" for name in sorted(times))
    path.write_text(kept + body, encoding="utf-8", newline="\n")


FILES_HEADING = """\
# How long each test file took on a hosted Windows runner, in seconds, then the file.
#
# Read by .github/scripts/shard_tests.py to deal the test files into shards of about equal
# length. A file with no line here is taken to be of the middle length, so a new file needs none,
# and a line for a file that is gone weighs nothing. Written by scripts/ci_seconds.py from a run's
# own record: record them again when the shards have drifted apart.
"""


def main(argv: list[str]) -> int:
    runs = [Path(one) for one in argv]
    if not runs or not all(run.is_dir() for run in runs):
        sys.stderr.write(__doc__ or "")
        return 2
    read = [one_run(run) for run in runs]
    files = middle([files for files, _ in read if files])
    gates = middle([gates for _, gates in read if gates])
    if files:
        rewrite(FILES, files, FILES_HEADING, 1)
    if gates:
        # Whole seconds: the shell that deals the gates reads no fraction.
        rewrite(GATES, gates, "", 0)
    print(f"{len(files)} test files and {len(gates)} gates timed over {len(runs)} run(s)")
    return 0 if files or gates else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
