# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which test files one shard of the suite runs.

    python .github/scripts/shard_tests.py <index> <count>   the files of shard <index> of <count>
    python .github/scripts/shard_tests.py --alone           the files that run in a job of their own
    python .github/scripts/shard_tests.py --ungated         every other file no coverage gate runs,
                                                            the gates' paths read a line each
    python .github/scripts/shard_tests.py --deal <index> <count> <path>...
                                                            that share of the files named, a folder
                                                            being every test file under it

Every test file under pytest's `testpaths` lands in exactly one shard with nothing to keep up to
date: a new test file or a new slice is in a shard the moment it exists. The suite runs a gate's
files in its coverage shards and asks for the rest with `--ungated`, on whose standard input
`scripts/coverage_gates.sh --paths` writes; the hunt runs them all in shards. These are dealt by
how long each file takes, so they end together: a run is as long as its longest shard. The times
are in scripts/test_file_seconds.tsv; a file with no line there counts as the middle one. A file
slow enough to dominate a shard goes in ALONE and gets a job of its own.
"""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

#: Files run in a job of their own rather than in a shard, each because it alone is a large part of
#: the suite's wall clock.
ALONE = ("tests/gates/test_authz_matrix.py",)

#: How long each test file took on a hosted runner: seconds, a tab, the file.
SECONDS = ROOT / "scripts" / "test_file_seconds.tsv"


def declared_testpaths(root: Path = ROOT) -> tuple[str, ...]:
    """The directories pytest collects from, as `pyproject.toml` declares them."""
    config = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    return tuple(config["tool"]["pytest"]["ini_options"]["testpaths"])


def collected_files(root: Path = ROOT) -> list[str]:
    """Every test module pytest would collect, as sorted POSIX paths relative to the root."""
    found = {
        path.relative_to(root).as_posix()
        for where in declared_testpaths(root)
        for pattern in ("test_*.py", "*_test.py")
        for path in (root / where).rglob(pattern)
        if "node_modules" not in path.parts
    }
    return sorted(found)


def recorded_seconds(path: Path = SECONDS) -> dict[str, float]:
    """Each file's recorded seconds. No file of times, or a line that is not one, is no time."""
    if not path.is_file():
        return {}
    found: dict[str, float] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        seconds, _, name = line.partition("\t")
        try:
            found[name.strip()] = float(seconds)
        except ValueError:
            continue
    return found


def deal(
    files: list[str], index: int, count: int, seconds: dict[str, float] | None = None
) -> list[str]:
    """Share `index` of `count`: the longest file first, each to whichever share is lightest so
    far, the lower number on a tie. The same answer on every machine, and every file in one share.
    """
    if count < 1 or not 0 <= index < count:
        raise ValueError(f"shard {index} of {count} does not exist")
    known = recorded_seconds() if seconds is None else seconds
    timed = sorted(known[name] for name in files if name in known)
    # The middle recorded time, for a file nobody has timed yet.
    middle = timed[len(timed) // 2] if timed else 1.0
    loads = [0.0] * count
    mine: list[str] = []
    for name in sorted(files, key=lambda one: (-known.get(one, middle), one)):
        lightest = loads.index(min(loads))
        loads[lightest] += known.get(name, middle)
        if lightest == index:
            mine.append(name)
    return sorted(mine)


def shard(
    files: list[str], index: int, count: int, seconds: dict[str, float] | None = None
) -> list[str]:
    """Shard `index` of `count` of the suite: its share of every file but the ALONE ones."""
    return deal([name for name in files if name not in ALONE], index, count, seconds)


def ungated(files: list[str], gated: list[str]) -> list[str]:
    """The files at or under none of the paths the gates name, but the ALONE ones."""
    under = tuple(f"{path.rstrip('/')}/" for path in gated)
    return [name for name in files if name not in ALONE and not f"{name}/".startswith(under)]


def opened(paths: list[str], files: list[str]) -> list[str]:
    """The test files these paths name, each once: a folder is every one of `files` under it."""
    found: set[str] = set()
    for path in paths:
        under = f"{path.rstrip('/')}/"
        # A folder that holds none stays a folder, which `main` refuses to run.
        found.update([name for name in files if name.startswith(under)] or [path])
    return sorted(found)


def main(argv: list[str]) -> int:
    if argv == ["--alone"]:
        chosen = list(ALONE)
    elif argv == ["--ungated"]:
        gated = sys.stdin.read().split()
        unread = [path for path in gated if not (ROOT / path).exists()]
        if unread or not gated:
            # Read as nothing, the gates' whole list would run here a second time.
            sys.stderr.write(f"shard_tests: no gate paths, or some that are not there: {unread}\n")
            return 1
        chosen = ungated(collected_files(), gated)
    elif len(argv) == 2 and all(one.isdigit() for one in argv):
        chosen = shard(collected_files(), int(argv[0]), int(argv[1]))
    elif len(argv) > 3 and argv[0] == "--deal" and all(one.isdigit() for one in argv[1:3]):
        chosen = deal(opened(argv[3:], collected_files()), int(argv[1]), int(argv[2]))
    else:
        sys.stderr.write(__doc__ or "")
        return 2
    missing = [name for name in chosen if not (ROOT / name).is_file()]
    if missing or not chosen:
        # A shard that runs nothing passes; say so instead.
        sys.stderr.write(f"shard_tests: nothing to run, or missing files: {missing}\n")
        return 1
    # Bytes, so the lines end in a bare newline on Windows too: the shell that reads them keeps a
    # carriage return as part of the name, and pytest then finds no such file and runs nothing.
    sys.stdout.buffer.write(("\n".join(chosen) + "\n").encode())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
