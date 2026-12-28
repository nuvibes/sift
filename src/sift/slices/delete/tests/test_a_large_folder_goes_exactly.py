# SPDX-License-Identifier: AGPL-3.0-or-later
"""The task deletes the files that were in the folder at the press, counts every one of them, and
leaves no file half deleted, whatever stops it."""

from __future__ import annotations

import errno
import os
import re
import shutil
import threading
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException

import sift.main  # noqa: F401 (every store a file's end clears registers itself)
from sift.kernel.access import Repository, Viewer
from sift.kernel.access.job_lines import lines_for
from sift.kernel.access.sentences_pieces import text_of
from sift.kernel.content import ContentStore, FolderRow, LibraryStore
from sift.kernel.db import Database
from sift.kernel.jobs import (
    STOP_TO_CANCEL,
    STOP_TO_HAND_BACK,
    Job,
    JobCanceled,
    JobContext,
    JobFailedPermanently,
    JobQueue,
    JobState,
    SystemCapabilities,
    WorkerPool,
    Workspaces,
    job_context,
)
from sift.kernel.tests.test_history_deletes import _line
from sift.slices.delete import folder_task, service
from sift.slices.delete.service import Deleter
from sift.slices.delete.task import MOST_WHILE_WAITING
from sift.slices.delete.tests import test_a_large_folder_deleted as handed
from sift.slices.delete.tests.conftest import Library
from sift.slices.delete.tests.test_a_delete_in_pages import _filed
from sift.slices.delete.tests.test_a_large_selection_goes_exactly import at_one_moment
from sift.slices.delete.unlinking import PAGE_FILES
from sift.testing.eventually import HELD_SECONDS, until
from sift.testing.library import hidden_row
from sift.testing.writes import count_of

# The press, the queue's own claim of the task, and what the saved filters were told.
claimed, forgets, press = handed.claimed, handed.forgets, handed.press
Forgets = handed.Forgets

FILES = PAGE_FILES + 5
RECORDED = "SELECT COUNT(*) AS n FROM workbench_decisions WHERE verb = 'deleted'"


@pytest.fixture
async def filed(
    content_store: ContentStore, library_store: LibraryStore, managed: Library
) -> tuple[FolderRow, list[str]]:
    return await _filed(content_store, library_store, managed, FILES)


@pytest.fixture
def run(deleter: Deleter, access: Repository, forgets: Any) -> Callable[[JobContext], Any]:
    async def ran(context: JobContext) -> None:
        await folder_task.delete_folder(
            context, deleter=deleter, access=access, forgets=lambda: forgets
        )

    return ran


def _names(folder: Path) -> set[str]:
    return {one.name for one in folder.iterdir()} if folder.exists() else set()


async def _listed(database: Database, under: str) -> set[str]:
    rows = await database.fetch_all(
        "SELECT filename FROM asset_locations WHERE rel_path LIKE ?", (f"{under}/%",)
    )
    return {str(row["filename"]) for row in rows}


async def _row(queue: JobQueue, job_id: str | None) -> Job:
    assert job_id is not None
    job = await queue.get(job_id)
    assert job is not None
    return job


async def _again(context: JobContext, queue: JobQueue) -> JobContext:
    """The same task on its next run, as the queue holds it now."""
    return JobContext(
        job=await _row(queue, context.job.id),
        worker_id=context.worker_id,
        queue=queue,
        capabilities=context.capabilities,
    )


async def test_only_the_files_in_the_folder_go(
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    add_file: Any,
    content_store: ContentStore,
    library_store: LibraryStore,
    managed: Library,
    admin: Viewer,
    deleter: Deleter,
    temp_db: Database,
) -> None:
    folder, ids = filed
    root = managed.root.id
    beside = await library_store.upsert_folder(root, "harbor2")
    within = await library_store.upsert_folder(root, "harbor/inner")
    other = await library_store.upsert_folder(root, "other")
    assert beside and within and other
    neighbour = await add_file(managed, "harbor2/clip00.mp4", folder_id=beside.id)
    inner = await add_file(managed, "harbor/inner/deep.jpg", "accepted.jpg", folder_id=within.id)
    # The bytes of one file of the folder, in another folder as well.
    (managed.path / "other").mkdir()
    shutil.copy2(managed.path / "harbor" / "clip07.mp4", managed.path / "other" / "copy.mp4")
    [here] = await content_store.locations(ids[7])
    await content_store.ingest(
        handed_over(managed.path / "other" / "copy.mp4"),
        root_id=root,
        rel_path="other/copy.mp4",
        folder_id=other.id,
    )

    said = await press(folder, admin)
    assert said.job_id is not None and said.files == FILES + 1
    await run(await claimed())

    assert set(await deleter.gone_of([*ids, inner.asset.id])) == {*ids, inner.asset.id} - {ids[7]}
    assert await deleter.gone_of([neighbour.asset.id]) == []
    assert _names(managed.path) == {"harbor2", "other"}
    assert _names(managed.path / "harbor2") == {"clip00.mp4"}
    assert _names(managed.path / "other") == {"copy.mp4"}
    [left] = await content_store.locations(ids[7])
    assert (left.rel_path, left.id != here.id) == ("other/copy.mp4", True)
    actors: Any = SimpleNamespace(admin=admin)
    assert (await _line(temp_db, actors)).what == (
        f"You deleted {FILES + 1} files from the disk, and 1 of the files stays in Sift because"
        " another folder has a copy"
    )


def handed_over(path: Path) -> Any:
    from sift.kernel.config import get_settings
    from sift.kernel.ingress import Origin, verify_ingress

    return verify_ingress(path, origin=Origin.SCAN, settings=get_settings())


async def test_a_file_put_in_the_folder_after_the_press_stays_and_is_said(
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    add_file: Any,
    managed: Library,
    admin: Viewer,
    job_queue: JobQueue,
    forgets: Any,
    deleter: Deleter,
) -> None:
    folder, ids = filed
    said = await press(folder, admin)
    late = await add_file(managed, "harbor/late.jpg", "accepted.jpg", folder_id=folder.id)

    await run(await claimed())

    assert _names(managed.path / "harbor") == {"late.jpg"}
    assert await deleter.gone_of([*ids, late.asset.id]) == ids
    assert (await _row(job_queue, said.job_id)).note == (
        f"Deleted {FILES} files from disk. 1 file added to the folder since stayed."
    )
    assert forgets.told == [], "a filter that names the folder stays while the folder does"


async def test_a_copy_moved_into_the_folder_after_the_press_stays(
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    content_store: ContentStore,
    library_store: LibraryStore,
    managed: Library,
    admin: Viewer,
    deleter: Deleter,
) -> None:
    """The file is one of those asked about, and this copy of it is not."""
    folder, ids = filed
    await press(folder, admin)
    shutil.copy2(managed.path / "harbor" / "clip00.mp4", managed.path / "harbor" / "again.mp4")
    await content_store.ingest(
        handed_over(managed.path / "harbor" / "again.mp4"),
        root_id=managed.root.id,
        rel_path="harbor/again.mp4",
        folder_id=folder.id,
    )

    await run(await claimed())

    assert _names(managed.path / "harbor") == {"again.mp4"}
    assert await deleter.gone_of(ids) == ids[1:]


async def test_a_folder_made_again_under_the_same_names_is_not_deleted(
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    managed: Library,
    admin: Viewer,
    job_queue: JobQueue,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sift stops part way; meanwhile the folder is deleted and made again with other files, which
    the task meets before any scan does."""
    folder, _ = filed
    said = await press(folder, admin)
    context = await claimed()
    monkeypatch.setattr(JobContext, "stopping", lambda _self: STOP_TO_HAND_BACK)
    with pytest.raises(JobCanceled):
        await run(context)
    monkeypatch.setattr(JobContext, "stopping", lambda _self: None)
    left = _names(managed.path / "harbor")
    assert len(left) == 5
    shutil.rmtree(managed.path / "harbor")
    (managed.path / "harbor").mkdir()
    for name in left:
        (managed.path / "harbor" / name).write_bytes(b"another film altogether")

    await run(await _again(context, job_queue))

    assert _names(managed.path / "harbor") == left
    assert {(managed.path / "harbor" / one).read_bytes() for one in left} == {
        b"another film altogether"
    }
    assert (await _row(job_queue, said.job_id)).note == (
        f"Deleted {PAGE_FILES} files from disk. 5 files changed on the disk since Sift last looked,"
        " and stayed."
    )


async def test_a_file_of_the_same_size_written_since_stays(
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    managed: Library,
    admin: Viewer,
) -> None:
    folder, _ = filed
    await press(folder, admin)
    written = managed.path / "harbor" / "clip04.mp4"
    os.utime(written, (1_000_000_000, 1_000_000_000))

    await run(await claimed())

    assert _names(managed.path / "harbor") == {"clip04.mp4"}


async def test_a_folder_sift_took_in_anew_is_another_folder(
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    add_file: Any,
    library_store: LibraryStore,
    managed: Library,
    admin: Viewer,
    deleter: Deleter,
    job_queue: JobQueue,
) -> None:
    folder, _ = filed
    said = await press(folder, admin)
    await deleter.remove_folder(folder.id, actor=admin)
    anew = await library_store.upsert_folder(managed.root.id, "harbor")
    assert anew is not None and anew.id != folder.id
    await add_file(managed, "harbor/clip00.mp4", folder_id=anew.id)

    await run(await claimed())

    assert _names(managed.path / "harbor") == {"clip00.mp4"}
    assert (await _row(job_queue, said.job_id)).note == "The folder is no longer in Sift."


async def test_a_cancel_part_way_through_a_page_leaves_no_file_half_deleted(
    press: Any,
    claimed: Any,
    filed: tuple[FolderRow, list[str]],
    managed: Library,
    admin: Viewer,
    temp_db: Database,
    access: Repository,
    job_queue: JobQueue,
    forgets: Any,
    content_store: ContentStore,
    library_store: LibraryStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pressed while files are going from the disk, before Sift has forgotten any of them."""
    at_one_moment(monkeypatch)
    folder, _ = filed
    said = await press(folder, admin)
    reached, go = threading.Event(), threading.Event()
    real = service._unlink

    def held(path: Path) -> None:
        if path.name == "clip09.mp4" or reached.is_set():
            reached.set()
            assert go.wait(HELD_SECONDS)
        real(path)

    # The files go in an order of their own, so any first one is as good.
    monkeypatch.setattr(service, "_unlink", held)
    pool = WorkerPool(
        job_queue,
        concurrency=1,
        capabilities=SystemCapabilities(
            content=content_store, library=library_store, workspaces=Workspaces(tmp_path / "work")
        ),
        poll_interval=0.01,
        heartbeat_interval=0.01,
        shutdown_grace=HELD_SECONDS,
    )
    await pool.start()
    try:
        await until(reached.is_set, "a file of the first page being deleted")
        [running] = pool._running.values()
        await job_queue.cancel(running.job.id)
        await until(lambda: running.stopping() == STOP_TO_CANCEL, "the task told of the cancel")
        # The pool has let go of the task once it is on no list of its own.
        await until(lambda: not pool._running, "the pool ending the task")
        go.set()
        row = await until(lambda: _noted(job_queue, said.job_id), "what the task had done")
    finally:
        go.set()
        await pool.stop()

    on_disk = _names(managed.path / "harbor")
    gone = FILES - len(on_disk)
    assert on_disk == await _listed(temp_db, "harbor"), "what is listed is what is there"
    assert 0 < gone < FILES
    assert await count_of(temp_db, RECORDED) == gone, "History has a line for each that went"
    assert row.state is JobState.CANCELED
    assert row.note == (
        f"Deleted {gone} files from disk. Stopped with {FILES - gone} files still to do."
    )
    lines = (await lines_for(temp_db, access, admin, {"row": row.payload}))["row"]
    assert text_of(lines.note) == row.note, "the row on Activity says it"
    actors: Any = SimpleNamespace(admin=admin)
    said_by_history = (await _line(temp_db, actors)).what
    assert said_by_history == f"You deleted {gone} files from the disk"
    assert forgets.told == []


async def _noted(queue: JobQueue, job_id: str | None) -> Job | None:
    row = await _row(queue, job_id)
    return row if row.note else None


async def test_the_row_counts_the_copies_of_a_file_the_folder_held_more_than_once(
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    managed: Library,
    admin: Viewer,
    job_queue: JobQueue,
    temp_db: Database,
    add_file: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder, _ = filed
    for name in ("twice.jpg", "thrice.jpg"):
        twin = await add_file(managed, f"harbor/{name}", "accepted.jpg", folder_id=folder.id)
    await temp_db.execute(*hidden_row("asset", twin.asset.id, admin.id))
    said = await press(folder, replace(admin, show_hidden=True))
    assert (said.files, said.copies) == (FILES + 1, FILES + 2)
    asked = await _row(job_queue, said.job_id)
    assert asked.payload["title"] == (
        f"Delete a folder and the {FILES + 2} copies of {FILES + 1} files inside"
    )
    for name in ("a.gif", "b.gif", "c.gif"):
        await add_file(managed, f"harbor/{name}", "accepted.gif", folder_id=folder.id)

    await run(await claimed())

    assert _names(managed.path / "harbor") == {"a.gif", "b.gif", "c.gif"}
    actors: Any = SimpleNamespace(admin=replace(admin, show_hidden=True))
    assert (await _line(temp_db, actors, reveal=True)).what == (
        f"You deleted {FILES + 2} copies of {FILES + 1} files from the disk"
    )
    row = await _row(job_queue, said.job_id)
    assert row.note == (
        f"Deleted {FILES + 2} copies of {FILES + 1} files from disk."
        " 3 copies of 1 file added to the folder since stayed."
    )
    assert (row.payload["copies"], row.payload["held_copies"]) == (FILES + 2, {admin.id: 2})


async def test_a_task_canceled_and_tried_again_deletes_the_rest_and_counts_them_all(
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    managed: Library,
    admin: Viewer,
    job_queue: JobQueue,
    add_file: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder, _ = filed
    said = await press(folder, admin)
    context = await claimed()
    monkeypatch.setattr(JobContext, "stopping", lambda _self: STOP_TO_CANCEL)
    await run(context)
    monkeypatch.setattr(JobContext, "stopping", lambda _self: None)
    await add_file(managed, "harbor/late.jpg", "accepted.jpg", folder_id=folder.id)

    await run(await _again(context, job_queue))

    assert _names(managed.path / "harbor") == {"late.jpg"}
    assert (await _row(job_queue, said.job_id)).note == (
        f"Deleted {FILES} files from disk. 1 file added to the folder since stayed."
    )


async def test_a_person_no_longer_an_admin_part_way_is_told_what_went_before_it_stopped(
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    managed: Library,
    admin: Viewer,
    job_queue: JobQueue,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sift stops after a page, and the person is a guest by the time the task goes on."""
    folder, _ = filed
    said = await press(folder, admin)
    context = await claimed()
    with monkeypatch.context() as patch:
        patch.setattr(JobContext, "stopping", lambda _self: STOP_TO_HAND_BACK)
        with pytest.raises(JobCanceled):
            await run(context)
    await temp_db.execute("UPDATE users SET role = 'guest' WHERE id = ?", (admin.id,))

    await run(await _again(context, job_queue))

    assert len(_names(managed.path / "harbor")) == FILES - PAGE_FILES, "the rest stayed"
    assert (await _row(job_queue, said.job_id)).note == (
        f"Deleted {PAGE_FILES} files from disk. The person who asked for this delete is no longer"
        " an admin, so Sift stopped the delete."
    )


@pytest.mark.parametrize("page", [1, 2])
async def test_a_stop_before_a_page_was_forgotten_loses_no_count(
    page: int,
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    content_store: ContentStore,
    managed: Library,
    admin: Viewer,
    job_queue: JobQueue,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The process ends with files off the disk and still listed: the next run forgets them."""
    folder, _ = filed
    said = await press(folder, admin)
    context = await claimed()
    real = content_store.derivatives_of
    seen = [0]

    async def ends(asset_ids: Any) -> Any:
        seen[0] += 1
        found = await real(asset_ids)
        if seen[0] == page:
            monkeypatch.setattr(content_store, "forget_locations", stopped)
        return found

    async def stopped(*_args: Any, **_options: Any) -> list[str]:
        raise OSError("the process ended")

    forget = content_store.forget_locations
    monkeypatch.setattr(content_store, "derivatives_of", ends)
    with pytest.raises(OSError, match="process ended"):
        await run(context)
    monkeypatch.setattr(content_store, "forget_locations", forget)
    monkeypatch.setattr(content_store, "derivatives_of", real)

    await run(await _again(context, job_queue))

    assert not (managed.path / "harbor").exists()
    assert (await _row(job_queue, said.job_id)).note == f"Deleted {FILES} files from disk."
    assert await count_of(temp_db, RECORDED) == FILES


async def test_a_stop_after_the_folder_went_still_says_what_was_deleted(
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    admin: Viewer,
    job_queue: JobQueue,
    forgets: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder, _ = filed
    said = await press(folder, admin)
    context = await claimed()

    async def ends(*_args: Any, **_options: Any) -> int:
        raise OSError("the process ended")

    with monkeypatch.context() as patch:
        patch.setattr(forgets, "forget_gone", ends)
        with pytest.raises(OSError, match="process ended"):
            await run(context)

    await run(await _again(context, job_queue))

    assert (await _row(job_queue, said.job_id)).note == f"Deleted {FILES} files from disk."
    assert forgets.told == [("folder", folder.id, [])]


async def test_a_press_that_finds_newer_files_is_a_task_of_its_own(
    press: Any,
    filed: tuple[FolderRow, list[str]],
    admin: Viewer,
    add_file: Any,
    managed: Library,
    claimed: Any,
) -> None:
    """The one waiting was not given the file, so it would leave it."""
    folder, _ = filed
    first = await press(folder, admin)
    await add_file(managed, "harbor/late.jpg", "accepted.jpg", folder_id=folder.id)

    second = await press(folder, admin)
    third = await press(folder, admin)

    assert first.job_id != second.job_id == third.job_id


async def test_a_press_for_what_is_left_starts_no_second_task(
    press: Any,
    claimed: Any,
    run: Any,
    content_store: ContentStore,
    library_store: LibraryStore,
    managed: Library,
    admin: Viewer,
    job_queue: JobQueue,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder, _ = await _filed(
        content_store, library_store, managed, PAGE_FILES + MOST_WHILE_WAITING + 1
    )
    said = await press(folder, admin)
    context = await claimed()
    again: list[Any] = []

    async def reported(_self: JobContext, _fraction: float, _note: str | None = None) -> None:
        if not again:
            again.append(await press(folder, admin))

    monkeypatch.setattr(JobContext, "report_progress", reported)
    await run(context)

    assert [one.job_id for one in again] == [said.job_id]
    assert again[0].files == MOST_WHILE_WAITING + 1
    assert await job_queue.claim("worker") is None


async def test_a_file_held_open_is_counted_beside_those_that_went(
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    admin: Viewer,
    managed: Library,
    job_queue: JobQueue,
    temp_db: Database,
    access: Repository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder, _ = filed
    said = await press(folder, admin)
    real = service._unlink

    def held(path: Path) -> None:
        if path.name == "clip03.mp4":
            raise OSError(errno.EBUSY, "in use", str(path))
        real(path)

    monkeypatch.setattr(service, "_unlink", held)
    context = await claimed()

    with pytest.raises(JobFailedPermanently) as failed:
        await run(context)

    assert str(failed.value) == "1 file failed. 1 file is open in another program and stayed."
    row = await _row(job_queue, said.job_id)
    assert row.note == (
        f"Deleted {FILES - 1} files from disk. 1 file is open in another program and stayed."
    )
    assert _names(managed.path / "harbor") == {"clip03.mp4"} == await _listed(temp_db, "harbor")
    lines = (await lines_for(temp_db, access, admin, {"row": row.payload}))["row"]
    assert (
        text_of(lines.error)
        == "clip03.mp4 failed. clip03.mp4 is open in another program and stayed."
    )

    monkeypatch.setattr(service, "_unlink", real)
    await run(await _again(context, job_queue))
    assert (await _row(job_queue, said.job_id)).note == f"Deleted {FILES} files from disk."


async def test_a_file_held_open_is_said_where_the_delete_is_stopped_as_well(
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    admin: Viewer,
    managed: Library,
    job_queue: JobQueue,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder, ids = filed
    said = await press(folder, admin)
    first = sorted(ids)[0]
    name = f"clip{ids.index(first):02}.mp4"
    real = service._unlink

    def held(path: Path) -> None:
        if path.name == name:
            raise OSError(errno.EBUSY, "in use", str(path))
        real(path)

    monkeypatch.setattr(service, "_unlink", held)
    monkeypatch.setattr(JobContext, "stopping", lambda _self: STOP_TO_CANCEL)

    await run(await claimed())

    assert (await _row(job_queue, said.job_id)).note == (
        f"Deleted {PAGE_FILES - 1} files from disk. 1 file is open in another program and stayed."
        " Stopped with 5 files still to do."
    )


async def test_a_drive_that_goes_away_part_way_loses_no_file_from_sift(
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    admin: Viewer,
    managed: Library,
    temp_db: Database,
    job_queue: JobQueue,
    library_store: LibraryStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every file on it reads as not there, which is not the same as deleted."""
    folder, _ = filed
    said = await press(folder, admin)
    context = await claimed()
    away = managed.path.with_name("unplugged")
    real = service._unlink
    alone = threading.Lock()

    def gone(path: Path) -> None:
        # One file at a time: Windows renames no folder while another thread reads inside it.
        with alone:
            if managed.path.exists() and len(_names(managed.path / "harbor")) <= 5:
                managed.path.rename(away)
            real(path)

    monkeypatch.setattr(service, "_unlink", gone)

    with pytest.raises(JobFailedPermanently):
        await run(context)

    assert _names(away / "harbor") == await _listed(temp_db, "harbor") != set()
    assert await library_store.get_folder(folder.id) is not None
    row = await _row(job_queue, said.job_id)
    assert row.note is not None and row.note.startswith(
        f"Deleted {FILES - len(_names(away / 'harbor'))} files from disk."
    )


async def test_a_person_without_the_right_is_refused_and_no_task_starts(
    press: Any,
    claimed: Any,
    filed: tuple[FolderRow, list[str]],
    guest: Viewer,
    managed: Library,
    access: Repository,
    job_queue: JobQueue,
    temp_db: Database,
) -> None:
    folder, _ = filed

    with pytest.raises(HTTPException) as unseen:
        await press(folder, guest)
    await temp_db.execute(
        "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
        " VALUES ('g', 'folder', ?, ?, 'share', 0)",
        (folder.id, guest.id),
    )
    with pytest.raises(HTTPException) as shared:
        await press(folder, guest)

    assert (unseen.value.status_code, unseen.value.detail) == (404, "Sift can't find that folder.")
    assert (shared.value.status_code, shared.value.detail) == (
        403,
        "Only an admin can delete a folder.",
    )
    assert await job_queue.claim("worker") is None
    assert len(_names(managed.path / "harbor")) == FILES


@pytest.mark.parametrize("over", [0, 1])
async def test_twenty_files_are_deleted_while_the_press_waits_and_one_more_is_a_task(
    over: int,
    press: Any,
    claimed: Any,
    content_store: ContentStore,
    library_store: LibraryStore,
    managed: Library,
    admin: Viewer,
    job_queue: JobQueue,
) -> None:
    count = MOST_WHILE_WAITING + over
    folder, _ = await _filed(content_store, library_store, managed, count)

    said = await press(folder, admin)

    if over:
        assert said.job_id is not None and (said.files, said.directories) == (count, 0)
        assert len(_names(managed.path / "harbor")) == count
        return
    assert said.model_dump() == {
        "files": count,
        "copies": count,
        "directories": 1,
        "left_behind": False,
        "job_id": None,
    }
    assert not (managed.path / "harbor").exists()
    assert await job_queue.claim("worker") is None


async def test_the_row_names_the_folder_once_it_is_gone(
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    admin: Viewer,
    job_queue: JobQueue,
    temp_db: Database,
    access: Repository,
) -> None:
    folder, _ = filed
    said = await press(folder, admin)

    await run(await claimed())

    row = await _row(job_queue, said.job_id)
    assert "harbor" not in str(row.payload), "a payload keeps ids and no name"
    lines = (await lines_for(temp_db, access, admin, {"row": row.payload}))["row"]
    assert text_of(lines.title) == f"Delete harbor and the {FILES} files inside"


async def test_a_folder_that_was_in_hidden_is_not_named_while_hidden_is_locked(
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    admin: Viewer,
    job_queue: JobQueue,
    temp_db: Database,
    access: Repository,
) -> None:
    from sift.testing.fixtures import hide

    folder, _ = filed
    await temp_db.execute("UPDATE users SET pin_hash = 'x' WHERE id = ?", (admin.id,))
    await hide(temp_db, "folder", folder.id, admin.id)
    unlocked = await access.load_viewer(admin.id, show_hidden=True)
    locked = await access.load_viewer(admin.id)
    assert unlocked is not None and locked is not None
    with pytest.raises(HTTPException):
        await press(folder, locked)
    said = await press(folder, unlocked)

    await run(await claimed())

    row = await _row(job_queue, said.job_id)
    told = {}
    for viewer in (locked, unlocked):
        lines = (await lines_for(temp_db, access, viewer, {"row": row.payload}))["row"]
        told[viewer.show_hidden] = text_of(lines.title)
    assert told == {
        False: "Delete a folder",
        True: f"Delete harbor and the {FILES} files inside",
    }


@pytest.fixture
def notes(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every note a task writes on its row, in order, each count written as soon as it moves and
    with the bar at the same number."""
    said: list[str] = []
    note_only, with_bar = JobContext.set_note, JobQueue.set_progress

    async def noted(self: JobContext, note: str) -> None:
        said.append(note)
        await note_only(self, note)

    async def moved(
        self: JobQueue, job_id: str, worker_id: str, fraction: float, *, note: str | None = None
    ) -> bool:
        if note is not None:
            gone, of = (int(one.replace(",", "")) for one in re.findall(r"[\d,]+", note))
            assert fraction == pytest.approx(gone / of)
            said.append(note)
        return await with_bar(self, job_id, worker_id, fraction, note=note)

    monkeypatch.setattr(JobContext, "set_note", noted)
    monkeypatch.setattr(JobQueue, "set_progress", moved)
    monkeypatch.setattr(job_context, "PROGRESS_INTERVAL_SECONDS", 0.0)
    return said


async def test_the_row_counts_the_files_that_went_while_the_folder_is_deleted(
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    admin: Viewer,
    notes: list[str],
) -> None:
    await press(filed[0], admin)

    await run(await claimed())

    assert notes == [
        f"Deleted {PAGE_FILES} of {FILES} files from disk.",
        f"Deleted {FILES} of {FILES} files from disk.",
        f"Deleted {FILES} files from disk.",
    ]


async def test_the_count_is_written_at_most_once_in_a_while(
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    admin: Viewer,
    notes: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(job_context, "PROGRESS_INTERVAL_SECONDS", 3_600.0)
    await press(filed[0], admin)

    await run(await claimed())

    assert notes == [
        f"Deleted {PAGE_FILES} of {FILES} files from disk.",
        # The last step is always written.
        f"Deleted {FILES} of {FILES} files from disk.",
        f"Deleted {FILES} files from disk.",
    ]


async def test_no_count_is_written_where_a_hidden_holds_a_file_of_the_folder(
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    admin: Viewer,
    temp_db: Database,
    notes: list[str],
) -> None:
    """The line while it runs is one for every reader, and would count what theirs leaves out."""
    await temp_db.execute(*hidden_row("asset", filed[1][0], admin.id))
    await press(filed[0], replace(admin, show_hidden=True))

    await run(await claimed())

    assert notes == [f"Deleted {FILES} files from disk."]
