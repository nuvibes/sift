# SPDX-License-Identifier: AGPL-3.0-or-later
"""Everything a wall matches, deleted: the large delete's own task, handed a kept selection in
place of ids, with the same checks, the same stop and the same words."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import AssetFilter, Repository, Viewer
from sift.kernel.content import ContentStore, LibraryStore
from sift.kernel.db import Database
from sift.kernel.jobs import (
    STOP_TO_HAND_BACK,
    JobCanceled,
    JobContext,
    JobFailedPermanently,
    JobQueue,
    SystemCapabilities,
)
from sift.kernel.jobs.workspaces import Workspaces
from sift.kernel.selections import Kept, SelectionAsked, Selections, every_file, store
from sift.kernel.selections.store import GONE
from sift.slices.delete import gone, task, whole_selection
from sift.slices.delete.service import Deleter
from sift.slices.delete.tests.conftest import PARTLY, Library
from sift.slices.delete.tests.test_api import (  # noqa: F401 (fixtures)
    AN_ASSET,
    app,
    client,
    library,
    sign_in,
)
from sift.slices.delete.tests.test_task import _many
from sift.slices.delete.unlinking import PAGE_FILES
from sift.testing.eventually import until_here

Add = Callable[..., Any]


@pytest.fixture
def selections(temp_db: Database, access: Repository, job_queue: JobQueue) -> Selections:
    made = Selections(temp_db, access, job_queue)

    async def lister(viewer: Viewer, _question: Mapping[str, Any]) -> Sequence[str]:
        return await every_file(access, viewer, AssetFilter())

    made.listed_by(lister)
    return made


@pytest.fixture
def capabilities(
    deleter: Deleter,
    content_store: ContentStore,
    library_store: LibraryStore,
    access: Repository,
    selections: Selections,
    tmp_path: Path,
) -> SystemCapabilities:
    gone.register_handlers(
        deleter=deleter,
        content=content_store,
        library=library_store,
        access=access,
        whole=lambda: selections,
    )
    return SystemCapabilities(
        content=content_store, library=library_store, workspaces=Workspaces(tmp_path / "work")
    )


async def _selected(selections: Selections, admin: Viewer, files: int) -> Kept:
    kept = await selections.make(admin, {}, wall="", files=files)
    assert kept.files == files
    return kept


async def _claimed(queue: JobQueue, capabilities: SystemCapabilities) -> JobContext:
    job = await queue.claim("worker")
    assert job is not None
    return JobContext(job=job, worker_id="worker", queue=queue, capabilities=capabilities)


async def test_every_file_of_the_selection_goes_but_the_unticked_one(
    selections: Selections,
    capabilities: SystemCapabilities,
    deleter: Deleter,
    access: Repository,
    job_queue: JobQueue,
    admin: Viewer,
    managed: Library,
    content_store: ContentStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(store, "PAGE_FILES", 2)
    monkeypatch.setattr(whole_selection, "HELD_A_READ", 2)
    ids = await _many(content_store, managed, 4)
    kept = await _selected(selections, admin, 4)
    asked = SelectionAsked(id=kept.id, except_ids=[ids[1]])

    reach = await whole_selection.reach_of_all(deleter, selections, asked, actor=admin)
    job_id = await whole_selection.start(job_queue, selections, asked, mode="disk", actor=admin)
    await task.delete_files(
        await _claimed(job_queue, capabilities),
        deleter=deleter,
        access=access,
        whole=lambda: selections,
    )

    job = await job_queue.get(job_id)
    assert (reach.inside_archives, reach.unwritable) == (0, 0)
    assert job is not None
    assert (job.payload["title"], job.note) == (
        "Delete 3 files from disk",
        "Deleted 3 files from disk.",
    )
    assert "asset_ids" not in job.payload
    assert await deleter.gone_of(ids) == [ids[0], ids[2], ids[3]]
    assert (managed.path / "many1.mp4").exists()


async def test_a_stop_hands_the_selection_back_and_never_its_files(
    selections: Selections,
    capabilities: SystemCapabilities,
    deleter: Deleter,
    access: Repository,
    job_queue: JobQueue,
    admin: Viewer,
    managed: Library,
    content_store: ContentStore,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    ids = await _many(content_store, managed, 40)
    kept = await _selected(selections, admin, 40)
    # Not where Sift saw it: it stays, and is counted once whatever the stretches.
    (managed.path / "many39.mp4").unlink()
    await whole_selection.start(
        job_queue, selections, SelectionAsked(id=kept.id), mode="disk", actor=admin
    )
    context = await _claimed(job_queue, capabilities)
    real = deleter.carry_out

    async def stopped(*args: Any, **options: Any) -> int:
        context.told_to_stop(STOP_TO_HAND_BACK)
        return await real(*args, **options)

    monkeypatch.setattr(deleter, "carry_out", stopped)
    with pytest.raises(JobCanceled):
        await task.delete_files(context, deleter=deleter, access=access, whole=lambda: selections)
    monkeypatch.setattr(deleter, "carry_out", real)

    half = await job_queue.get(context.job.id)
    assert half is not None and "asset_ids" not in half.payload
    # Named while the rest waits, and not by how this stretch ended, which the next one says anew.
    assert half.payload["title"] == "Delete 40 files from disk"
    assert set(half.payload["said"]) == {"title", "counting"}
    assert len(await deleter.gone_of(ids)) == half.payload["removed"] == PAGE_FILES - 1
    # The row alone carries what stayed, as the task's own folder may be cleared with the cache.
    elsewhere = replace(capabilities, workspaces=Workspaces(tmp_path / "elsewhere"))
    again = JobContext(job=half, worker_id="worker", queue=job_queue, capabilities=elsewhere)
    ended = await task.delete_files(again, deleter=deleter, access=access, whole=lambda: selections)
    assert ended == PARTLY

    done = await job_queue.get(context.job.id)
    assert done is not None and done.note is not None
    assert done.note.startswith("Deleted 39 files from disk. 1 file has moved or is gone.")
    assert await deleter.gone_of(ids) == ids[:39]


async def test_a_selection_that_is_gone_is_said_and_nothing_goes(
    selections: Selections,
    capabilities: SystemCapabilities,
    temp_db: Database,
    deleter: Deleter,
    access: Repository,
    job_queue: JobQueue,
    admin: Viewer,
    managed: Library,
    add_file: Add,
) -> None:
    file = (await add_file(managed, "clip.mp4")).asset.id
    kept = await _selected(selections, admin, 1)
    await whole_selection.start(
        job_queue, selections, SelectionAsked(id=kept.id), mode="sift", actor=admin
    )
    await temp_db.execute("DELETE FROM selections WHERE id = ?", (kept.id,))

    with pytest.raises(JobFailedPermanently, match=GONE):
        await task.delete_files(
            await _claimed(job_queue, capabilities),
            deleter=deleter,
            access=access,
            whole=lambda: selections,
        )
    assert await deleter.gone_of([file]) == []


def test_the_routes_take_a_selection_and_answer_with_its_task(
    client: TestClient,  # noqa: F811 (the fixture)
    library: Path,  # noqa: F811 (the fixture)
) -> None:
    sign_in(client, "admin")
    selected = client.post("/api/selections").json()
    asked = {"selection": {"id": selected["id"]}}

    checked = client.post("/api/assets/delete/check", json=asked)
    started = client.post("/api/assets/delete", json={**asked, "mode": "sift"})

    assert checked.json()["inside_archives"] == 0
    job_id = started.json()["job_id"]
    followed = {"job_id": job_id, "asset_ids": [AN_ASSET]}

    def ended() -> dict[str, Any] | None:
        said = client.post("/api/assets/delete/progress", json=followed).json()
        return dict(said) if said["state"] == "done" else None

    said = until_here(ended, "the delete ends")
    assert said["gone"] == [AN_ASSET]
    assert said["note"] == "Removed clip.mp4 from Sift. It stays on disk."
    assert (library / "clip.mp4").exists()
    task_said = client.get(f"/api/selections/{selected['id']}").json()["task"]
    assert task_said["title"] == "Remove clip.mp4 from Sift"


def test_a_delete_a_pause_holds_is_followed_as_paused(
    client: TestClient,  # noqa: F811 (the fixture)
    library: Path,  # noqa: F811 (the fixture)
) -> None:
    """Its row only waits while everything is paused, so the wall went on saying it was deleting."""
    sign_in(client, "admin")
    selected = client.post("/api/selections").json()
    asked = {"selection": {"id": selected["id"]}}
    assert client.post("/api/jobs/pause", json={}).json()["paused"]
    job_id = client.post("/api/assets/delete", json={**asked, "mode": "sift"}).json()["job_id"]

    def states() -> tuple[str, str]:
        one = client.post("/api/assets/delete/progress", json={"job_id": job_id}).json()
        whole = client.get(f"/api/selections/{selected['id']}", params={"task": job_id}).json()
        return one["state"], whole["task"]["state"]

    assert states() == ("paused", "paused")
    client.post("/api/jobs/resume-all")
    until_here(lambda: states() == ("done", "done") or None, "the delete ends")


def test_a_guest_deletes_no_selection(
    client: TestClient,  # noqa: F811 (the fixture)
) -> None:
    sign_in(client, "guest")
    asked = {"selection": {"id": AN_ASSET}}
    assert client.post("/api/assets/delete", json=asked).status_code == 403
    assert client.post("/api/assets/delete/check", json=asked).status_code == 403
