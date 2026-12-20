# SPDX-License-Identifier: AGPL-3.0-or-later
"""A walk keeps the bytes of the files it has still to read: whatever it writes, they are the sizes
of those files summed afresh, so a read from a share is priced by what is left of it."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import lanes
from sift.kernel.config import Settings
from sift.kernel.content import Root
from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue, SystemCapabilities, queue_plans, recover
from sift.kernel.jobs.queue_reads import TO_READ_BYTES
from sift.slices.library_roots import jobs, scan_pass
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.tests.conftest import RecordingReindexer
from sift.slices.library_roots.tests.test_scan_resume import (
    Context,
    Halt,
    claim_again,
    pictures,
    taking,
)

pytestmark = pytest.mark.usefixtures("handlers")


@pytest.fixture
def small_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    """A plan checkpointed every three files, read one at a time in the walk's order."""
    monkeypatch.setattr(scan_pass, "PLAN_FROM", 1)
    monkeypatch.setattr(scan_pass, "PLAN_WRITE_BATCH", 3)
    monkeypatch.setattr(queue_plans, "PLAN_WRITE_BATCH", 2)
    monkeypatch.setattr(lanes, "reads_at_once", lambda _root: 1)


async def test_the_bytes_left_are_summed_afresh_after_every_write(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    job_queue: JobQueue,
    capabilities: SystemCapabilities,
    temp_db: Database,
    reindexer: RecordingReindexer,
    small_plan: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Listed, read, a file removed and a folder removed under the walk, then a restart: at each
    write, the bytes kept against the sizes of the files decided for reading and not yet read."""
    written: list[tuple[int, int]] = []
    finished: set[str] = set()
    real_write = scan_pass._ScanPass.write_unread

    async def checked(walk: Any) -> None:
        await real_write(walk)
        (row,) = await temp_db.fetch_all(
            "SELECT to_read FROM jobs WHERE id = ?", (walk.context.job.id,)
        )
        fresh = sum(
            item.size
            for item, rel_path, verdict in walk.decided
            if verdict.reads and rel_path not in finished
        )
        written.append((json.loads(row["to_read"])[TO_READ_BYTES], fresh))

    monkeypatch.setattr(scan_pass._ScanPass, "write_unread", checked)
    monkeypatch.setattr(scan_pass, "PROBE_HANDOUT_BATCH", 1)
    names = pictures(root_path, 6)
    (root_path / "deep").mkdir()
    for name in names[:2]:
        shutil.copy(root_path / name, root_path / "deep" / f"copy-{name}")
    first = await context_for(jobs.SCAN, {"root_id": root.id})
    taking(monkeypatch, halt_at=4)
    inner = [vars(scan_pass)["_take_in"]]

    async def removing(context: Any, item: Any, **options: Any) -> set[str]:
        # The first file taken in: a later file and a folder go before the walk reaches them.
        if (root_path / "deep").exists():
            (root_path / names[-1]).unlink()
            shutil.rmtree(root_path / "deep")
        try:
            result: set[str] = await inner[0](context, item, **options)
        except Halt:
            raise
        except BaseException:
            finished.add(options["rel_path"])
            raise
        finished.add(options["rel_path"])
        return result

    monkeypatch.setattr(scan_pass, "_take_in", removing)
    with pytest.raises(Halt):
        await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)
    listed = written[0]
    assert listed[0] == listed[1] > 0, "the listing's sizes"
    assert len(written) >= 3 and all(kept == fresh for kept, fresh in written)

    await recover(job_queue)
    again = await claim_again(job_queue, capabilities, first.job.id)
    restart = len(written)
    finished.clear()
    taking(monkeypatch)
    inner[0] = vars(scan_pass)["_take_in"]
    monkeypatch.setattr(scan_pass, "_take_in", removing)
    await jobs.scan(again, settings=settings, service=service, reindexer=reindexer)

    assert len(written) > restart + 1
    assert all(kept == fresh for kept, fresh in written)
    assert written[-1] == (0, 0), "a finished read leaves nothing"
