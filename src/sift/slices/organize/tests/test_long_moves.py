# SPDX-License-Identifier: AGPL-3.0-or-later
"""A move works in folders deeper than Windows' limit, and its scratch name is never the reason a
file stays.

The trees are real, and `short_paths` answers for a Windows with its long-path setting off, so these
fail on any machine when a call is handed the ordinary form of a path."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.access import Viewer
from sift.kernel.content import LibraryStore
from sift.kernel.long_paths import plain_path, system_path, system_tree
from sift.slices.organize import service as organize_service
from sift.slices.organize import transfer
from sift.slices.organize.service import Organizer
from sift.testing.short_paths import turn_long_paths_off

from .conftest import CORPUS, Library

pytestmark = pytest.mark.anyio

#: Two of these under a library folder are past the limit.
DEEP = "d" * 120


def files_under(folder: Path) -> list[str]:
    """Every file under a folder, at any depth."""
    top = system_tree(folder)
    return sorted(
        os.path.relpath(plain_path(os.path.join(here, name)), folder).replace("\\", "/")
        for here, _folders, names in os.walk(top)
        for name in names
    )


@pytest.mark.parametrize("same_disk", [True, False])
async def test_a_file_moves_into_a_deep_folder_and_its_undo_brings_it_back(
    organizer: Organizer,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
    same_disk: bool,
) -> None:
    ingested = await add_file(managed, "trips/a.mp4")
    monkeypatch.setattr(organize_service, "same_filesystem", lambda one, other: same_disk)
    folder = await library_store.upsert_folder(second_managed.root.id, f"{DEEP}/{DEEP}")
    os.makedirs(system_tree(second_managed.path / DEEP / DEEP))
    turn_long_paths_off(monkeypatch)

    moved = await organizer.move(ingested.asset.id, folder_id=folder.id, actor=admin)

    assert files_under(managed.path) == []
    assert files_under(second_managed.path) == [f"{DEEP}/{DEEP}/a.mp4"]

    await organizer.undo(moved.move_id, actor=admin)

    assert files_under(managed.path) == ["trips/a.mp4"]
    assert files_under(second_managed.path) == []


async def test_what_a_folder_holds_past_the_limit_goes_with_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The folder walked is a short path; only what is under it is long, and none of it is missed."""
    source, target = tmp_path / "from", tmp_path / "to"
    os.makedirs(system_tree(source / DEEP / DEEP))
    with open(system_tree(source / DEEP / DEEP / "notes.txt"), "wb") as writing:
        writing.write((CORPUS / "accepted.mp4").read_bytes())
    target.mkdir()
    turn_long_paths_off(monkeypatch)

    moved, stayed = transfer.carry_loose(source, target, "01HX0000000000000000000101", set())

    assert (moved, stayed.files) == (1, 0)
    assert files_under(target) == [f"{DEEP}/{DEEP}/notes.txt"]
    assert transfer.prune_empty(source)
    assert not os.path.lexists(system_path(source))
