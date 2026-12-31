# SPDX-License-Identifier: AGPL-3.0-or-later
"""A folder can refuse new files and still let the ones in it go: a delete there is allowed."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.access import Viewer
from sift.kernel.content import ContentStore, LibraryStore
from sift.kernel.ids import new_id
from sift.kernel.ingress import ALLOWED_MEDIA
from sift.kernel.library_write import LibraryWriteRefused, check_may_change
from sift.slices.delete import unwritable
from sift.slices.delete.refusals import NOT_ALLOWED_TO, NOT_ALLOWED_TO_MANY, DeleteRefused
from sift.slices.delete.service import Deleter
from sift.slices.delete.unwritable import kept_in_their_folder

from .conftest import Library

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.skipif(sys.platform != "win32", reason="elsewhere one permission covers both"),
]

EVERYONE = "*S-1-1-0"


def _permission(target: Path, *change: str) -> None:
    subprocess.run(["icacls", str(target), *change], capture_output=True, check=True, timeout=30)


@pytest.fixture
def deny() -> Iterator[Callable[[Path, str], None]]:
    """Take a right on one real folder or file from everybody, given back when the test ends."""
    denied: list[Path] = []

    def take(target: Path, rights: str) -> None:
        _permission(target, "/deny", f"{EVERYONE}:({rights})")
        denied.append(target)

    yield take
    for target in reversed(denied):
        if target.exists():
            _permission(target, "/remove:d", EVERYONE)


async def test_a_file_in_a_folder_that_takes_nothing_new_is_deleted(
    deleter: Deleter,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    deny: Callable[[Path, str], None],
) -> None:
    one = await add_file(managed, "one.mp4")
    two = await add_file(managed, "two.mkv", source="accepted.mkv")
    deny(managed.path, "WD,AD")
    with pytest.raises(LibraryWriteRefused):
        await check_may_change(managed.path)
    ids = [one.asset.id, two.asset.id]
    reach = await deleter.reach(ids, actor=admin)
    assert (reach.unwritable, reach.refusal) == (0, "")

    await deleter.remove_many(ids, mode="disk", actor=admin)

    assert list(managed.path.iterdir()) == []


async def test_a_file_windows_will_not_let_go_is_still_refused_before_anything_goes(
    deleter: Deleter,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    deny: Callable[[Path, str], None],
) -> None:
    kept = await add_file(managed, "kept.mp4")
    deny(managed.path, "WD,AD,DC")
    deny(managed.path / "kept.mp4", "DE")

    reach = await deleter.reach([kept.asset.id], actor=admin)

    assert reach.unwritable == 1
    assert reach.refusal == NOT_ALLOWED_TO
    with pytest.raises(DeleteRefused):
        await deleter.remove(kept.asset.id, mode="disk", actor=admin)
    assert (managed.path / "kept.mp4").exists()


@pytest.mark.parametrize("order", [1, -1], ids=["the one that goes first", "the one that stays"])
async def test_one_file_that_can_go_does_not_answer_for_the_next(
    deleter: Deleter,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    deny: Callable[[Path, str], None],
    order: int,
) -> None:
    goes = await add_file(managed, "goes.mp4")
    stays = await add_file(managed, "stays.mkv", source="accepted.mkv")
    deny(managed.path, "WD,AD,DC")
    deny(managed.path / "stays.mkv", "DE")

    ids = [goes.asset.id, stays.asset.id][::order]
    done = await deleter.remove_many(ids, mode="disk", actor=admin)

    assert [one.name for one in managed.path.iterdir()] == ["stays.mkv"]
    assert done.skipped == 1
    assert (done.reason, done.reason_many) == (NOT_ALLOWED_TO, NOT_ALLOWED_TO_MANY)


async def test_the_question_counts_the_files_that_stay_and_no_others(
    deleter: Deleter,
    content_store: ContentStore,
    managed: Library,
    admin: Viewer,
    deny: Callable[[Path, str], None],
) -> None:
    """One file of a folder answered for all five: the question said all five go, and two stayed."""
    names = [f"clip{nth}.mp4" for nth in range(5)]
    ids = []
    for name in names:
        (managed.path / name).write_bytes(name.encode())
        asset, _new = await content_store.upsert_asset(
            digest=name, media=ALLOWED_MEDIA[0], size_bytes=len(name)
        )
        ids.append(asset.id)
        await content_store.add_location(
            asset_id=asset.id, root_id=managed.root.id, rel_path=name, size_bytes=len(name), mtime=1
        )
    deny(managed.path, "WD,AD,DC")
    for name in (names[1], names[3]):
        deny(managed.path / name, "DE")

    for order in (ids, ids[::-1], [ids[1], ids[0]]):
        reach = await deleter.reach(order, actor=admin)
        kept = len({ids[1], ids[3]} & set(order))
        assert (reach.unwritable, reach.refusal) == (kept, NOT_ALLOWED_TO)

    done = await deleter.remove_many(ids, mode="disk", actor=admin)
    assert (done.removed, done.skipped, done.reason_many) == (3, 2, NOT_ALLOWED_TO_MANY)
    assert sorted(one.name for one in managed.path.iterdir()) == [names[1], names[3]]


async def test_files_not_asked_about_in_time_are_not_counted(
    deleter: Deleter,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    deny: Callable[[Path, str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    kept = await add_file(managed, "kept.mp4")
    deny(managed.path, "WD,AD,DC")
    deny(managed.path / "kept.mp4", "DE")
    monkeypatch.setattr(unwritable, "FILES_ASKED_SECONDS", 0.0)

    assert (await deleter.reach([kept.asset.id], actor=admin)).unwritable == 0


async def test_a_folder_with_one_file_that_stays_loses_none(
    deleter: Deleter,
    library_store: LibraryStore,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    deny: Callable[[Path, str], None],
) -> None:
    folder = await library_store.upsert_folder(managed.root.id, "clips")
    await add_file(managed, "clips/goes.mp4", folder_id=folder.id)
    await add_file(managed, "clips/stays.mkv", source="accepted.mkv", folder_id=folder.id)
    deny(managed.path / "clips", "WD,AD,DC")
    deny(managed.path / "clips/stays.mkv", "DE")

    with pytest.raises(DeleteRefused):
        await deleter.remove_folder(folder.id, actor=admin)

    there = sorted(one.name for one in (managed.path / "clips").iterdir())
    assert there == ["goes.mp4", "stays.mkv"]


async def test_a_folder_that_takes_nothing_new_goes_with_its_files(
    deleter: Deleter,
    library_store: LibraryStore,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    deny: Callable[[Path, str], None],
) -> None:
    folder = await library_store.upsert_folder(managed.root.id, "clips")
    await add_file(managed, "clips/one.mp4", folder_id=folder.id)
    deny(managed.path / "clips", "WD,AD")

    await deleter.remove_folder(folder.id, actor=admin)

    assert not (managed.path / "clips").exists()


async def test_every_copy_of_a_library_folder_that_is_gone_says_why_it_stays(
    deleter: Deleter, managed: Library, add_file: Any, content_store: ContentStore
) -> None:
    held = await add_file(managed, "kept.mp4")
    (copy,) = await content_store.locations(held.asset.id)
    nowhere = replace(copy, root_id=new_id())

    said = await kept_in_their_folder(deleter._library, content_store, [nowhere])

    assert said.keys() == {copy.id} and said[copy.id]
