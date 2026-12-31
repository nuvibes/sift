# SPDX-License-Identifier: AGPL-3.0-or-later
"""A folder past Windows' limit is scanned, watched, caught up and browsed as any other."""

from __future__ import annotations

import os
import sys
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from sift.kernel.config import Settings
from sift.kernel.content import LibraryStore, Root, RootKind
from sift.kernel.db import Database
from sift.kernel.jobs import JobContext, JobQueue
from sift.kernel.library_write import LibraryWriteRefused
from sift.kernel.long_paths import drop_scratch, system_path, system_tree, write_bytes
from sift.slices.library_roots import (
    browse,
    catch_up,
    jobs,
    moved_folders,
    taking_in,
    walking,
    watcher,
)
from sift.slices.library_roots import service as service_module
from sift.slices.library_roots.router import _created_at
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.tests.conftest import RecordingReindexer
from sift.testing.eventually import until
from sift.testing.library import a_png
from sift.testing.short_paths import long_paths_really_off

DEEP = f"harbor/{'d' * 110}/{'d' * 110}"
FILE = f"{DEEP}/a.png"

pytestmark = [
    pytest.mark.skipif(sys.platform != "win32", reason="the limit is Windows' own"),
    pytest.mark.usefixtures("handlers"),
]


@pytest.fixture(autouse=True)
def off() -> Iterator[None]:
    with long_paths_really_off():
        yield


@pytest.fixture
def deep(root_path: Path) -> Path:
    return _put(root_path / FILE)


def _put(file: Path) -> Path:
    os.makedirs(system_tree(file.parent), exist_ok=True)
    write_bytes(file, a_png(1, 8))
    assert len(str(file)) > 260
    return file


async def test_a_scan_takes_the_file_in_once_and_by_its_ordinary_name(
    context_for: Callable[[str, dict[str, object]], Awaitable[JobContext]],
    root: Root,
    deep: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    temp_db: Database,
) -> None:
    seen = []
    for _ in range(2):
        context = await context_for(jobs.SCAN, {"root_id": root.id})
        await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)
        rows = await temp_db.fetch_all("SELECT id, rel_path, status FROM asset_locations")
        seen.append([tuple(row) for row in rows])
    assert [row[1:] for row in seen[0]] == [(FILE, "present")]
    assert seen[1] == seen[0]
    folders = await temp_db.fetch_all("SELECT rel_path FROM folders ORDER BY rel_path")
    assert DEEP in {row["rel_path"] for row in folders}
    assert not any("?" in row["rel_path"] for row in folders)


@pytest.mark.parametrize("lister", ["_fetched", "_scanned"])
def test_both_listings_name_it_plainly(
    monkeypatch: pytest.MonkeyPatch, root_path: Path, deep: Path, lister: str
) -> None:
    monkeypatch.setattr(walking, "_LISTER", getattr(walking, lister))
    walk = walking.walk_media(root_path)
    assert [(one.rel_path, one.path) for one in walk.files] == [(FILE, deep)]
    assert walk.unlisted == () and DEEP in walk.directories
    assert walk.mtimes[DEEP] is not None


def test_a_named_file_is_looked_at(root_path: Path, deep: Path) -> None:
    assert [one.rel_path for one in walking.look_at(root_path, [FILE]).files] == [FILE]


def test_a_library_folder_past_the_limit_answers(deep: Path) -> None:
    assert walking._root_answer(deep.parent) is None
    found = [one.path for one in walking.walk_media(deep.parent).files]
    assert found == [deep]


def test_the_catch_up_lists_it(root_path: Path, deep: Path) -> None:
    folder = cast("Any", SimpleNamespace(id="f", parent_id="p", rel_path=DEEP, seen_mtime=None))
    moved, walk = catch_up._folders_that_moved(root_path, [folder])
    assert [one.rel_path for one, _ in moved] == [DEEP] and walk == set()
    assert catch_up._differences(root_path, folder, set(), set()) == ({FILE}, False)


def test_its_folder_is_not_taken_for_one_that_went(root_path: Path, deep: Path) -> None:
    inside = f"{DEEP}/more"
    os.mkdir(system_tree(root_path / inside))
    assert moved_folders._there_now([DEEP, inside], root_path) == {DEEP, inside}


def test_a_change_in_it_is_measured(root_path: Path, deep: Path) -> None:
    look = watcher._measure(root_path, DEEP, [FILE])
    assert list(look.sizes) == [FILE] and look.folder_is_there


@pytest.mark.parametrize("polled", [False, True])
async def test_a_folder_moved_in_names_the_file_deep_inside_it(
    monkeypatch: pytest.MonkeyPatch,
    library_store: LibraryStore,
    job_queue: JobQueue,
    tmp_path: Path,
    polled: bool,
) -> None:
    monkeypatch.setattr(watcher, "_NATIVE_WATCH_IS_SAFE", not polled)
    monkeypatch.setattr(watcher, "DEFAULT_POLL_SECONDS", 0.05)
    _put(tmp_path / "away" / FILE)
    share = tmp_path / "share"
    share.mkdir()
    root = await library_store.create_root(name="NAS", abs_path=share, kind=RootKind.NAS)
    watching = watcher.LibraryWatcher(
        library_store, job_queue, quiet_seconds=0.3, tick_seconds=0.05, cooldown_seconds=0.0
    )
    await watching.start()
    await watching.watching()

    async def named() -> bool:
        asked = [job.payload for job in (await job_queue.list(job_type=jobs.SCAN)).jobs]
        return any(one["root_id"] == root.id and one.get("paths") == [FILE] for one in asked)

    try:
        os.rename(tmp_path / "away" / "harbor", share / "harbor")
        await until(named)
    finally:
        await watching.stop()


def test_it_is_browsed(root_path: Path, deep: Path) -> None:
    browse._opens(deep.parent)
    above = browse._read(deep.parent.parent)
    assert [entry.name for entry in above.entries] == [deep.parent.name]
    assert browse._read(deep.parent).files == 1
    assert browse._resolve_all([deep.parent]) == [(deep.parent, deep.parent)]


def test_its_folder_has_a_date_and_is_found_on_the_disk(root_path: Path, deep: Path) -> None:
    assert _created_at(deep.parent) is not None
    assert service_module._folder_on_disk(root_path, DEEP) == deep.parent
    with pytest.raises(
        LibraryWriteRefused, match=r'" already exists in that folder. Choose a different name.'
    ):
        service_module._folder_on_disk(root_path, FILE)


@pytest.mark.parametrize("length", [240, 300])
async def test_an_archive_has_scratch_in_a_cache_at_the_limit_and_past_it(
    tmp_path: Path, length: int
) -> None:
    within = length - len(str(tmp_path)) - len("//incoming")
    cache = tmp_path / ("c" * (within // 2)) / ("c" * (within - within // 2 - 1))
    settings = cast("Settings", SimpleNamespace(cache_dir=cache))
    scratch = await taking_in._scratch_of_its_own(settings)
    assert scratch.parent == cache / "incoming" and "?" not in str(scratch)
    assert os.path.isdir(system_path(scratch))
    member = scratch / "a.png"
    write_bytes(member, b"png")
    drop_scratch(member)
    assert not os.path.exists(system_path(member))
    drop_scratch(member)
