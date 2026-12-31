# SPDX-License-Identifier: AGPL-3.0-or-later
"""A download that fills its disk waits while finished files move off it, keeping what arrived,
and carries on after; where they move only when asked it ends saying so."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
from pathlib import Path

import pytest

from sift.kernel.content import ContentStore, LibraryStore
from sift.kernel.db import Database
from sift.kernel.jobs import JobFailedPermanently, JobHeld
from sift.kernel.library_write import Room
from sift.slices.download import attempt
from sift.slices.download.job_seams import _MIN_FREE_DISK_BYTES
from sift.slices.download.jobs import download
from sift.slices.download.service import DownloadService
from sift.slices.download.sources.progress import Report, nowhere
from sift.slices.download.sources.resolved import Fetched
from sift.slices.download.tests.conftest import MakeContext, RealImport
from sift.slices.download.tests.jobs_support import (
    _caps,
    _no_real_guard,  # noqa: F401 (autouse)
    _seed_download,
    _view,
)

pytestmark = pytest.mark.anyio

MOVING = "Moving finished files off it."
ASK = "They move only when you click Move now."


class _Halfway:
    """Writes half a file, then waits for the rest; a second run finds the half it left."""

    def __init__(self) -> None:
        self.found: list[list[str]] = []

    def handles(self, _url: str) -> bool:
        return True

    async def fetch(
        self,
        _url: str,
        *,
        into: Path,
        cookies_file: Path | None = None,
        proxy: str | None = None,
        already_have: Callable[[str], Awaitable[bool]] | None = None,
        report: Report = nowhere,
    ) -> Fetched:
        self.found.append(sorted(one.name for one in into.iterdir()))
        (into / "part").write_bytes(b"half")
        await asyncio.sleep(30)
        return Fetched(files=[])  # pragma: no cover (the full disk stops it first)


async def _full_disk_run(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
    monkeypatch: pytest.MonkeyPatch,
    answers: list[Room | None],
) -> tuple[list[BaseException], list[tuple[Path, int]], _Halfway]:
    await _seed_download(temp_db, "d1")
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )
    monkeypatch.setattr(attempt, "_DISK_CHECK_INTERVAL_SECONDS", 0.01)
    monkeypatch.setattr(attempt, "_free_bytes", lambda _path: 0)
    asked: list[tuple[Path, int]] = []
    fetcher = _Halfway()

    async def make_room(path: Path, wanted: int) -> Room | None:
        asked.append((path, wanted))
        return answers.pop(0)

    ended: list[BaseException] = []
    while True:
        try:
            await download(
                context,
                service=download_service,
                downloader=fetcher,
                import_file=real_import,
                make_room=make_room,
            )
        except (JobHeld, JobFailedPermanently) as exc:
            ended.append(exc)
            if not isinstance(exc, JobHeld) or not answers:
                return ended, asked, fetcher


async def test_a_download_waits_for_room_keeping_what_arrived_and_carries_on(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ended, asked, fetcher = await _full_disk_run(
        download_service,
        temp_db,
        content_store,
        library_store,
        real_import,
        make_context,
        monkeypatch,
        [Room(MOVING, coming=True), None],
    )

    held, failed = ended
    assert isinstance(held, JobHeld) and str(held) == MOVING
    assert held.retry_in == attempt.ROOM_WAIT_SECONDS
    # The second run starts from the half the first one left.
    assert fetcher.found == [[], ["part"]]
    assert asked[0][1] == _MIN_FREE_DISK_BYTES and asked[0][0].name == asked[1][0].name
    # With nothing left to move, a full disk ends the download as it always did.
    assert isinstance(failed, JobFailedPermanently)
    assert "disk" in ((await _view(download_service, "d1")).error or "").lower()


async def test_a_held_download_says_why_on_its_row_until_it_runs_again(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sift.slices.download.router import _item

    ended, _asked, _fetcher = await _full_disk_run(
        download_service,
        temp_db,
        content_store,
        library_store,
        real_import,
        make_context,
        monkeypatch,
        [Room(MOVING, coming=True)],
    )

    assert len(ended) == 1 and isinstance(ended[0], JobHeld)
    view = await _view(download_service, "d1")
    assert view.waiting == MOVING
    page = await download_service.list_downloads(limit=10)
    assert [row.waiting for row in page.downloads] == [MOVING]
    # The row the screen reads says it while it waits its turn, and not once it has ended.
    assert _item(replace(view, status="queued")).waiting == MOVING
    assert _item(replace(view, status="failed")).waiting is None
    await download_service.mark_running("d1")
    assert (await _view(download_service, "d1")).waiting is None


async def test_a_download_on_a_disk_whose_files_move_only_when_asked_ends_saying_so(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ended, asked, _fetcher = await _full_disk_run(
        download_service,
        temp_db,
        content_store,
        library_store,
        real_import,
        make_context,
        monkeypatch,
        [Room(ASK, coming=False)],
    )

    assert len(ended) == 1 and isinstance(ended[0], JobFailedPermanently)
    assert len(asked) == 1
    view = await _view(download_service, "d1")
    assert view.status == "failed" and view.error == ASK
