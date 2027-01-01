# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a library of any size on the real schema, and time the reads that must not grow with it.

    python scripts/scale_probe.py --files 500000
    python scripts/scale_probe.py --files 50000 --keep /tmp/probe   # keep the database

Every listing in Sift reads the stored verdict (`viewer_assets`) instead of resolving permission
per statement, and the point of that design is that a page, a count, a check behind a thumbnail
and an entity wall cost the page and not the library. A test suite proves the rules on a handful
of rows; only a library of the size somebody actually has can prove the cost. This builds the
synthetic one (`sift.testing.fixture_library`) and times each question against a budget in
milliseconds, exiting non-zero when one is over. The same questions are held in SQLite's steps at
two sizes by the statement ledger's gate; the milliseconds are for a big run on a real machine.

The budgets are per question, not per library: they are what the question costs when it costs the
page. A budget that scaled with the library would pass the thing this exists to catch.
"""

from __future__ import annotations

import argparse
import asyncio
import shutil
import sys
import tempfile
import time
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sift.kernel.access import Repository
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.testing.fixture_library import FixtureLibrary, files_under, fixture_library, questions

PER_MEMBER_MS = 0.012

PER_SHARED_FILE_MS = 0.06

BUDGETS = {
    "admin page, newest": 25.0,
    "admin page, by name": 25.0,
    "admin page continued (keyset)": 25.0,
    "admin count, un-narrowed": 5.0,
    "guest page": 25.0,
    "point check (thumbnail)": 2.0,
    "one person's files": 10.0,
    "people wall": 400.0,
    "tags wall": 400.0,
    "hide one file (trigger)": 20.0,
    "tag one file (trigger)": 20.0,
    "share a folder (trigger)": 200.0,
}

PER_MEMBER = {
    "one person's files": PER_MEMBER_MS,
    "share a folder (trigger)": PER_SHARED_FILE_MS,
}


async def timed_read(read: Callable[[], Awaitable[object]], *, runs: int = 5) -> float:
    best = float("inf")
    for _ in range(runs):
        started = time.perf_counter()
        await read()
        best = min(best, time.perf_counter() - started)
    return best * 1000


SETTLE_SECONDS = 120.0


async def settle(database: Database, path: Path) -> None:
    await database.fold_the_log_back()
    files = [path, path.with_name(path.name + "-wal")]
    sizes: list[int] = []
    deadline = time.monotonic() + SETTLE_SECONDS
    while time.monotonic() < deadline:
        now = sum(one.stat().st_size for one in files if one.exists())
        sizes.append(now)
        if sizes[-3:] == [now] * 3:
            return
        await asyncio.sleep(0.5)


@contextmanager
def rolled_back(database: Database) -> Iterator[None]:
    writer: Any = database._require_writer()
    writer.commit = writer.rollback
    try:
        yield
    finally:
        del writer.commit


async def measure(database: Database, access: Repository, lib: FixtureLibrary) -> dict[str, float]:
    await settle(database, lib.path)
    asked = await questions(database, access, lib)
    found: dict[str, float] = {}
    for name, question in asked.items():
        if "(trigger)" in name:
            with rolled_back(database):
                found[name] = await timed_read(question, runs=3)
        else:
            found[name] = await timed_read(question, runs=5)
    return found


async def run(files: int, keep: Path | None, seed: int) -> int:
    directory = keep if keep is not None else Path(tempfile.mkdtemp(prefix="sift-scale-"))
    directory.mkdir(parents=True, exist_ok=True)
    lib = await fixture_library(files, seed, directory / "probe.sqlite3")
    print(f"built {files:,} files in {lib.build_seconds:.1f}s")
    database = Database(lib.path, readers=2)
    await database.connect()
    try:
        settings = Settings(data_dir=directory / "data", cache_dir=directory / "cache")
        access = Repository(database, ContentStore(database, settings))
        members = await files_under(database, lib)
        found = await measure(database, access, lib)
    finally:
        await database.close()
        if keep is None:
            shutil.rmtree(directory, ignore_errors=True)
    over = 0
    for name, limit in BUDGETS.items():
        limit += PER_MEMBER.get(name, 0.0) * members.get(name, 0)
        cost = found[name]
        verdict = "ok" if cost <= limit else "OVER"
        if cost > limit:
            over += 1
        print(f"{name:34s} {cost:9.2f} ms  budget {limit:8.1f}  {verdict}")
    print(f"{over} over budget at {files:,} files")
    return 1 if over else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--files", type=int, default=500_000)
    parser.add_argument("--keep", type=Path, default=None)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    return asyncio.run(run(args.files, args.keep, args.seed))


if __name__ == "__main__":
    sys.exit(main())
