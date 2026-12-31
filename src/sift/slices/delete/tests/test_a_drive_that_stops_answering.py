# SPDX-License-Identifier: AGPL-3.0-or-later
"""A drive that stops answering while files go: a press is given up and says what went and what stayed,
and a task waits for the drive and carries on with nothing lost from its count."""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import lanes
from sift.kernel.access import Repository, Viewer
from sift.kernel.content import ContentStore, FolderRow, LibraryStore
from sift.kernel.jobs import JobQueue
from sift.kernel.tests.silent_disk import SilentDisk
from sift.slices.delete import service, unlinking
from sift.slices.delete.clearing import Clearing
from sift.slices.delete.refusals import FOLDER_SILENT, SILENT, SILENT_MANY, DeleteRefused, why_kept
from sift.slices.delete.service import Deleter
from sift.slices.delete.tests import test_a_large_folder_goes_exactly as folders
from sift.slices.delete.tests import test_task as selections
from sift.slices.delete.tests.conftest import Library
from sift.slices.delete.unlinking import DriveSilent

FILES, _again, _row = folders.FILES, folders._again, folders._row
claimed, filed, forgets, press, run = (
    folders.claimed,
    folders.filed,
    folders.forgets,
    folders.press,
    folders.run,
)
context_of = selections.context_of


@pytest.fixture
def drive(monkeypatch: pytest.MonkeyPatch, managed: Library) -> Iterator[SilentDisk]:
    silent = SilentDisk(monkeypatch, drive=managed.path)
    yield silent
    silent.release()


@pytest.fixture
async def two(library_store: LibraryStore, managed: Library, add_file: Any) -> tuple[str, ...]:
    """Two files in a folder: their ids, and the folder's."""
    folder = await library_store.upsert_folder(managed.root.id, "harbor")
    first = await add_file(managed, "harbor/a.mp4", folder_id=folder.id)
    second = await add_file(managed, "harbor/b.jpg", source="accepted.jpg", folder_id=folder.id)
    return first.asset.id, second.asset.id, folder.id


async def _one(deleter: Deleter, admin: Viewer, two: tuple[str, ...]) -> str:
    try:
        await deleter.remove(two[1], mode="disk", actor=admin)
    except OSError as error:
        return why_kept([error])[0]
    return ""


async def _several(deleter: Deleter, admin: Viewer, two: tuple[str, ...]) -> str:
    done = await deleter.remove_many(two[:2], mode="disk", actor=admin)
    assert (done.removed, done.skipped, done.in_use, done.moved) == (1, 1, 0, 0)
    assert done.reason_many == SILENT_MANY
    return done.reason or ""


async def _folder(deleter: Deleter, admin: Viewer, two: tuple[str, ...]) -> str:
    with pytest.raises(DeleteRefused) as refused:
        await deleter.remove_folder(two[2], actor=admin)
    went = "Sift deleted 1 file, and 1 file stayed. "
    assert str(refused.value).startswith(went)
    return str(refused.value).removeprefix(went)


@pytest.mark.parametrize("pressed", [_one, _several, _folder])
async def test_a_press_is_given_up_and_says_what_went_and_what_stayed(
    pressed: Callable[..., Awaitable[str]],
    drive: SilentDisk,
    deleter: Deleter,
    content_store: ContentStore,
    admin: Viewer,
    managed: Library,
    two: tuple[str, ...],
) -> None:
    """It waited for as long as the drive did, with nothing on the screen."""
    drive.hangs(service, "_unlink", about=managed.path / "harbor/b.jpg")

    assert await pressed(deleter, admin, two) == SILENT

    assert await content_store.get(two[1]) is not None
    await drive.answers()


async def test_a_folder_that_stays_once_its_files_went_says_so_and_goes_with_the_next_press(
    drive: SilentDisk,
    deleter: Deleter,
    library_store: LibraryStore,
    admin: Viewer,
    managed: Library,
    two: tuple[str, ...],
) -> None:
    drive.hangs(service, "remove_directory", about=managed.path)

    with pytest.raises(DeleteRefused) as refused:
        await deleter.remove_folder(two[2], actor=admin)
    assert str(refused.value) == FOLDER_SILENT
    await drive.answers()

    await deleter.remove_folder(two[2], actor=admin)
    assert await library_store.get_folder(two[2]) is None
    assert not (managed.path / "harbor").exists()


async def test_a_selections_task_waits_for_the_drive_and_counts_every_file(
    drive: SilentDisk,
    context_of: Any,
    deleter: Deleter,
    access: Repository,
    content_store: ContentStore,
    job_queue: JobQueue,
    managed: Library,
) -> None:
    """The file asked for last goes from the disk as the drive answers, after it was given up on."""
    ids = await selections._stored_twice(managed, content_store)
    context = await context_of(ids)
    drive.hangs(service, "_unlink", about=managed.path / "many5.mp4")

    with pytest.raises(lanes.StoppedAnswering):
        await selections._run(context, deleter, access)
    await drive.answers()
    await selections._run(context, deleter, access)

    row = await _row(job_queue, context.job.id)
    assert row.note == "Deleted 43 copies of 40 files from disk."
    assert [one for one in managed.path.iterdir() if one.is_file()] == []


@pytest.mark.parametrize("silent", ["a file", "the folder"])
async def test_a_folders_task_waits_for_the_drive_and_counts_every_file(
    silent: str,
    drive: SilentDisk,
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    admin: Viewer,
    managed: Library,
    job_queue: JobQueue,
) -> None:
    harbor: Path = managed.path / "harbor"
    if silent == "a file":
        drive.hangs(service, "_unlink", about=harbor / "clip03.mp4")
    else:
        drive.hangs(service, "remove_directory", about=harbor)
    said = await press(filed[0], admin)
    context = await claimed()

    with pytest.raises(lanes.StoppedAnswering):
        await run(context)
    await drive.answers()
    await run(context)

    assert (await _row(job_queue, said.job_id)).note == f"Deleted {FILES} files from disk."
    assert not harbor.exists()


async def test_a_folders_task_waits_though_the_drive_answers_the_next_question() -> None:
    """Going on to the folder itself, it would have failed for a file that was only late."""
    stopped = lanes.StoppedAnswering(Path("clip.mp4"), "drive")

    async def silent(page: Mapping[str, Any], *, again: bool) -> tuple[int, dict[str, OSError]]:
        return 0, dict.fromkeys(page, DriveSilent(stopped))

    async def starting(_page: list[str]) -> None:
        return None

    task = Clearing({"clip": []}, {}, silent, recorded=False, starting=starting)
    with pytest.raises(lanes.StoppedAnswering):
        await task.pages()

    pressed = Clearing({"clip": []}, {}, silent, recorded=False)
    assert await pressed.pages() == ()
    assert list(pressed.kept) == ["clip"], "a press says so instead"


async def test_a_drive_that_stops_answering_is_not_there_and_has_changed_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The delete itself then says that the drive does not answer."""

    async def silent(path: Path, question: Callable[[], object]) -> object:
        raise lanes.StoppedAnswering(path, "drive")

    assert await unlinking.answers_there(tmp_path) is True
    assert await unlinking.changed_since({}) == []
    monkeypatch.setattr(unlinking, "ask", silent)
    assert await unlinking.answers_there(tmp_path) is False
    copy: Any = object()
    assert await unlinking.changed_since({"a": [(copy, tmp_path / "a.mp4")]}) == []


@pytest.mark.parametrize("goes", [True, False])
async def test_a_folder_that_went_after_its_drive_was_given_up_on_is_put_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, goes: bool
) -> None:
    folder = tmp_path / "empty"
    folder.mkdir()
    made: list[Path] = []
    mkdir = os.mkdir

    async def given_up_on(
        _path: Path, do: Callable[[], object], undo: Callable[[], object]
    ) -> None:
        do()
        undo()

    def put_back(path: Path) -> None:
        made.append(path)
        mkdir(path)

    def remove(path: Path) -> bool:
        if goes:
            path.rmdir()
        return goes

    monkeypatch.setattr(unlinking, "or_undone", given_up_on)
    monkeypatch.setattr(os, "mkdir", put_back)
    assert await unlinking.directory_off(folder, remove) is goes
    assert folder.is_dir() and len(made) == int(goes)
