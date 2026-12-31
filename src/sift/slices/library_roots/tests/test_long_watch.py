# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file past Windows' limit that is added, grows or comes back is noticed with no press."""

from __future__ import annotations

import os
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest

from sift.kernel.config import Settings
from sift.kernel.content import LibraryStore, Root
from sift.kernel.db import Database
from sift.kernel.jobs import JobContext, JobQueue
from sift.kernel.long_paths import read_bytes, system_path, system_tree, write_bytes
from sift.slices.library_roots import jobs
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.tests.conftest import RecordingReindexer
from sift.slices.library_roots.watcher import LibraryWatcher
from sift.testing.eventually import until
from sift.testing.library import a_png
from sift.testing.short_paths import long_paths_really_off

DEEP = f"harbor/{'d' * 110}/{'d' * 110}"
FILE = f"{DEEP}/a.png"
SMALL, LARGE = a_png(1, 8), a_png(2, 64)

Scan = Callable[[dict[str, object]], Awaitable[None]]
Rows = Callable[[], Awaitable[list[tuple[str, str, int]]]]

pytestmark = [
    pytest.mark.skipif(sys.platform != "win32", reason="the limit is Windows' own"),
    pytest.mark.usefixtures("handlers"),
]


@pytest.fixture
def scan(
    context_for: Callable[[str, dict[str, object]], Awaitable[JobContext]],
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> Scan:
    async def scanned(payload: dict[str, object]) -> None:
        context = await context_for(jobs.SCAN, payload)
        await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    return scanned


@pytest.fixture
def rows(temp_db: Database) -> Rows:
    """Each file Sift holds: where, whether it is there, and its size."""

    async def held() -> list[tuple[str, str, int]]:
        found = await temp_db.fetch_all(
            "SELECT l.rel_path, l.status, a.size_bytes FROM asset_locations l"
            " JOIN assets a ON a.id = l.asset_id"
        )
        return [(row["rel_path"], row["status"], row["size_bytes"]) for row in found]

    return held


@pytest.fixture
def deep(root_path: Path) -> Path:
    os.makedirs(system_tree(root_path / DEEP))
    assert len(str(root_path / FILE)) > 260
    return root_path / FILE


async def _scan_what_is_noticed(
    change: Callable[[], None], library: LibraryStore, queue: JobQueue, scan: Scan
) -> None:
    """The real watch over a real change, and the scan it asks for."""
    watching = LibraryWatcher(
        library, queue, quiet_seconds=0.3, tick_seconds=0.05, cooldown_seconds=0.0
    )

    async def asked() -> dict[str, object] | None:
        found = [job.payload for job in (await queue.list(job_type=jobs.SCAN)).jobs]
        return next((one for one in found if one.get("paths") == [FILE]), None)

    with long_paths_really_off():
        await watching.start()
        await watching.watching()
        try:
            change()
            payload = await until(asked, "a scan of the file")
        finally:
            await watching.stop()
        await scan(payload)


async def test_a_file_added_is_taken_in(
    library_store: LibraryStore, job_queue: JobQueue, scan: Scan, rows: Rows, deep: Path
) -> None:
    await _scan_what_is_noticed(lambda: write_bytes(deep, SMALL), library_store, job_queue, scan)
    assert await rows() == [(FILE, "present", len(SMALL))]


async def test_a_file_that_grew_has_its_new_size(
    library_store: LibraryStore,
    job_queue: JobQueue,
    scan: Scan,
    rows: Rows,
    root: Root,
    deep: Path,
) -> None:
    write_bytes(deep, SMALL)
    await scan({"root_id": root.id})
    assert await rows() == [(FILE, "present", len(SMALL))]
    await _scan_what_is_noticed(lambda: write_bytes(deep, LARGE), library_store, job_queue, scan)
    assert (FILE, "present", len(LARGE)) in await rows()


async def test_a_file_that_is_back_is_no_longer_gone(
    library_store: LibraryStore,
    job_queue: JobQueue,
    scan: Scan,
    rows: Rows,
    root: Root,
    deep: Path,
) -> None:
    write_bytes(deep, SMALL)
    await scan({"root_id": root.id})
    os.unlink(system_path(deep))
    await scan({"root_id": root.id})
    assert await rows() == [(FILE, "missing", len(SMALL))]
    await _scan_what_is_noticed(lambda: write_bytes(deep, SMALL), library_store, job_queue, scan)
    assert read_bytes(deep) == SMALL
    assert await rows() == [(FILE, "present", len(SMALL))]
