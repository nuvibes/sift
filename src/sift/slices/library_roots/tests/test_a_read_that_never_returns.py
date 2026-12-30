# SPDX-License-Identifier: AGPL-3.0-or-later
"""A read that never returns: the scan gives it up, says so in its row, ends, and another storage's
scan reads on while the blocked read is still out."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path

import pytest

from sift.kernel import lanes
from sift.kernel.config import Settings
from sift.kernel.content import LibraryStore, Root
from sift.kernel.content.mounts import Storage
from sift.kernel.db import Database
from sift.kernel.ingress import IngressResult, verify_ingress
from sift.kernel.jobs import JobContext, JobQueue
from sift.kernel.tests.silent_disk import Patience, Released
from sift.slices.library_roots import jobs, taking_in
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.tests.conftest import RecordingReindexer
from sift.testing.eventually import HELD_SECONDS
from sift.testing.library import a_png

pytestmark = pytest.mark.usefixtures("handlers")

Context = Callable[[str, dict[str, object]], Awaitable[JobContext]]


def _pictures(directory: Path, count: int) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for index in range(count):
        (directory / f"p{index:03}.png").write_bytes(a_png(index + 1, 8))


@pytest.fixture
def hung(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Released]:
    """Every read under the hung share blocks until released; each library is its own storage."""
    share = tmp_path / "share"
    released = Released(Patience(monkeypatch))
    real = verify_ingress

    def gate(path: Path, **options: object) -> IngressResult:
        if share in path.parents:
            released.wait(HELD_SECONDS)
        return real(path, **options)  # type: ignore[arg-type]

    def storage(path: Path) -> Storage:
        return Storage(key="share" if share in path.parents else "local", remote=False)

    monkeypatch.setattr(taking_in, "verify_ingress", gate)
    monkeypatch.setattr(lanes, "storage_for", storage)
    yield released
    released.set()


async def test_a_read_that_never_returns_is_given_up_and_another_storage_reads_on(
    hung: Released,
    tmp_path: Path,
    context_for: Context,
    library_store: LibraryStore,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    temp_db: Database,
    job_queue: JobQueue,
) -> None:
    share = tmp_path / "share"
    _pictures(share / "day", 3)
    on_share = await library_store.create_root(name="Share", abs_path=share)
    _pictures(root_path, 4)

    hung.patience.short()
    first = await context_for(jobs.SCAN, {"root_id": on_share.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)

    row = await job_queue.get(first.job.id)
    assert row is not None and row.note == (
        "1 folder stopped answering partway through, so nothing in it was marked missing or"
        " unreadable."
    )
    assert not hung.is_set(), "the read given up on is still blocked"

    # The other storage answers, so it is given the product's own waits.
    hung.patience.own()
    second = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(second, settings=settings, service=service, reindexer=reindexer)

    rows = await temp_db.fetch_all(
        "SELECT root_id, COUNT(*) AS c FROM asset_locations GROUP BY root_id"
    )
    assert {str(one["root_id"]): int(one["c"]) for one in rows} == {root.id: 4}
