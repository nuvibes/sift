# SPDX-License-Identifier: AGPL-3.0-or-later
"""A large folder's delete is handed to a task: the press waits for none of its files."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest
from fastapi import HTTPException

import sift.main  # noqa: F401 (every store a file's end clears registers itself)
from sift.kernel.access import Repository, Role, Viewer
from sift.kernel.access.job_lines import lines_for
from sift.kernel.access.sentences_pieces import text_of
from sift.kernel.content import ContentStore, FolderRow, LibraryStore
from sift.kernel.db import Database
from sift.kernel.jobs import (
    STOP_TO_CANCEL,
    STOP_TO_HAND_BACK,
    STOP_TO_PAUSE,
    Ended,
    JobCanceled,
    JobContext,
    JobFailedPermanently,
    JobPaused,
    JobQueue,
    SystemCapabilities,
)
from sift.kernel.jobs.workspaces import Workspaces
from sift.slices.delete import folder_task, service
from sift.slices.delete.refusals import DeleteRefused
from sift.slices.delete.router import FolderDeleted, delete_folder
from sift.slices.delete.service import Deleter
from sift.slices.delete.tests.conftest import PARTLY, Library
from sift.slices.delete.tests.test_a_delete_in_pages import _filed
from sift.slices.delete.unlinking import PAGE_FILES
from sift.testing.fixtures import create_user, hide


class Forgets:
    """The saved filters' side: what it was told is gone."""

    def __init__(self) -> None:
        self.told: list[tuple[str, str, list[str]]] = []

    async def forget_gone(
        self, kind: Any, thing_id: str, *, name: Any, by: Any, also: Sequence[str] = ()
    ) -> int:
        self.told.append((kind, thing_id, list(also)))
        return 0


@pytest.fixture
async def admin(temp_db: Database) -> Viewer:
    return await create_user(temp_db, role=Role.ADMIN)


@pytest.fixture
def forgets() -> Forgets:
    return Forgets()


@pytest.fixture
def claimed(
    content_store: ContentStore,
    library_store: LibraryStore,
    deleter: Deleter,
    access: Repository,
    job_queue: JobQueue,
    forgets: Forgets,
    tmp_path: Path,
    clean_handlers: None,
) -> Callable[[], Any]:
    """The task waiting in the queue, claimed as a worker claims it."""
    folder_task.register(deleter=deleter, access=access, forgets=lambda: forgets)
    capabilities = SystemCapabilities(
        content=content_store, library=library_store, workspaces=Workspaces(tmp_path / "work")
    )

    async def claim() -> JobContext:
        job = await job_queue.claim("worker")
        assert job is not None and job.type == folder_task.DELETE_FOLDER
        return JobContext(job=job, worker_id="worker", queue=job_queue, capabilities=capabilities)

    return claim


@pytest.fixture
def press(
    deleter: Deleter, library_store: LibraryStore, job_queue: JobQueue, forgets: Forgets
) -> Callable[..., Any]:
    async def pressed(folder: FolderRow, viewer: Viewer) -> FolderDeleted:
        return await delete_folder(folder.id, deleter, forgets, library_store, job_queue, viewer)

    return pressed


@pytest.fixture
async def filed(
    content_store: ContentStore, library_store: LibraryStore, managed: Library
) -> tuple[FolderRow, list[str]]:
    """A folder of more files than one page, and than a press waits for."""
    return await _filed(content_store, library_store, managed, PAGE_FILES + 5)


async def _run(
    context: JobContext, deleter: Deleter, access: Repository, forgets: Forgets
) -> Ended | None:
    return await folder_task.delete_folder(
        context, deleter=deleter, access=access, forgets=lambda: forgets
    )


async def test_the_press_is_answered_with_a_task_that_deletes_the_folder(
    press: Any,
    claimed: Any,
    filed: tuple[FolderRow, list[str]],
    deleter: Deleter,
    access: Repository,
    forgets: Forgets,
    job_queue: JobQueue,
    managed: Library,
    admin: Viewer,
    temp_db: Database,
) -> None:
    folder, ids = filed

    said = await press(folder, admin)
    again = await press(folder, admin)

    assert said.job_id is not None and said.files == len(ids)
    assert again.job_id == said.job_id, "a second press on the same folder is the same task"
    assert await deleter.gone_of(ids) == [], "nothing went while the press waited"
    context = await claimed()
    before = (await lines_for(temp_db, access, admin, {"row": context.job.payload}))["row"]
    assert text_of(before.title) == f"Delete harbor and the {len(ids)} files inside"

    await _run(context, deleter, access, forgets)

    assert set(await deleter.gone_of(ids)) == set(ids)
    assert not (managed.path / "harbor").exists()
    assert forgets.told == [("folder", folder.id, [])]
    job = await job_queue.get(said.job_id)
    assert job is not None
    assert (job.note, job.progress) == (f"Deleted {len(ids)} files from disk.", 1.0)


async def test_a_small_folder_is_deleted_while_the_press_waits(
    press: Any,
    content_store: ContentStore,
    library_store: LibraryStore,
    managed: Library,
    admin: Viewer,
    claimed: Any,
    job_queue: JobQueue,
) -> None:
    folder, _ = await _filed(content_store, library_store, managed, 2)

    said = await press(folder, admin)

    assert (said.job_id, said.files, said.directories) == (None, 2, 1)
    assert await job_queue.claim("worker") is None


@pytest.mark.parametrize(
    ("why", "raises"),
    [(STOP_TO_HAND_BACK, JobCanceled), (STOP_TO_PAUSE, JobPaused), (STOP_TO_CANCEL, None)],
)
async def test_a_stop_keeps_what_went_and_the_next_run_does_the_rest(
    why: str,
    raises: type[Exception] | None,
    press: Any,
    claimed: Any,
    filed: tuple[FolderRow, list[str]],
    deleter: Deleter,
    access: Repository,
    forgets: Forgets,
    job_queue: JobQueue,
    managed: Library,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder, ids = filed
    said = await press(folder, admin)
    context = await claimed()
    monkeypatch.setattr(JobContext, "stopping", lambda _self: why)

    if raises is not None:
        with pytest.raises(raises):
            await _run(context, deleter, access, forgets)
    else:
        await _run(context, deleter, access, forgets)

    assert len(await deleter.gone_of(ids)) == PAGE_FILES
    assert (managed.path / "harbor").exists()
    assert forgets.told == [], "a filter that names the folder stays while the folder does"
    job = await job_queue.get(said.job_id)
    assert job is not None
    if raises is None:
        assert (
            job.note == f"Deleted {PAGE_FILES} files from disk. Stopped with 5 files still to do."
        )
        return
    assert "note" not in job.payload["said"], "the next run would show it as it goes on"
    monkeypatch.setattr(JobContext, "stopping", lambda _self: None)
    rest = JobContext(
        job=job, worker_id="worker", queue=job_queue, capabilities=context.capabilities
    )

    await _run(rest, deleter, access, forgets)

    ended = await job_queue.get(said.job_id)
    assert ended is not None and ended.note == f"Deleted {len(ids)} files from disk."
    assert not (managed.path / "harbor").exists()


async def test_a_file_in_a_locked_hidden_refuses_the_press_and_the_task(
    press: Any,
    claimed: Any,
    filed: tuple[FolderRow, list[str]],
    deleter: Deleter,
    access: Repository,
    forgets: Forgets,
    admin: Viewer,
    temp_db: Database,
) -> None:
    folder, ids = filed
    await temp_db.execute("UPDATE users SET pin_hash = 'x' WHERE id = ?", (admin.id,))
    await press(folder, admin)
    await hide(temp_db, "asset", ids[0], admin.id)

    with pytest.raises(HTTPException) as refused:
        await press(folder, admin)
    with pytest.raises(
        JobFailedPermanently,
        match=r"That folder contains hidden items\. Unlock Hidden to see what you're deleting, then try again\.",
    ):
        await _run(await claimed(), deleter, access, forgets)

    assert (
        "That folder contains hidden items. Unlock Hidden to see what you're deleting, then try again."
        in str(refused.value.detail)
    )
    assert await deleter.gone_of(ids) == []


async def test_a_file_held_open_leaves_the_row_partly_done_and_the_folder_stays(
    press: Any,
    claimed: Any,
    filed: tuple[FolderRow, list[str]],
    deleter: Deleter,
    access: Repository,
    forgets: Forgets,
    managed: Library,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder, ids = filed
    await press(folder, admin)
    real = service._unlink

    def held(path: Path) -> None:
        if path.name == "clip03.mp4":
            raise PermissionError(13, "in use", str(path))
        real(path)

    monkeypatch.setattr(service, "_unlink", held)

    context = await claimed()
    assert await _run(context, deleter, access, forgets) == PARTLY

    assert len(await deleter.gone_of(ids)) == len(ids) - 1
    assert [one.name for one in (managed.path / "harbor").iterdir()] == ["clip03.mp4"]


async def test_a_folder_with_something_else_in_it_stays_and_the_row_says_so(
    press: Any,
    claimed: Any,
    filed: tuple[FolderRow, list[str]],
    deleter: Deleter,
    access: Repository,
    forgets: Forgets,
    job_queue: JobQueue,
    managed: Library,
    admin: Viewer,
) -> None:
    folder, _ = filed
    (managed.path / "harbor" / "notes.txt").write_text("kept", encoding="utf-8")
    said = await press(folder, admin)

    await _run(await claimed(), deleter, access, forgets)

    job = await job_queue.get(said.job_id)
    assert job is not None and job.note is not None
    assert job.note.endswith("because it contains files Sift doesn't support.")


@pytest.mark.parametrize("gone", ["folder", "admin"])
async def test_a_folder_or_an_admin_no_longer_there_ends_the_task_with_a_note(
    gone: str,
    press: Any,
    claimed: Any,
    filed: tuple[FolderRow, list[str]],
    deleter: Deleter,
    access: Repository,
    forgets: Forgets,
    job_queue: JobQueue,
    admin: Viewer,
    temp_db: Database,
) -> None:
    folder, ids = filed
    said = await press(folder, admin)
    if gone == "folder":
        await deleter.remove_folder(folder.id, actor=admin)
    else:
        await temp_db.execute("UPDATE users SET role = 'guest' WHERE id = ?", (admin.id,))

    await _run(await claimed(), deleter, access, forgets)

    job = await job_queue.get(said.job_id)
    assert job is not None and job.note is not None
    if gone == "folder":
        assert job.note == "That folder isn't in Sift anymore."
    else:
        assert (
            "The person who started this isn't an admin anymore, so Sift stopped deleting."
            in job.note
        )
        assert await deleter.gone_of(ids) == []


async def test_a_library_folder_is_refused_before_any_task(
    deleter: Deleter, managed: Library, library_store: LibraryStore, admin: Viewer
) -> None:
    [top] = [
        one
        for one in await library_store.folders_in_subtree(managed.root.id, "")
        if one.parent_id is None
    ]

    with pytest.raises(DeleteRefused, match="library folders"):
        await deleter.files_in_folder(top.id, actor=admin)
