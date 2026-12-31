# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file past Windows' limit goes when it is deleted, and stays in Sift while the disk has it."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import sift.main  # noqa: F401 (every store a file's end clears registers itself)
from sift.kernel.access import Viewer
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, FolderRow, LibraryStore, Location
from sift.kernel.db import Database
from sift.kernel.ingress import Origin, verify_ingress
from sift.kernel.long_paths import open_whole, read_bytes, system_path, system_tree
from sift.slices.delete import gone, service, unlinking
from sift.slices.delete.outcome import _Tally
from sift.slices.delete.refusals import DeleteRefused
from sift.slices.delete.service import Deleter
from sift.slices.delete.tests.conftest import CORPUS, Library
from sift.slices.library_roots import sweeping
from sift.testing.short_paths import long_paths_really_off

DEEP = f"harbor/{'d' * 110}/{'d' * 110}"
Add = Callable[[str], Any]

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="the limit is Windows' own")


def there(path: Path) -> bool:
    return os.path.exists(system_path(path))


def _put(file: Path, body: bytes) -> Path:
    os.makedirs(system_tree(file.parent), exist_ok=True)
    with open_whole(file, "wb") as writing:
        writing.write(body)
    return file


@pytest.fixture
async def folder(library_store: LibraryStore, managed: Library) -> FolderRow:
    """The folder deleted, with a row for each folder inside it."""
    for rel_path in (DEEP.rpartition("/")[0], DEEP):
        await library_store.upsert_folder(managed.root.id, rel_path)
    found = await library_store.folder_at(managed.root.id, "harbor")
    assert found is not None
    return found


@pytest.fixture
def add(
    content_store: ContentStore,
    library_store: LibraryStore,
    managed: Library,
    folder: FolderRow,
    settings: Settings,
) -> Add:
    """A file in the deep folder, with bytes of its own, as a scan would take it in."""

    async def added(name: str) -> Location:
        body = (CORPUS / "accepted.mp4").read_bytes() + name.encode()
        file = _put(managed.path / DEEP / name, body)
        assert len(str(file)) > 260
        inside = await library_store.folder_at(managed.root.id, DEEP)
        assert inside is not None
        taken = await content_store.ingest(
            verify_ingress(file, origin=Origin.SCAN, settings=settings),
            root_id=managed.root.id,
            rel_path=f"{DEEP}/{name}",
            folder_id=inside.id,
        )
        (location,) = await content_store.locations(taken.asset.id)
        return location

    return added


@pytest.fixture
def off() -> Iterator[None]:
    with long_paths_really_off():
        yield


async def test_a_folder_goes_with_the_deep_file_in_it(
    deleter: Deleter, managed: Library, admin: Viewer, folder: FolderRow, add: Add, off: None
) -> None:
    deep = await add("a.mp4")
    cleared = await deleter.remove_folder(folder.id, actor=admin)
    assert not there(managed.path / "harbor")
    assert await deleter.gone_of([deep.asset_id]) == [deep.asset_id]
    assert (cleared.files, cleared.directories, cleared.left_behind) == (1, 3, False)


async def test_a_deep_file_the_disk_keeps_stays_in_sift(
    deleter: Deleter, managed: Library, admin: Viewer, folder: FolderRow, add: Add, off: None
) -> None:
    deep = await add("a.mp4")
    with (
        open_whole(managed.path / deep.rel_path, "rb"),
        pytest.raises(DeleteRefused, match="is using the file"),
    ):
        await deleter.remove_folder(folder.id, actor=admin)
    assert there(managed.path / deep.rel_path)
    assert await deleter.gone_of([deep.asset_id]) == []


async def test_a_folder_with_a_file_sift_does_not_know_stays_with_its_row(
    deleter: Deleter,
    library_store: LibraryStore,
    managed: Library,
    admin: Viewer,
    folder: FolderRow,
    add: Add,
    off: None,
) -> None:
    await add("a.mp4")
    other = _put(managed.path / DEEP / "notes.txt", b"mine")
    cleared = await deleter.remove_folder(folder.id, actor=admin)
    assert (cleared.files, cleared.directories, cleared.left_behind) == (1, 0, True)
    assert read_bytes(other) == b"mine"
    assert await library_store.folder_at(managed.root.id, DEEP) is not None


async def test_a_delete_run_again_takes_the_file_and_does_not_only_count_it(
    deleter: Deleter, managed: Library, admin: Viewer, add: Add, off: None
) -> None:
    """The run before it wrote the file down as going, and stopped before it went."""
    deep = await add("a.mp4")
    tally = _Tally(0, 0, None, None, False)
    await deleter.carry_out(
        [deep.asset_id], mode="disk", actor=admin, tally=tally, ours=frozenset({deep.id})
    )
    assert tally.removed == 1 and not there(managed.path / deep.rel_path)


async def test_a_deep_file_written_to_since_is_kept(managed: Library, add: Add, off: None) -> None:
    deep = await add("a.mp4")
    path = managed.path / deep.rel_path
    page = {deep.asset_id: [(deep, path)]}
    assert unlinking.not_as_recorded(page) == []
    _put(path, b"edited since")
    assert unlinking.not_as_recorded(page) == [deep.asset_id]


async def test_one_deep_file_goes_and_nothing_written_down_has_the_long_form(
    deleter: Deleter, managed: Library, admin: Viewer, temp_db: Database, add: Add, off: None
) -> None:
    deep, other = await add("a.mp4"), await add("b.mp4")
    assert await deleter.is_there(deep.asset_id)
    await deleter.remove(deep.asset_id, mode="disk", actor=admin)
    assert not there(managed.path / deep.rel_path) and there(managed.path / other.rel_path)
    said = await temp_db.fetch_all("SELECT * FROM workbench_decisions")
    assert said and "?\\" not in str([dict(row) for row in said])


async def test_an_empty_folder_inside_a_deep_one_goes(
    deleter: Deleter,
    library_store: LibraryStore,
    managed: Library,
    admin: Viewer,
    folder: FolderRow,
    off: None,
) -> None:
    inside = await library_store.upsert_folder(managed.root.id, f"{DEEP}/inside")
    os.makedirs(system_tree(managed.path / DEEP / "inside"))
    cleared = await deleter.remove_folder(inside.id, actor=admin)
    assert (cleared.directories, cleared.left_behind) == (1, False)
    assert os.listdir(system_path(managed.path / DEEP)) == []


async def test_the_pictures_of_a_deleted_file_go_from_a_deep_cache(
    deleter: Deleter,
    content_store: ContentStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    off: None,
) -> None:
    drawn = _put(tmp_path / DEEP / "thumb.webp", b"four")

    async def at(_rel_cache_path: str) -> Path:
        return drawn

    monkeypatch.setattr(content_store, "derivative_at", at)
    pictures: list[Any] = [SimpleNamespace(rel_cache_path="thumb.webp")]
    await deleter._drop_pictures(pictures)
    assert not there(drawn)


async def test_a_deep_copy_cut_short_is_not_there(
    deleter: Deleter, managed: Library, add: Add, off: None
) -> None:
    deep = await add("a.mp4")
    _put(managed.path / deep.rel_path, b"cut")
    assert not await deleter.is_there(deep.asset_id)


def test_an_emptied_deep_folder_goes_and_is_not_only_said_to_have(
    tmp_path: Path, off: None
) -> None:
    folder = _put(tmp_path / DEEP / ("e" * 20) / "a.jpg", b"four").parent
    assert not service.remove_directory(folder) and there(folder)
    service._unlink(folder / "a.jpg")
    assert service.remove_directory(folder) and not there(folder)
    assert service.remove_directory(folder), "one already gone is gone"


def test_a_deep_refused_file_is_remembered_until_it_is_really_gone(
    tmp_path: Path, off: None
) -> None:
    name = f"{DEEP}/a.jpg"
    file = _put(tmp_path / name, b"four")
    assert sweeping._definitely_gone(tmp_path, [name]) == []
    os.unlink(system_path(file))
    assert sweeping._definitely_gone(tmp_path, [name]) == [name]


async def test_a_deep_library_folder_answers(tmp_path: Path, off: None) -> None:
    file = _put(tmp_path / DEEP / "a.jpg", b"four")
    assert gone._answers(file.parent) and await unlinking.answers_there(file.parent)
    os.unlink(system_path(file))
    assert not gone._answers(file.parent), "one that holds nothing is how an unmounted drive looks"
