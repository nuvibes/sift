# SPDX-License-Identifier: AGPL-3.0-or-later
"""A move works in folders deeper than Windows' limit, and its scratch name is never the reason a
file stays.

The trees are real, and `short_paths` answers for a Windows with its long-path setting off, so these
fail on any machine when a call is handed the ordinary form of a path."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import long_paths
from sift.kernel.access import Viewer
from sift.kernel.content import LibraryStore, mounts
from sift.kernel.content.transfers import Step, Transfer, TransferStore
from sift.kernel.db import Database
from sift.kernel.long_paths import (
    plain_path,
    read_bytes,
    system_path,
    system_tree,
    write_bytes,
)
from sift.slices.organize import service as organize_service
from sift.slices.organize import transfer
from sift.slices.organize.service import Organizer, OrganizeRefused
from sift.testing.short_paths import FILE, long_paths_really_off, turn_long_paths_off

from .conftest import CORPUS, Library

pytestmark = pytest.mark.anyio

windows = pytest.mark.skipif(os.name != "nt", reason="the limit is Windows' own")

#: Two of these under a library folder are past the limit.
DEEP = "d" * 120


def _asked_by_its_calls_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    """That a path past the limit is refused before any call has tests of its own below."""
    monkeypatch.setattr(long_paths, "long_paths_on", lambda: True)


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
    _asked_by_its_calls_alone(monkeypatch)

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
    _asked_by_its_calls_alone(monkeypatch)

    moved, stayed = transfer.carry_loose(source, target, "01HX0000000000000000000101", set())

    assert (moved, stayed.files) == (1, 0)
    assert files_under(target) == [f"{DEEP}/{DEEP}/notes.txt"]
    assert transfer.prune_empty(source)
    assert not os.path.lexists(system_path(source))


# --- the scratch name -------------------------------------------------------------------------


def test_a_scratch_name_is_fourteen_characters_whatever_the_file_is_called() -> None:
    assert transfer.working_name("01HX0000000000000000000101") == ".00000101.sift"


@pytest.mark.parametrize(
    ("name", "ours"),
    [
        (".00000101.sift", True),
        (".beach.mp4.01HX0000000000000000000101.sift-part", True),
        ("beach.sift", False),
        (".settings.sift", False),
        ("beach.sift-part", False),
    ],
)
def test_a_scratch_file_of_this_version_or_an_earlier_one_is_known(name: str, ours: bool) -> None:
    assert transfer.is_working(name) is ours


def test_scratch_files_are_not_carried_and_a_file_that_only_looks_like_one_is(
    tmp_path: Path,
) -> None:
    source, target = tmp_path / "from", tmp_path / "to"
    source.mkdir()
    target.mkdir()
    old = ".beach.mp4.01HX0000000000000000000101.sift-part"
    for name in (".00000101.sift", old, "project.sift"):
        (source / name).write_bytes(b"part")

    moved, _stayed = transfer.carry_loose(source, target, "01HX0000000000000000000102", set())

    assert moved == 1
    assert files_under(target) == ["project.sift"]


async def test_a_path_that_just_fits_is_moved_without_a_longer_one(
    organizer: Organizer,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The fault as it was met: the file fits, and only the copy's scratch name did not."""
    name = "a" * 40 + ".mp4"
    ingested = await add_file(managed, name)
    folder = "f" * (FILE - len(str(second_managed.path / "x" / name)) + 1)
    assert len(str(second_managed.path / folder / name)) == FILE
    monkeypatch.setattr(organize_service, "same_filesystem", lambda one, other: False)
    row = await library_store.upsert_folder(second_managed.root.id, folder)
    os.makedirs(system_path(second_managed.path / folder))
    asked = turn_long_paths_off(monkeypatch)

    await organizer.move(ingested.asset.id, folder_id=row.id, actor=admin)

    assert files_under(second_managed.path) == [f"{folder}/{name}"]
    assert max(len(plain_path(one)) for one in asked if folder in one) == FILE


async def test_a_file_that_has_the_scratch_name_is_never_removed(
    organizer: Organizer,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ingested = await add_file(managed, "a.mp4")
    monkeypatch.setattr(organize_service, "same_filesystem", lambda one, other: False)
    monkeypatch.setattr(transfer, "new_id", lambda: "01HX0000000000000000000101")
    theirs = second_managed.path / ".00000101.sift"
    theirs.write_bytes(b"somebody else's")
    top = await library_store.root_folder(second_managed.root.id)
    assert top is not None

    with pytest.raises(OrganizeRefused) as refused:
        await organizer.move(ingested.asset.id, folder_id=top.id, actor=admin)

    assert str(refused.value) == transfer.SCRATCH_TAKEN
    assert theirs.read_bytes() == b"somebody else's"
    assert files_under(managed.path) == ["a.mp4"]
    assert await organizer.settle_moves() == 0
    assert theirs.exists()


@pytest.mark.parametrize(
    "scratch", [".00000101.sift", ".a.mp4.01HX0000000000000000000101.sift-part"]
)
async def test_what_a_stop_left_is_cleared_under_its_new_name_and_its_old_one(
    organizer: Organizer,
    temp_db: Database,
    managed: Library,
    second_managed: Library,
    add_file: Callable[..., Any],
    scratch: str,
) -> None:
    ingested = await add_file(managed, "a.mp4")
    left = second_managed.path / scratch
    left.write_bytes(b"half")
    interrupted = Transfer(
        id="01HX0000000000000000000101",
        location_id=ingested.location.id,
        asset_id=ingested.asset.id,
        from_root_id=managed.root.id,
        from_rel_path="a.mp4",
        to_root_id=second_managed.root.id,
        to_rel_path="a.mp4",
        to_folder_id=None,
        staging=scratch,
        step=Step.INTENT,
    )
    await TransferStore(temp_db).begin(interrupted, now=1)

    assert await organizer.settle_moves() == 0

    assert not left.exists()
    assert files_under(managed.path) == ["a.mp4"]


# --- a path too long to keep ------------------------------------------------------------------


@pytest.fixture
def off(monkeypatch: pytest.MonkeyPatch) -> None:
    """Windows opens no ordinary path past its limit."""
    monkeypatch.setattr(long_paths, "long_paths_on", lambda: False)


@pytest.fixture
def really_off() -> Iterator[None]:
    """The whole test, its set-up included, in a process where Windows itself refuses a plain
    path past the limit: what a PC with the setting off is."""
    with long_paths_really_off():
        yield


async def _deep_folder(library_store: LibraryStore, library: Library) -> str:
    os.makedirs(system_tree(library.path / DEEP / DEEP), exist_ok=True)
    return (await library_store.upsert_folder(library.root.id, f"{DEEP}/{DEEP}")).id


@windows
async def test_a_file_whose_path_would_be_too_long_stays_and_says_what_to_do(
    organizer: Organizer,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    off: None,
) -> None:
    ingested = await add_file(managed, "beach.mp4")
    folder = await _deep_folder(library_store, second_managed)

    with pytest.raises(OrganizeRefused) as refused:
        await organizer.move(ingested.asset.id, folder_id=folder, actor=admin)

    assert str(refused.value) == (
        'The full path of "beach.mp4" in that folder would be too long for Windows to open, so the '
        "file stays where it is. Give a folder on the way there a shorter name, or choose a "
        "folder nearer the top of its disk."
    )
    assert files_under(managed.path) == ["beach.mp4"]
    assert files_under(second_managed.path) == []


@windows
async def test_a_rules_move_to_too_long_a_path_makes_no_folder_on_the_way(
    organizer: Organizer,
    managed: Library,
    second_managed: Library,
    add_file: Callable[..., Any],
    off: None,
) -> None:
    ingested = await add_file(managed, "beach.mp4")

    with pytest.raises(OrganizeRefused, match="too long for Windows"):
        await organizer.move_to(
            ingested.location.id,
            root_id=second_managed.root.id,
            rel_path=f"{DEEP}/{DEEP}/beach.mp4",
        )

    assert list(second_managed.path.iterdir()) == []


@windows
async def test_a_name_that_makes_the_path_too_long_is_refused_as_a_name(
    really_off: None,
    organizer: Organizer,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    off: None,
) -> None:
    ingested = await add_file(managed, "a.mp4")
    room = FILE - len(str(managed.path)) - 1
    # A name over 200 characters is refused as a name before its path is looked at.
    name = "n" * min(room, 196) + ".mp4"
    if len(name) <= room:
        pytest.skip("this temporary folder is too near the top of its disk for one name to do it")

    with pytest.raises(OrganizeRefused) as told:
        await organizer.rename(ingested.asset.id, new_name=name, actor=admin)

    assert str(told.value) == organize_service.NAME_TOO_LONG
    assert files_under(managed.path) == ["a.mp4"]


@windows
async def test_a_copy_past_the_limit_is_built_on_a_disk_of_this_pc(
    really_off: None,
    organizer: Organizer,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
) -> None:
    os.makedirs(system_tree(managed.path / DEEP / DEEP))
    ingested = await add_file(managed, f"{DEEP}/{DEEP}/a.mp4")
    assert not await organizer.name_taken_beside(ingested.asset.id, filename="b.mp4", actor=admin)
    staged = await organizer.stage_beside(ingested.asset.id, filename="b.mp4", actor=admin)
    write_bytes(staged.working, (CORPUS / "accepted.mp4").read_bytes())
    placed = await organizer.keep(staged)
    assert read_bytes(placed.path) == (CORPUS / "accepted.mp4").read_bytes()
    assert await organizer.name_taken_beside(ingested.asset.id, filename="b.mp4", actor=admin)
    assert placed.path == managed.path / DEEP / DEEP / "b.mp4"
    assert files_under(managed.path) == [f"{DEEP}/{DEEP}/a.mp4", f"{DEEP}/{DEEP}/b.mp4"]


@windows
@pytest.mark.parametrize("drive_type", [None, 0, 1, 2, 4, 5, 6])
async def test_a_copy_past_the_limit_is_refused_anywhere_else(
    really_off: None,
    organizer: Organizer,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
    off: None,
    drive_type: int | None,
) -> None:
    """A share (4), a removable disk (2), or one Windows won't describe: none was tried."""
    os.makedirs(system_tree(managed.path / DEEP / DEEP))
    ingested = await add_file(managed, f"{DEEP}/{DEEP}/a.mp4")
    monkeypatch.setattr(mounts, "_drive_type", lambda _path: drive_type)

    for asked in (organizer.stage_beside, organizer.name_taken_beside):
        with pytest.raises(OrganizeRefused) as told:
            await asked(ingested.asset.id, filename="b.mp4", actor=admin)
        assert str(told.value) == organize_service.NAME_TOO_LONG

    assert files_under(managed.path) == [f"{DEEP}/{DEEP}/a.mp4"]


@windows
async def test_a_copy_that_fits_is_built_on_a_share_as_before(
    organizer: Organizer,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
    off: None,
) -> None:
    ingested = await add_file(managed, "a.mp4")
    monkeypatch.setattr(mounts, "_drive_type", lambda _path: 4)

    staged = await organizer.stage_beside(ingested.asset.id, filename="b.mp4", actor=admin)

    assert staged.filename == "b.mp4"


@windows
async def test_a_copy_whose_name_no_disk_takes_is_refused_on_any(
    organizer: Organizer,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
) -> None:
    """Windows counts such a character as two, so 130 of them are past the 255 a name may have."""
    ingested = await add_file(managed, "a.mp4")

    with pytest.raises(OrganizeRefused) as told:
        await organizer.stage_beside(
            ingested.asset.id, filename="\U0001f3d6" * 130 + ".mp4", actor=admin
        )

    assert str(told.value) == organize_service.NAME_TOO_LONG


@windows
def test_what_has_no_row_and_would_be_too_long_stays_and_one_is_named(
    tmp_path: Path, off: None
) -> None:
    source, target = tmp_path / "from", tmp_path / "to"
    os.makedirs(system_tree(source / DEEP / DEEP))
    target.mkdir()
    for name in ("a.txt", "b.txt"):
        with open(system_tree(source / DEEP / DEEP / name), "wb") as writing:
            writing.write(b"notes")

    moved, stayed = transfer.carry_loose(source, target, "01HX0000000000000000000101", set())

    assert moved == 0
    assert stayed.words() == (
        f'2 files stayed where they were: {transfer.TOO_LONG} One of them is "a.txt".'
    )
    assert files_under(target) == []


@windows
async def test_undo_still_brings_a_file_back_to_a_path_past_the_limit(
    organizer: Organizer,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It is where the file was, so Undo never refuses it for its length."""
    monkeypatch.setattr(long_paths, "long_paths_on", lambda: True)
    ingested = await add_file(managed, "a.mp4")
    folder = await _deep_folder(library_store, second_managed)
    await organizer.move(ingested.asset.id, folder_id=folder, actor=admin)
    top = await library_store.root_folder(managed.root.id)
    assert top is not None
    back = await organizer.move(ingested.asset.id, folder_id=top.id, actor=admin)
    monkeypatch.setattr(long_paths, "long_paths_on", lambda: False)

    await organizer.undo(back.move_id, actor=admin)

    assert files_under(second_managed.path) == [f"{DEEP}/{DEEP}/a.mp4"]
