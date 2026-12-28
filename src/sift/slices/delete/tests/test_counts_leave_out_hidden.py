# SPDX-License-Identifier: AGPL-3.0-or-later
"""While Hidden is locked, a delete's row on Activity counts no file that was in the reader's Hidden,
and says no number where every file of it was. It counts them all once Hidden is open."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import Repository, Role, Viewer
from sift.kernel.access.job_lines import RowLines, held_among, lines_for
from sift.kernel.access.sentences_pieces import text_of
from sift.kernel.content import ContentStore, LibraryStore
from sift.kernel.db import Database
from sift.kernel.jobs import (
    STOP_TO_HAND_BACK,
    JobCanceled,
    JobContext,
    JobQueue,
    SystemCapabilities,
)
from sift.kernel.jobs.workspaces import Workspaces
from sift.kernel.tidy import CLEAR_GONE
from sift.slices.delete import gone, task
from sift.slices.delete.service import Deleter
from sift.slices.delete.tests import test_activity_line as activity
from sift.slices.delete.tests.conftest import Library
from sift.slices.delete.tests.test_api import AN_ASSET, AN_ASSET_INSIDE, _seed_a_subtree, sign_in
from sift.slices.delete.tests.test_gone import _deleted as _deleted_by_hand
from sift.slices.delete.tests.test_task import _many
from sift.testing.auth import TEST_PIN, give_pin
from sift.testing.fixtures import create_user
from sift.testing.library import hidden_row, hide_for

app, client, library = activity.app, activity.client, activity.library

pytestmark = [pytest.mark.anyio, pytest.mark.integration]

PIN = "UPDATE users SET pin_hash = 'x' WHERE id = ?"


def _deleted(client: TestClient, library: Path, *hidden: str) -> None:
    """Two files deleted with Hidden open, `hidden` of them in it."""
    user = sign_in(client, "admin")
    _seed_a_subtree(client, library)
    path = client.app.state.database.path  # type: ignore[attr-defined]
    for one in hidden:
        hide_for(path, "asset", one, user)
    give_pin(path, user)
    assert client.post("/api/vault/unlock", json={"pin": TEST_PIN}).status_code < 300
    both = {"asset_ids": [AN_ASSET, AN_ASSET_INSIDE], "mode": "disk"}
    assert client.post("/api/assets/delete", json=both).json()["changed"] == 2


def _said(client: TestClient) -> tuple[str, str | None, str | None]:
    (row,) = activity._listed(client)
    for part, whole in (("title", row["name"]), ("note", row["note"]), ("reason", row["reason"])):
        pieces = "".join(one["text"] for one in row["names"][part])
        assert pieces == (whole or "") or part == "title", "a line's pieces and its words agree"
    return row["name"], row["note"], row["reason"]


def test_one_of_two_files_in_hidden_is_left_out_of_the_count_while_it_is_locked(
    client: TestClient, library: Path
) -> None:
    _deleted(client, library, AN_ASSET_INSIDE)
    assert _said(client)[:2] == ("Delete 2 files from disk", "Deleted 2 files from disk.")
    assert client.post("/api/vault/lock").status_code < 300
    assert _said(client)[:2] == ("Delete 1 file from disk", "Deleted 1 file from disk.")


def test_a_delete_of_nothing_else_says_no_number_while_hidden_is_locked(
    client: TestClient, library: Path
) -> None:
    _deleted(client, library, AN_ASSET, AN_ASSET_INSIDE)
    assert client.post("/api/vault/lock").status_code < 300
    assert _said(client) == ("Deleting files", None, None)


def test_a_delete_of_nothing_hidden_is_counted_whole(client: TestClient, library: Path) -> None:
    _deleted(client, library)
    assert client.post("/api/vault/lock").status_code < 300
    assert _said(client)[:2] == ("Delete 2 files from disk", "Deleted 2 files from disk.")


async def _read(
    database: Database, access: Repository, viewer: Viewer, payload: object
) -> tuple[str, str, str]:
    assert isinstance(payload, dict)
    row: RowLines = (await lines_for(database, access, viewer, {"row": payload}))["row"]
    return text_of(row.title), text_of(row.note), text_of(row.error)


@pytest.fixture
async def admin(temp_db: Database, access: Repository) -> Viewer:
    one = await create_user(temp_db, role=Role.ADMIN)
    await temp_db.execute(PIN, (one.id,))
    return one


@pytest.fixture
def capabilities(
    deleter: Deleter,
    content_store: ContentStore,
    library_store: LibraryStore,
    access: Repository,
    tmp_path: Path,
    clean_handlers: None,
) -> SystemCapabilities:
    gone.register_handlers(
        deleter=deleter, content=content_store, library=library_store, access=access
    )
    return SystemCapabilities(
        content=content_store, library=library_store, workspaces=Workspaces(tmp_path / "work")
    )


async def _claimed(queue: JobQueue, capabilities: SystemCapabilities) -> JobContext:
    job = await queue.claim("worker")
    assert job is not None
    return JobContext(job=job, worker_id="worker", queue=queue, capabilities=capabilities)


async def test_a_large_delete_counts_for_each_admin_what_their_own_hidden_did_not_hold(
    deleter: Deleter,
    access: Repository,
    job_queue: JobQueue,
    capabilities: SystemCapabilities,
    managed: Library,
    content_store: ContentStore,
    temp_db: Database,
    admin: Viewer,
) -> None:
    """While it waits, once it has run, and across a stop between two of its pages."""
    other = await create_user(temp_db, role=Role.ADMIN)
    ids = await _many(content_store, managed, 4)
    for one in ids[:2]:
        await temp_db.execute(*hidden_row("asset", one, admin.id))
    for one in ids[1:3]:
        (place,) = await content_store.locations(one)
        (managed.path / place.filename).rename(managed.path / ("elsewhere" + place.filename))
    await task.start(job_queue, ids, mode="disk", actor=admin, held=await deleter.held_among(ids))
    context = await _claimed(job_queue, capabilities)
    assert (await _read(temp_db, access, admin, context.payload))[0] == "Delete 2 files from disk"
    assert (await _read(temp_db, access, other, context.payload))[0] == "Delete 4 files from disk"

    with pytest.raises(Exception, match="have moved"):
        await task.delete_files(context, deleter=deleter, access=access)

    ended = await job_queue.get(context.job.id)
    assert ended is not None
    moved = " have moved or are gone. If a file was moved, the next scan finds them."
    assert await _read(temp_db, access, other, ended.payload) == (
        "Delete 4 files from disk",
        "Deleted 2 files from disk. 2" + moved,
        "Deleted 2 files from disk. 2" + moved,
    )
    one = "1 file has moved or is gone. If a file was moved, the next scan finds it."
    assert await _read(temp_db, access, admin, ended.payload) == (
        "Delete 2 files from disk",
        "Deleted 1 file from disk. " + one,
        "Deleted 1 file from disk. " + one,
    )
    opened = await _read(temp_db, access, replace(admin, show_hidden=True), ended.payload)
    assert opened == await _read(temp_db, access, other, ended.payload)


async def test_a_delete_handed_back_at_a_stop_keeps_what_its_first_stretch_counted(
    deleter: Deleter,
    access: Repository,
    job_queue: JobQueue,
    capabilities: SystemCapabilities,
    managed: Library,
    content_store: ContentStore,
    temp_db: Database,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ids = await _many(content_store, managed, 3)
    await temp_db.execute(*hidden_row("asset", ids[0], admin.id))
    monkeypatch.setattr("sift.slices.delete.service.PAGE_FILES", 1)
    await task.start(job_queue, ids, mode="disk", actor=admin)
    first = await _claimed(job_queue, capabilities)
    monkeypatch.setattr(JobContext, "stopping", lambda self: STOP_TO_HAND_BACK)
    with pytest.raises(JobCanceled):
        await task.delete_files(first, deleter=deleter, access=access)
    monkeypatch.undo()

    waiting = await job_queue.get(first.job.id)
    assert waiting is not None and waiting.payload["held"] == {"went": {admin.id: 1}}
    second = replace(first, job=replace(first.job, payload=waiting.payload))
    kept: dict[str, Any] = {}

    async def keep(self: JobContext, added: dict[str, Any]) -> None:
        kept.update(added)

    async def note(self: JobContext, said: str) -> None: ...

    monkeypatch.setattr(JobContext, "keep", keep)
    monkeypatch.setattr(JobContext, "set_note", note)
    monkeypatch.setattr(JobContext, "report_progress", lambda self, done, note=None: _nothing())
    monkeypatch.setattr(JobContext, "stopping", lambda self: None)
    await task.delete_files(second, deleter=deleter, access=access)
    assert (await _read(temp_db, access, admin, kept))[:2] == (
        "Delete 2 files from disk",
        "Deleted 2 files from disk.",
    )


async def _nothing() -> None: ...


async def test_entries_cleared_for_files_gone_from_disk_are_counted_the_same_way(
    deleter: Deleter,
    content_store: ContentStore,
    library_store: LibraryStore,
    access: Repository,
    job_queue: JobQueue,
    capabilities: SystemCapabilities,
    managed: Library,
    temp_db: Database,
    admin: Viewer,
) -> None:
    ids = await _many(content_store, managed, 4)
    for one in ids[:3]:
        (place,) = await content_store.locations(one)
        await _deleted_by_hand(content_store, managed, place.rel_path, one)
    for one in ids[:2]:
        await temp_db.execute(*hidden_row("asset", one, admin.id))
    await job_queue.enqueue(CLEAR_GONE, {}, requested_by=admin.id)
    context = await _claimed(job_queue, capabilities)
    await gone.clear_gone(
        context, deleter=deleter, content=content_store, library=library_store, access=access
    )
    ended = await job_queue.get(context.job.id)
    assert ended is not None and ended.note == "Deleted 3 entries."
    assert (await _read(temp_db, access, admin, ended.payload))[1] == "Deleted 1 entry."
    opened = replace(admin, show_hidden=True)
    assert (await _read(temp_db, access, opened, ended.payload))[1] == "Deleted 3 entries."


async def test_a_file_that_may_have_been_hidden_counts_for_no_one_with_a_pin(
    temp_db: Database, admin: Viewer
) -> None:
    await create_user(temp_db, role=Role.ADMIN)
    await temp_db.execute(
        "INSERT INTO gone_from_hidden (user_id, kind, thing_id, known, held)"
        " SELECT id, 'asset', 'before', 0, pin_hash IS NOT NULL FROM users"
    )
    assert await held_among(temp_db, ["before", "never hidden"]) == {admin.id: 1}
    assert await held_among(temp_db, []) == {}
