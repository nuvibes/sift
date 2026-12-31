# SPDX-License-Identifier: AGPL-3.0-or-later
"""A storage that stops answering under a scan marks nothing: a walk given up at the folder that
did not answer sweeps nothing missing, and a file whose bytes were being read when it stopped is
neither refused nor remembered as unreadable."""

from __future__ import annotations

import asyncio
import time
import zipfile
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path

import pytest

from sift.kernel import lanes
from sift.kernel.config import Settings
from sift.kernel.content import LibraryStore, Root, hashing
from sift.kernel.content.mounts import Storage
from sift.kernel.db import Database
from sift.kernel.jobs import JobContext, JobQueue, SystemCapabilities
from sift.kernel.tests.silent_disk import Patience, Released
from sift.slices.library_roots import jobs, scan_plan, taking_in, walking
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.tests.conftest import RecordingReindexer
from sift.testing.eventually import EVENTUALLY_SECONDS
from sift.testing.library import a_png

pytestmark = pytest.mark.usefixtures("handlers")

Context = Callable[[str, dict[str, object]], Awaitable[JobContext]]


def _pictures(directory: Path, count: int) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for index in range(count):
        (directory / f"p{index:03}.png").write_bytes(a_png(index + 1, 8))


@pytest.fixture
def released(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Released]:
    """The share is its own storage; whatever a test makes block, blocks until this is set. A test
    shortens the waits as it plants its hang."""
    share = tmp_path / "share"

    def storage(path: Path) -> Storage:
        return Storage(key="share" if share in path.parents else "local", remote=False)

    monkeypatch.setattr(lanes, "storage_for", storage)
    event = Released(Patience(monkeypatch))
    yield event
    event.set()


async def _answers_again() -> None:
    give_up = time.monotonic() + EVENTUALLY_SECONDS
    while lanes.stuck():
        assert time.monotonic() < give_up
        await asyncio.sleep(0.01)


async def test_a_walk_given_up_names_its_folder_and_sweeps_nothing_missing(
    released: Released,
    tmp_path: Path,
    context_for: Context,
    library_store: LibraryStore,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    share = tmp_path / "share"
    _pictures(share / "day", 3)
    on_share = await library_store.create_root(name="Share", abs_path=share)
    first = await context_for(jobs.SCAN, {"root_id": on_share.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)

    real = walking._list

    def hangs(directory: Path) -> object:
        if directory.name == "day":
            released.wait(EVENTUALLY_SECONDS)
        return real(directory)

    monkeypatch.setattr(walking, "_list", hangs)
    released.patience.short()
    second = await context_for(jobs.SCAN, {"root_id": on_share.id})
    with pytest.raises(lanes.StoppedAnswering) as stopped:
        await jobs.scan(second, settings=settings, service=service, reindexer=reindexer)
    assert stopped.value.path == share / "day", "the folder that did not answer is named"

    rows = await temp_db.fetch_all(
        "SELECT status FROM asset_locations WHERE root_id = ?", (on_share.id,)
    )
    assert [row["status"] for row in rows] == ["present"] * 3
    released.set()
    await _answers_again()


async def test_a_file_whose_read_stopped_answering_is_not_remembered_as_refused(
    released: Released,
    tmp_path: Path,
    context_for: Context,
    library_store: LibraryStore,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    job_queue: JobQueue,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    share = tmp_path / "share"
    _pictures(share / "day", 2)
    on_share = await library_store.create_root(name="Share", abs_path=share)
    real = hashing._identity_settled

    def hangs(path: Path, expected_size: int, moved: object = None) -> str:
        released.wait(EVENTUALLY_SECONDS)
        return real(path, expected_size)

    monkeypatch.setattr(hashing, "_identity_settled", hangs)
    released.patience.short()
    context = await context_for(jobs.SCAN, {"root_id": on_share.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    row = await job_queue.get(context.job.id)
    assert row is not None and row.note is not None and "lost its connection to" in row.note
    refused = await temp_db.fetch_all(
        "SELECT rel_path FROM scan_rejections WHERE root_id = ?", (on_share.id,)
    )
    assert refused == []
    released.set()
    await _answers_again()


async def test_a_plan_of_a_library_that_stops_answering_says_it_did_not_answer(
    released: Released,
    tmp_path: Path,
    library_store: LibraryStore,
    capabilities: SystemCapabilities,
    service: LibraryService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    share = tmp_path / "share"
    _pictures(share / "day", 2)
    on_share: Root = await library_store.create_root(name="Share", abs_path=share)
    real = walking._list

    def hangs(directory: Path) -> object:
        if directory.name == "day":
            released.wait(EVENTUALLY_SECONDS)
        return real(directory)

    monkeypatch.setattr(walking, "_list", hangs)
    released.patience.short()
    planned = await scan_plan.plan_scan(capabilities, service, on_share)
    assert not planned.answered
    released.set()
    await _answers_again()


@pytest.mark.parametrize("width", [1, 3])
def test_a_walk_given_up_lists_nothing_more(tmp_path: Path, width: int) -> None:
    for name in ("a", "b", "c"):
        _pictures(tmp_path / name, 1)
    moved = lanes.Moved(1.0)
    moved.abandoned = True
    listed = list(walking._listings(tmp_path, width, moved=moved))
    assert listed == []
    assert walking.look_at(tmp_path, ["a/p000.png"], moved).files == ()


async def test_an_archive_whose_read_stopped_answering_is_not_remembered_as_refused(
    released: Released,
    tmp_path: Path,
    context_for: Context,
    library_store: LibraryStore,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    job_queue: JobQueue,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    share = tmp_path / "share"
    (share / "day").mkdir(parents=True)
    with zipfile.ZipFile(share / "day" / "set.zip", "w") as archive:
        archive.writestr("one.png", a_png(1, 8))

    def hangs(*_args: object, **_kwargs: object) -> object:
        released.wait(EVENTUALLY_SECONDS)
        raise AssertionError("read after its storage was given up on")

    monkeypatch.setattr(taking_in, "inspect_archive", hangs)
    released.patience.short()
    on_share = await library_store.create_root(name="Share", abs_path=share)
    context = await context_for(jobs.SCAN, {"root_id": on_share.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    row = await job_queue.get(context.job.id)
    assert row is not None and row.note is not None and "lost its connection to" in row.note
    refused = await temp_db.fetch_all(
        "SELECT rel_path FROM scan_rejections WHERE root_id = ?", (on_share.id,)
    )
    assert refused == []
    released.set()
    await _answers_again()
