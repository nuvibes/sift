# SPDX-License-Identifier: AGPL-3.0-or-later
"""The disk says "not there" of a file that is there: Sift looks again, and forgets nothing."""

from __future__ import annotations

import errno
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import sift.main  # noqa: F401 (every store a file's end clears registers itself)
from sift.kernel.access import Viewer
from sift.kernel.content import ContentStore, LibraryStore
from sift.slices.delete import service, unlinking
from sift.slices.delete.outcome import _Tally
from sift.slices.delete.refusals import NOT_DELETED, DeleteRefused
from sift.slices.delete.service import Deleter
from sift.slices.delete.tests.conftest import Library
from sift.slices.delete.tests.test_a_delete_in_pages import _filed


def not_there(path: Path | str) -> None:
    raise FileNotFoundError(errno.ENOENT, "not there", str(path))


@pytest.fixture
def mistaken(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service, "_unlink", not_there)


async def test_a_folders_delete_keeps_the_file_and_says_it_stayed(
    deleter: Deleter,
    managed: Library,
    admin: Viewer,
    content_store: ContentStore,
    library_store: LibraryStore,
    mistaken: None,
) -> None:
    folder, ids = await _filed(content_store, library_store, managed, 1)
    with pytest.raises(DeleteRefused) as refused:
        await deleter.remove_folder(folder.id, actor=admin)
    assert str(refused.value) == NOT_DELETED
    assert await deleter.gone_of(ids) == []
    assert await library_store.get_folder(folder.id) is not None


async def test_a_selection_run_again_keeps_it_though_the_run_before_wrote_it_down(
    deleter: Deleter,
    managed: Library,
    admin: Viewer,
    add_file: Callable[..., Any],
    mistaken: None,
) -> None:
    added = await add_file(managed, "a.mp4")
    tally = _Tally(0, 0, None, None, False)
    ours = frozenset({added.location.id})
    await deleter.carry_out([added.asset.id], mode="disk", actor=admin, tally=tally, ours=ours)
    assert (tally.removed, tally.reason) == (0, NOT_DELETED)
    assert await deleter.gone_of([added.asset.id]) == []


async def test_one_file_is_not_said_to_have_moved(
    deleter: Deleter,
    managed: Library,
    admin: Viewer,
    add_file: Callable[..., Any],
    mistaken: None,
) -> None:
    added = await add_file(managed, "a.mp4")
    with pytest.raises(FileNotFoundError):
        await deleter.remove(added.asset.id, mode="disk", actor=admin)
    assert await deleter.gone_of([added.asset.id]) == []


def test_an_emptied_folder_still_there_is_not_said_to_have_gone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "inside"
    folder.mkdir()
    monkeypatch.setattr(os, "rmdir", not_there)
    assert not service.remove_directory(folder)


def test_a_second_look_that_is_refused_confirms_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = tmp_path / "a.mp4"
    with pytest.raises(unlinking.ConfirmedGone):
        unlinking.or_confirmed(not_there, file)

    def refused(*_asked: Any, **_options: Any) -> None:
        raise PermissionError(errno.EACCES, "no")

    monkeypatch.setattr(os, "stat", refused)
    with pytest.raises(FileNotFoundError) as said:
        unlinking.or_confirmed(not_there, file)
    assert not isinstance(said.value, unlinking.ConfirmedGone)
