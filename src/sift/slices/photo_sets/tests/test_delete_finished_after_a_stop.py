# SPDX-License-Identifier: AGPL-3.0-or-later
"""A delete a stop cut short, between the pages that let a set's pictures go, is finished at the
next start, as it was asked, with the one line it owed."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.config import get_settings
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.kernel.wiring import QUEUE, part_of_app
from sift.main import create_app
from sift.slices.photo_sets import SERVICE, deleting, service
from sift.slices.photo_sets.schema import initialize_photo_set_undo
from sift.slices.photo_sets.tests.conftest import (
    Shoot,
    db_path,
    edit_items,
    make_set,
    read,
    sign_in,
)
from sift.slices.photo_sets.tests.test_fill_task_reports import _two_stills
from sift.testing.fixtures import job_registries_kept

pytestmark = [pytest.mark.integration]


class _Stopped(Exception):
    """The process went away between two pages."""


def _cut_short(client: TestClient, monkeypatch: pytest.MonkeyPatch, set_id: str, user: str) -> None:
    """Delete the set as a person would, the process gone after its first write."""
    app = client.app
    assert isinstance(app, FastAPI)

    async def stopped(self: service.PhotoSetService, photo_set_id: str, pacer: object) -> None:
        del self, photo_set_id, pacer
        raise _Stopped

    async def delete() -> None:
        with pytest.raises(_Stopped):
            await part_of_app(app, SERVICE).delete(set_id, actor=Actor.user(user))

    with monkeypatch.context() as held:
        held.setattr(service.PhotoSetService, "_empty", stopped)
        client.portal.call(delete)  # type: ignore[union-attr]


def _deleted_lines(client: TestClient) -> list[dict[str, object]]:
    return read(
        db_path(client),
        "SELECT id, actor_id FROM workbench_decisions WHERE verb = 'deleted'",
    )


def test_a_delete_cut_short_is_finished_at_the_next_start_with_its_one_line(
    client: TestClient, shoot: Shoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = sign_in(client, "admin")
    set_id = make_set(client, "harbour")
    assert edit_items(client, set_id, shoot.pictures).status_code < 300

    _cut_short(client, monkeypatch, set_id, user)

    path = db_path(client)
    # As the stop leaves it: the set is there, and so is what its delete was asked as.
    assert read(path, "SELECT id FROM photo_sets") == [{"id": set_id}]
    assert read(path, "SELECT actor_id, recorded FROM photo_set_deleting") == [
        {"actor_id": user, "recorded": 1}
    ]
    assert _deleted_lines(client) == []
    app = client.app
    assert isinstance(app, FastAPI)

    async def start() -> bool:
        return await deleting.resume(part_of_app(app, SERVICE), part_of_app(app, QUEUE))

    assert client.portal.call(start) is True  # type: ignore[union-attr]
    (task,) = read(
        path, "SELECT requested_by FROM jobs WHERE type = ?", (deleting.FINISH_DELETING,)
    )
    assert task["requested_by"] == user, "whose delete it is, on its row and in History"

    until = time.monotonic() + 30
    while read(path, "SELECT id FROM photo_sets") and time.monotonic() < until:
        time.sleep(0.1)
    assert read(path, "SELECT id FROM photo_sets") == []
    assert read(path, "SELECT photo_set_id FROM photo_set_deleting") == []
    assert [one["actor_id"] for one in _deleted_lines(client)] == [user]
    # A start with nothing left writes nothing.
    assert client.portal.call(start) is False  # type: ignore[union-attr]


def test_a_delete_cut_short_is_finished_by_the_next_start_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    with job_registries_kept(), TestClient(create_app()) as first:
        user = sign_in(first, "admin")
        _, pictures = _two_stills(first, tmp_path)
        set_id = make_set(first, "harbour")
        assert edit_items(first, set_id, pictures).status_code < 300
        _cut_short(first, monkeypatch, set_id, user)
        path = db_path(first)
    assert read(path, "SELECT id FROM photo_sets") == [{"id": set_id}]

    # The same library, started again: nothing but the start hands the delete to its task.
    get_settings.cache_clear()
    with job_registries_kept(), TestClient(create_app()):
        until = time.monotonic() + 30
        while read(path, "SELECT id FROM photo_sets") and time.monotonic() < until:
            time.sleep(0.25)
        left = read(path, "SELECT id FROM photo_sets")
        lines = read(path, "SELECT actor_id FROM workbench_decisions WHERE verb = 'deleted'")
    get_settings.cache_clear()
    assert left == []
    assert [one["actor_id"] for one in lines] == [user]


def test_a_delete_that_ends_leaves_nothing_to_finish(client: TestClient, shoot: Shoot) -> None:
    sign_in(client, "admin")
    set_id = make_set(client, "pier")
    assert edit_items(client, set_id, shoot.pictures).status_code < 300

    assert client.delete(f"/api/photo-sets/{set_id}").status_code == 204

    assert read(db_path(client), "SELECT photo_set_id FROM photo_set_deleting") == []
    assert len(_deleted_lines(client)) == 1


async def test_the_deleting_step_comes_to_a_library_from_before_it(temp_db: Database) -> None:
    """Twice is once, and the filling tables beside it are untouched."""
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await connection.execute("DROP TABLE photo_set_deleting")
        for _ in range(2):
            await initialize_photo_set_undo(connection, 2)
    rows = await temp_db.fetch_all("SELECT name FROM sqlite_master", ())
    names = {str(row["name"]) for row in rows}
    assert {"photo_set_deleting", "photo_set_filling", "photo_set_chosen"} <= names
