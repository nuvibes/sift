# SPDX-License-Identifier: AGPL-3.0-or-later
"""Files another program moved are placed a paced page per write, each still judged by itself."""

from __future__ import annotations

import os
import shutil
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import lanes
from sift.kernel.access import Role
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, LibraryStore, Root
from sift.kernel.content.identity_places import MovedFile
from sift.kernel.db import Connection, Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.jobs import JobCanceled, JobContext
from sift.kernel.jobs.queue_plans import PLAN_WRITE_BATCH
from sift.slices.library_roots import jobs, moved_files, scan_pass
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.tests import test_moved_files
from sift.slices.library_roots.tests.conftest import RecordingReindexer
from sift.slices.library_roots.tests.test_moved_files import TAKEN, Scan, everywhere, put
from sift.slices.library_roots.tests.test_read_once import _OPENED
from sift.slices.library_roots.walking import Walked
from sift.slices.organize import moved_outside
from sift.testing.fixtures import create_user, hide

pytestmark = pytest.mark.integration

share = test_moved_files.share
scan = test_moved_files.scan


def names(count: int) -> list[str]:
    return [f"p{n:03}.jpg" for n in range(count)]


async def files_in(root_path: Path, scan: Scan, folder: str, count: int) -> None:
    """Pictures recorded in `folder`, enough others left there that the folder has not moved."""
    for n, name in enumerate(names(count)):
        path = put(root_path / folder / name, more=folder.encode() * (n + 1))
        os.utime(path, (TAKEN + n, TAKEN + n))
    for n in range(count + 1):
        put(root_path / folder / f"p{n:03d}.jpg", more=folder.encode() + b"stays" * (n + 1))
    await scan()


def move(root_path: Path, was: str, now: str, count: int) -> None:
    (root_path / now).mkdir(exist_ok=True)
    for name in names(count):
        (root_path / was / name).rename(root_path / now / name)
    _OPENED.clear()


@pytest.fixture
def moved_per_write(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """How many files' moves each write recorded, of the writes that recorded any."""
    real = Database.write
    counts: list[int] = []

    async def recorded(connection: Connection) -> int:
        rows = await connection.execute_fetchall("SELECT COUNT(*) FROM file_moves")
        return int(next(iter(rows))[0])

    @asynccontextmanager
    async def counted(self: Database) -> AsyncIterator[Connection]:
        async with real(self) as connection:
            before = await recorded(connection)
            yield connection
            more = await recorded(connection) - before
        if more:
            counts.append(more)

    monkeypatch.setattr(Database, "write", counted)
    return counts


def pages_of(monkeypatch: pytest.MonkeyPatch, size: int) -> None:
    """Every page this many files, so no count depends on the machine's speed."""
    monkeypatch.setattr(
        moved_files,
        "PagePacer",
        lambda _first, **_kept: PagePacer(size, most=size, least=size),
        raising=False,
    )


async def test_moved_files_are_placed_a_page_to_a_write(
    share: lanes.StorageLanes,
    scan: Scan,
    root_path: Path,
    temp_db: Database,
    moved_per_write: list[int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await files_in(root_path, scan, "old", 300)
    before = await everywhere(temp_db)
    move(root_path, "old", "new", 300)
    pages_of(monkeypatch, 50)

    await scan("new")

    assert moved_per_write == [50] * 6
    assert _OPENED == []
    after = await everywhere(temp_db)
    for name in names(300):
        assert after[f"new/{name}"] == before[f"old/{name}"]
        assert f"old/{name}" not in after


async def test_a_page_that_held_the_writer_long_is_followed_by_smaller_ones(
    share: lanes.StorageLanes,
    root: Root,
    root_path: Path,
    scan: Scan,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    context_for: Callable[..., Awaitable[JobContext]],
    moved_per_write: list[int],
) -> None:
    """At 10 ms a file, two files hold the writer for as long as a page aims to."""
    await files_in(root_path, scan, "old", 16)
    move(root_path, "old", "new", 16)

    def slowly(*moved: Any) -> Any:
        time.sleep(0.01)
        return moved_outside(*moved)

    await jobs.scan(
        await context_for(jobs.SCAN, {"root_id": root.id}),
        settings=settings,
        service=service,
        reindexer=reindexer,
        record_move=slowly,
    )

    assert moved_per_write[0] == moved_files.FIRST_PAGE
    assert sum(moved_per_write) == 16
    assert max(moved_per_write[1:]) <= 2


async def test_a_scan_that_dies_inside_a_page_keeps_whole_pages_and_the_next_one_finishes(
    share: lanes.StorageLanes,
    root: Root,
    root_path: Path,
    scan: Scan,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    context_for: Callable[..., Awaitable[JobContext]],
    temp_db: Database,
    moved_per_write: list[int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await files_in(root_path, scan, "old", 7)
    before = await everywhere(temp_db)
    move(root_path, "old", "new", 7)
    pages_of(monkeypatch, 3)
    recorded = 0

    def dies_at_the_fifth(*moved: Any) -> Any:
        nonlocal recorded
        recorded += 1
        if recorded == 5:
            raise RuntimeError("died")
        return moved_outside(*moved)

    context = await context_for(jobs.SCAN, {"root_id": root.id})
    with pytest.raises(RuntimeError, match="died"):
        await jobs.scan(
            context,
            settings=settings,
            service=service,
            reindexer=reindexer,
            record_move=dies_at_the_fifth,
        )

    found = await everywhere(temp_db)
    assert [f"new/{name}" in found for name in names(7)] == [True] * 3 + [False] * 4
    assert [f"old/{name}" in found for name in names(7)] == [False] * 3 + [True] * 4
    assert moved_per_write == [3]

    await scan()

    assert moved_per_write == [3, 3, 1]
    assert _OPENED == []
    after = await everywhere(temp_db)
    for name in names(7):
        assert after[f"new/{name}"] == before[f"old/{name}"]
    rows = await temp_db.fetch_all("SELECT asset_id FROM file_moves")
    assert len({row["asset_id"] for row in rows}) == len(rows) == 7


async def test_two_new_copies_of_one_moved_file_are_one_move_and_one_read(
    share: lanes.StorageLanes,
    scan: Scan,
    root_path: Path,
    temp_db: Database,
    moved_per_write: list[int],
) -> None:
    """Both look moved when a page is judged; the second no longer is once the first is placed."""
    await files_in(root_path, scan, "old", 3)
    asset_id = (await everywhere(temp_db))[f"old/{names(1)[0]}"][0]
    move(root_path, "old", "new", 3)
    (root_path / "too").mkdir()
    shutil.copy2(root_path / "new" / names(1)[0], root_path / "too" / names(1)[0])

    await scan()

    assert moved_per_write == [3]
    assert len({path for path, _ in _OPENED}) == 1
    after = await everywhere(temp_db)
    assert sorted(path for path, (held, _) in after.items() if held == asset_id) == [
        f"new/{names(1)[0]}",
        f"too/{names(1)[0]}",
    ]


@pytest.mark.parametrize(("went", "stays"), [("one", "two"), ("two", "one")])
async def test_a_copy_of_one_file_is_not_a_twin_in_name_that_went(
    went: str, stays: str, share: lanes.StorageLanes, scan: Scan, root_path: Path, temp_db: Database
) -> None:
    """Two files of one name, size and age: one deleted, the other copied."""
    put(root_path / "one" / "page.jpg", more=b"a")
    put(root_path / "two" / "page.jpg", more=b"b")
    for folder in ("one", "two"):
        put(root_path / folder / "stays.jpg", more=folder.encode())
    await scan()
    copied = (await everywhere(temp_db))[f"{stays}/page.jpg"][0]
    (root_path / went / "page.jpg").unlink()
    (root_path / "new").mkdir()
    shutil.copy2(root_path / stays / "page.jpg", root_path / "new" / "page.jpg")

    await scan("new")

    assert (await everywhere(temp_db))["new/page.jpg"][0] == copied


async def test_a_file_that_ends_before_its_page_is_written_falls_out_alone(
    share: lanes.StorageLanes,
    scan: Scan,
    root_path: Path,
    temp_db: Database,
    moved_per_write: list[int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await files_in(root_path, scan, "old", 4)
    move(root_path, "old", "new", 4)
    real = LibraryService.still_removed

    async def ends(self: LibraryService, **asked: Any) -> bool:
        await temp_db.execute("DELETE FROM assets WHERE original_filename = ?", (names(4)[1],))
        return await real(self, **asked)

    monkeypatch.setattr(LibraryService, "still_removed", ends)
    await scan("new")

    assert moved_per_write == [3]
    assert {path.name for path, _ in _OPENED} == {names(4)[1]}
    assert {f"new/{name}" for name in names(4)} <= set(await everywhere(temp_db))


async def test_each_file_of_a_page_is_kept_from_people_by_its_own_folders(
    share: lanes.StorageLanes,
    scan: Scan,
    root: Root,
    root_path: Path,
    temp_db: Database,
    library_store: LibraryStore,
    moved_per_write: list[int],
) -> None:
    """Two files leave a hidden folder in one page: the one that stays in Hidden keeps no old
    location, the one that would be seen keeps its."""
    first, second = names(2)
    for folder in ("kept", "open"):
        put(root_path / folder / "stays.jpg", more=folder.encode())
    await files_in(root_path, scan, "old", 2)
    admin = await create_user(temp_db, role=Role.ADMIN)
    for folder in ("old", "kept"):
        row = await library_store.upsert_folder(root.id, folder)
        await hide(temp_db, "folder", row.id, admin.id)
    (root_path / "old" / first).rename(root_path / "kept" / first)
    (root_path / "old" / second).rename(root_path / "open" / second)

    await scan()

    assert moved_per_write == [2]
    after = {path: state for path, (_, state) in (await everywhere(temp_db)).items()}
    assert f"old/{first}" not in after
    assert after[f"old/{second}"] == "missing"
    assert after[f"kept/{first}"] == after[f"open/{second}"] == "present"


def walked(root_path: Path, folder: str, count: int) -> list[tuple[str, Walked]]:
    found = []
    for name in names(count):
        path = root_path / folder / name
        stat = path.stat()
        found.append((f"{folder}/{name}", Walked(name, path, stat.st_size, stat.st_mtime_ns)))
    return found


async def no_beat() -> None:
    """A heartbeat nobody listens to."""


async def test_a_canceled_scan_stops_while_it_looks_ahead(
    share: lanes.StorageLanes,
    scan: Scan,
    root: Root,
    root_path: Path,
    temp_db: Database,
    service: LibraryService,
    context_for: Callable[..., Awaitable[JobContext]],
) -> None:
    await files_in(root_path, scan, "old", 9)
    before = await everywhere(temp_db)
    move(root_path, "old", "new", 9)
    beats = 0

    async def canceled_at_the_second() -> None:
        nonlocal beats
        beats += 1
        if beats == 2:
            raise JobCanceled("canceled")

    moved = moved_files.MovedFiles(
        await context_for(jobs.SCAN, {"root_id": root.id}),
        service,
        root_id=root.id,
        folders={},
        beat=canceled_at_the_second,
    )
    moved.expect(walked(root_path, "new", 9))

    with pytest.raises(JobCanceled):
        await moved.placed(f"new/{names(1)[0]}")
    assert await everywhere(temp_db) == before


async def test_a_folder_that_stopped_answering_has_nothing_placed_in_it(
    share: lanes.StorageLanes,
    scan: Scan,
    root: Root,
    root_path: Path,
    temp_db: Database,
    service: LibraryService,
    context_for: Callable[..., Awaitable[JobContext]],
) -> None:
    await files_in(root_path, scan, "old", 2)
    before = await everywhere(temp_db)
    move(root_path, "old", "new", 2)
    quiet: set[str] = set()
    moved = moved_files.MovedFiles(
        await context_for(jobs.SCAN, {"root_id": root.id}),
        service,
        root_id=root.id,
        folders={},
        beat=no_beat,
        unjudged=quiet,
    )
    moved.expect(walked(root_path, "new", 2))
    # Said after the files were expected: a pass learns it while it reads.
    quiet.add("new/")

    assert not await moved.placed(f"new/{names(2)[0]}")
    assert await everywhere(temp_db) == before


@pytest.fixture
async def left_old(
    share: lanes.StorageLanes, scan: Scan, root: Root, root_path: Path, content_store: ContentStore
) -> list[MovedFile]:
    """Six files as a scan hands them over: each at `old` in the rows, wanted in the top folder."""
    await files_in(root_path, scan, "old", 6)
    found = []
    for name in names(6):
        was = await content_store.location_at(root.id, f"old/{name}")
        assert was is not None
        assert was.size_bytes is not None
        assert was.mtime is not None
        found.append(
            MovedFile(was.asset_id, root.id, name, None, was.size_bytes, was.mtime, left=[was])
        )
    return found


class Kept(PagePacer):
    """Pages of four, each followed by the same pause; what it was told they held."""

    def __init__(self) -> None:
        super().__init__(4, most=4, least=4)
        self.pause = 0.2
        self.told: list[float] = []

    def held(self, held_ms: float, *, carried: int | None = None) -> None:
        self.told.append(held_ms)


async def test_a_short_page_says_nothing_of_how_long_a_whole_one_holds(
    left_old: list[MovedFile], content_store: ContentStore
) -> None:
    pacer = Kept()
    assert await content_store.place_unread(left_old, pacer=pacer) == set(names(6))
    assert len(pacer.told) == 1


async def test_the_writer_is_left_free_for_the_pause_between_two_pages(
    left_old: list[MovedFile], content_store: ContentStore
) -> None:
    began = time.monotonic()
    await content_store.place_unread(left_old, pacer=Kept())
    # Less a tick of the clock.
    assert time.monotonic() - began >= 0.18


async def test_files_are_looked_up_together_each_by_its_own_name_size_and_age(
    left_old: list[MovedFile], content_store: ContentStore, temp_db: Database
) -> None:
    first, second, packed = left_old[:3]
    await temp_db.execute(
        "UPDATE asset_locations SET archive_rel_path = 'set.zip' WHERE id = ?", (packed.left[0].id,)
    )

    found = await content_store.recorded_like(
        [
            (second.rel_path, second.size_bytes, second.mtime),
            (first.rel_path.upper(), first.size_bytes, first.mtime),
            (packed.rel_path, packed.size_bytes, packed.mtime),
            (first.rel_path, first.size_bytes, first.mtime),
        ]
    )

    assert [[one.id for one in places] for places in found] == [
        [second.left[0].id],
        [],
        [],
        [first.left[0].id],
    ]


def test_a_restart_decides_again_every_file_placed_ahead_of_its_turn() -> None:
    lane = 100
    ahead = PLAN_WRITE_BATCH + lane + moved_files.LOOKED_AT_TOGETHER
    assert ahead < scan_pass.RECHECKED
