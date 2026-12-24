# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file moved to another folder is known by its name, size and age, and is not read again."""

from __future__ import annotations

import os
import shutil
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import lanes
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, LibraryStore, LocationStatus, Root
from sift.kernel.db import Database
from sift.kernel.forgetting import RemovedFile
from sift.kernel.jobs import JobContext, JobQueue
from sift.kernel.tests.content_helpers import FIXTURES
from sift.slices.library_roots import jobs
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.tests import test_read_once
from sift.slices.library_roots.tests.conftest import RecordingReindexer
from sift.slices.library_roots.tests.test_read_once import _OPENED
from sift.slices.organize import moved_outside
from sift.testing.steps import Counted

pytestmark = pytest.mark.integration

Scan = Callable[..., Awaitable[JobContext]]

share = test_read_once.share

NAMES = ("beach.jpg", "harbor.jpg", "clip.mp4")
#: A whole second, so a rename and a copy keep it exactly.
TAKEN = 1_700_000_000


def put(path: Path, *, more: bytes = b"") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(FIXTURES / f"accepted{path.suffix}", path)
    with path.open("ab") as end:
        end.write(more)
    os.utime(path, (TAKEN, TAKEN))
    return path


@pytest.fixture
def scan(
    context_for: Callable[..., Awaitable[JobContext]],
    root: Root,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    library_store: LibraryStore,
    temp_db: Database,
) -> Scan:
    async def run(folder: str = "", *, probed: bool = True) -> JobContext:
        payload = {"root_id": root.id}
        if folder:
            payload["folder_id"] = (await library_store.upsert_folder(root.id, folder)).id
        context = await context_for(jobs.SCAN, payload)
        await jobs.scan(
            context,
            settings=settings,
            service=service,
            reindexer=reindexer,
            record_move=moved_outside,
        )
        await context.queue.complete(context.job.id, context.worker_id)
        if probed:
            await temp_db.execute("UPDATE assets SET probed_at = 1 WHERE probed_at IS NULL")
        return context

    return run


async def everywhere(temp_db: Database) -> dict[str, tuple[str, str]]:
    rows = await temp_db.fetch_all("SELECT rel_path, asset_id, status FROM asset_locations")
    return {str(row["rel_path"]): (str(row["asset_id"]), str(row["status"])) for row in rows}


@pytest.fixture
async def moved(share: lanes.StorageLanes, scan: Scan, root_path: Path) -> Path:
    """Files taken in at `old`, now in `new`: what a rename across folders leaves."""
    for n, name in enumerate(NAMES):
        put(root_path / "old" / name, more=bytes([n]) * (n + 1))
    # Left behind, so the folder is still there and is not the one that moved.
    for n in range(4):
        put(root_path / "old" / f"{n}.jpg", more=b"stays" * (n + 1))
    await scan()
    (root_path / "new").mkdir()
    for name in NAMES:
        (root_path / "old" / name).rename(root_path / "new" / name)
    _OPENED.clear()
    return root_path


async def test_a_moved_file_is_placed_from_the_rows_and_never_opened(
    moved: Path, scan: Scan, temp_db: Database, job_queue: JobQueue, reindexer: RecordingReindexer
) -> None:
    before = await everywhere(temp_db)
    reindexer.told.clear()

    await scan("new")

    assert _OPENED == [], "a known file was read again"
    after = await everywhere(temp_db)
    for name in NAMES:
        assert after[f"new/{name}"] == (before[f"old/{name}"][0], LocationStatus.PRESENT.value)
        assert f"old/{name}" not in after, "a file that moved is recorded where it was"
    assert reindexer.told == []
    await scan("old")
    assert await everywhere(temp_db) == after
    assert _OPENED == []


async def test_a_file_whose_old_place_was_marked_missing_first_is_known_too(
    moved: Path, scan: Scan, temp_db: Database
) -> None:
    await scan("old")
    await scan("new")
    assert _OPENED == []
    after = await everywhere(temp_db)
    assert after[f"new/{NAMES[0]}"][1] == LocationStatus.PRESENT.value
    assert f"old/{NAMES[0]}" not in after


async def test_the_next_scan_of_a_moved_file_finds_it_unchanged(moved: Path, scan: Scan) -> None:
    await scan("new")
    again = await scan("new")
    assert again.units == 0


def _stays(root_path: Path) -> None:
    put(root_path / "old" / NAMES[0], more=bytes([0]))


def _renamed(root_path: Path) -> None:
    (root_path / "new" / NAMES[0]).rename(root_path / "new" / "other.jpg")


def _older(root_path: Path) -> None:
    os.utime(root_path / "new" / NAMES[0], (TAKEN - 1, TAKEN - 1))


def _longer(root_path: Path) -> None:
    put(root_path / "new" / NAMES[0], more=b"one more")


@pytest.mark.parametrize("differs", [_stays, _renamed, _older, _longer])
async def test_a_file_not_surely_the_moved_one_is_read(
    differs: Callable[[Path], None], moved: Path, scan: Scan
) -> None:
    """A copy whose original is still there, another name, another age, another size."""
    differs(moved)
    await scan("new")
    assert len({path for path, _ in _OPENED}) == 1


@pytest.mark.parametrize("went", ["one", "two"])
async def test_two_files_of_one_name_size_and_age_are_told_apart_by_their_bytes(
    went: str, share: lanes.StorageLanes, scan: Scan, root_path: Path, temp_db: Database
) -> None:
    put(root_path / "one" / "page.jpg", more=b"a")
    put(root_path / "two" / "page.jpg", more=b"b")
    for n in range(2):
        put(root_path / "one" / f"{n}.jpg", more=b"stays" * (n + 1))
        put(root_path / "two" / f"{n}.jpg", more=b"other" * (n + 1))
    await scan()
    before = await everywhere(temp_db)
    assert before["one/page.jpg"][0] != before["two/page.jpg"][0]
    (root_path / "new").mkdir()
    (root_path / went / "page.jpg").rename(root_path / "new" / "page.jpg")

    await scan("new")

    assert (await everywhere(temp_db))["new/page.jpg"][0] == before[f"{went}/page.jpg"][0]


async def test_a_moved_file_never_probed_is_read_for_the_passes_it_is_owed(
    share: lanes.StorageLanes, scan: Scan, root_path: Path
) -> None:
    put(root_path / "old" / "beach.jpg")
    put(root_path / "old" / "stays.jpg", more=b"stays")
    await scan(probed=False)
    (root_path / "new").mkdir()
    (root_path / "old" / "beach.jpg").rename(root_path / "new" / "beach.jpg")
    _OPENED.clear()
    await scan("new", probed=False)
    assert [path.name for path, _ in _OPENED] == ["beach.jpg"]


async def test_an_old_place_that_does_not_answer_is_not_a_file_that_went(
    moved: Path, scan: Scan, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def silent(*_args: Any, **_kwargs: Any) -> bool:
        raise lanes.StoppedAnswering(moved, "nas")

    monkeypatch.setattr("sift.kernel.content.identity_places.still_there", silent)
    await scan("new")
    assert {path.name for path, _ in _OPENED} == set(NAMES)
    assert {f"old/{name}" for name in NAMES} <= set(await everywhere(temp_db))


async def test_a_file_that_ended_before_it_was_placed_is_read_as_a_new_one(
    moved: Path, scan: Scan, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = LibraryService.still_removed

    async def ends(self: LibraryService, **asked: Any) -> bool:
        await temp_db.execute("DELETE FROM assets WHERE original_filename = ?", (NAMES[0],))
        return await real(self, **asked)

    monkeypatch.setattr(LibraryService, "still_removed", ends)
    await scan("new")
    assert {path.name for path, _ in _OPENED} == {NAMES[0]}


async def test_a_file_removed_from_sift_at_this_path_stays_out(
    moved: Path,
    scan: Scan,
    root: Root,
    service: LibraryService,
    content_store: ContentStore,
    temp_db: Database,
) -> None:
    asset = await content_store.get((await everywhere(temp_db))[f"old/{NAMES[0]}"][0])
    assert asset is not None
    # Removed here a moment later in the same second, so the refusal does not match by age.
    gone = RemovedFile(
        root.id,
        f"new/{NAMES[0]}",
        (moved / "new" / NAMES[0]).stat().st_size,
        TAKEN * 10**9 + 5,
        asset.identity,
    )
    await service.remember_removed([gone])

    await scan("new")

    assert f"new/{NAMES[0]}" not in await everywhere(temp_db)


async def test_a_name_is_sought_on_its_index(temp_db: Database, root: Root) -> None:
    from sift.kernel.content.identity_places import _SAME_NAME_SIZE_AND_AGE

    count = Counted(temp_db.path)
    asked = ('[["beach.jpg", 1, 1]]',)
    # nosemgrep: sift-no-string-built-sql (a module constant)
    plan = await count.fetch_all("EXPLAIN QUERY PLAN " + _SAME_NAME_SIZE_AND_AGE, asked)
    assert [row["detail"] for row in plan] == [
        "SCAN w VIRTUAL TABLE INDEX 1:",
        "SEARCH l USING INDEX ix_loc_filename_folded (<expr>=?)",
    ]
