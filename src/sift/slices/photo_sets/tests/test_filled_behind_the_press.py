# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Photo Set created from a large folder: the press answers at once and a task fills it, a stop
part way is taken up at the next start, and Undo takes the press back whole at any moment."""

from __future__ import annotations

import time
from pathlib import Path
from typing import cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.access.job_lines import plain
from sift.kernel.access.viewer import Role, Viewer
from sift.kernel.db import Database
from sift.kernel.jobs import registered_job_names
from sift.kernel.wiring import QUEUE, part_of_app
from sift.slices.photo_sets import SERVICE, by_hand, filling
from sift.slices.photo_sets.models import PhotoSetFilling
from sift.slices.photo_sets.router import _filling_of
from sift.slices.photo_sets.schema import initialize_photo_set_undo
from sift.slices.photo_sets.tests.conftest import (
    Shoot,
    db_path,
    read,
    sign_in,
    write,
)

pytestmark = [pytest.mark.integration]

ROUTE = "/api/photo-sets/from-folders"


def _held_back(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every folder goes to the task, and the task is never handed it: the set as the press
    leaves it, for as long as the test looks."""
    monkeypatch.setattr(by_hand, "IN_THE_PRESS", 0)

    async def no_task(self: filling.Filling, queue: object, *, by: str | None) -> None:
        del self, queue, by

    monkeypatch.setattr(filling.Filling, "start", no_task)


def _items(path: Path, set_id: str) -> list[str]:
    rows = read(
        path,
        "SELECT asset_id FROM photo_set_items WHERE photo_set_id = ? ORDER BY position",
        (set_id,),
    )
    return [str(row["asset_id"]) for row in rows]


def _filled(path: Path, set_id: str, *, within: float = 30.0) -> None:
    """Wait for the task to put the last picture in."""
    until = time.monotonic() + within
    while time.monotonic() < until:
        left = read(
            path,
            "SELECT 1 FROM photo_set_filling WHERE photo_set_id = ? AND done < total",
            (set_id,),
        )
        if not left:
            return
        time.sleep(0.1)
    raise AssertionError("the set was never filled")


def _fill_jobs(path: Path) -> int:
    return len(read(path, "SELECT id FROM jobs WHERE type = ?", (filling.FILL,)))


def test_the_press_answers_before_the_set_is_filled(
    client: TestClient, shoot: Shoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    _held_back(monkeypatch)
    sign_in(client, "admin")

    body = client.post(ROUTE, json={"folder_ids": [shoot.folder]}).json()

    [made] = body["created"]
    assert (made["pictures"], made["filling"]) == (2, True)
    assert _items(db_path(client), made["id"]) == []
    # The set never reads as finished while it is not.
    shown = client.get(f"/api/photo-sets/{made['id']}").json()
    assert shown["filling"] == {"done": 0, "of": 2}
    wall = client.get("/api/photo-sets").json()["items"]
    assert [one["filling"] for one in wall] == [{"done": 0, "of": 2}]


async def test_a_guest_is_not_told_how_far_a_set_has_filled() -> None:
    class Halfway:
        async def of(self, photo_set_ids: list[str]) -> dict[str, tuple[int, int]]:
            return dict.fromkeys(photo_set_ids, (1, 2))

    halfway = cast(filling.Filling, Halfway())

    admin = await _filling_of(halfway, Viewer(id="a", role=Role.ADMIN), ["s"])
    guest = await _filling_of(halfway, Viewer(id="g", role=Role.GUEST), ["s"])

    assert admin == {"s": PhotoSetFilling(done=1, of=2)}
    assert guest == {}


def test_a_small_folder_is_filled_by_the_press_and_starts_no_task(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client, "admin")

    made = client.post(ROUTE, json={"folder_ids": [shoot.folder]}).json()["created"][0]

    assert (made["pictures"], made["filling"]) == (2, False)
    assert _items(db_path(client), made["id"]) == shoot.pictures
    assert _fill_jobs(db_path(client)) == 0
    assert client.get(f"/api/photo-sets/{made['id']}").json()["filling"] is None


def test_the_task_fills_the_set_in_order_and_undo_after_it_is_not_refused(
    client: TestClient, shoot: Shoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(by_hand, "IN_THE_PRESS", 0)
    sign_in(client, "admin")
    pressed = client.post(ROUTE, json={"folder_ids": [shoot.folder]}).json()
    set_id = pressed["created"][0]["id"]

    _filled(db_path(client), set_id)

    assert _items(db_path(client), set_id) == shoot.pictures
    events = client.get(f"/api/photo-sets/{set_id}/history").json()["items"]
    assert [one["what"] for one in events[1:]] == ["You added 2 files to shoot"]
    # The task's act is the press's own, though the receipt was written before it.
    undone = client.post(f"/api/workbench/decisions/{pressed['receipt']}/undo").json()
    assert (undone["put_back"], undone["of"]) == (1, 1)
    assert read(db_path(client), "SELECT id FROM photo_sets") == []


def test_undo_part_way_leaves_no_set_no_filling_and_no_line_but_its_own(
    client: TestClient, shoot: Shoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    _held_back(monkeypatch)
    sign_in(client, "admin")
    pressed = client.post(ROUTE, json={"folder_ids": [shoot.folder]}).json()

    undone = client.post(f"/api/workbench/decisions/{pressed['receipt']}/undo").json()

    assert (undone["put_back"], undone["of"]) == (1, 1)
    path = db_path(client)
    assert read(path, "SELECT id FROM photo_sets") == []
    assert read(path, "SELECT photo_set_id FROM photo_set_filling") == []
    assert read(path, "SELECT photo_set_id FROM photo_set_chosen") == []
    # The receipt, drawn as undone, says it: nothing beside it says a set was deleted.
    assert read(path, "SELECT id FROM workbench_decisions WHERE verb = 'deleted'") == []


def test_a_stop_part_way_is_taken_up_at_the_next_start(
    client: TestClient, shoot: Shoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = sign_in(client, "admin")
    path = db_path(client)
    with monkeypatch.context() as held:
        _held_back(held)
        made = client.post(ROUTE, json={"folder_ids": [shoot.folder]}).json()["created"][0]
    # As a stop after the first page leaves it: that page in, the count moved on with it.
    write(
        path,
        [
            (
                "INSERT INTO photo_set_items (photo_set_id, asset_id, position, added_at)"
                " VALUES (?, ?, 0, 0)",
                (made["id"], shoot.first),
            ),
            ("UPDATE photo_set_filling SET done = 1 WHERE photo_set_id = ?", (made["id"],)),
        ],
    )
    app = client.app
    assert isinstance(app, FastAPI)

    # What a start does with the rows nobody's task holds.
    async def start() -> None:
        await part_of_app(app, filling.FILLING).resume(part_of_app(app, QUEUE))

    client.portal.call(start)  # type: ignore[union-attr]
    asked = read(path, "SELECT requested_by FROM jobs WHERE type = ? ORDER BY id", (filling.FILL,))
    assert asked[-1]["requested_by"] == user, "whose set it is"

    _filled(path, made["id"])
    assert _items(path, made["id"]) == shoot.pictures
    assert read(path, "SELECT photo_set_id FROM photo_set_chosen") == []


def test_the_task_is_named_in_the_screens_words(client: TestClient) -> None:
    del client  # registered as the app is built
    assert registered_job_names()[filling.FILL] == "Creating Photo Sets"
    assert plain(filling.note_of([], 0)) == "This task is up to date."
    assert plain(filling.note_of(["a"], 1500)) == "Added 1,500 pictures to 1 Photo Set."
    assert plain(filling.note_of(["a", "b", "c"], 1)) == "Added 1 picture to 3 Photo Sets."


async def test_the_filling_step_comes_to_a_library_from_before_it(temp_db: Database) -> None:
    """Twice is once, and Undo's two tables are untouched."""
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await connection.execute("DROP TABLE photo_set_chosen")
        await connection.execute("DROP TABLE photo_set_filling")
        for _ in range(2):
            await initialize_photo_set_undo(connection, 1)
    rows = await temp_db.fetch_all("SELECT name FROM sqlite_master", ())
    names = {str(row["name"]) for row in rows}
    assert {"photo_set_filling", "photo_set_chosen", "ix_photo_set_filling_left"} <= names
    assert {"photo_set_before", "photo_set_places"} <= names


def test_a_set_not_filled_before_the_step_has_its_pages_under_its_press(
    client: TestClient, shoot: Shoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A library from before a filling row kept its press, with a set no page had reached yet."""
    sign_in(client, "admin")
    path = db_path(client)
    with monkeypatch.context() as held:
        _held_back(held)
        pressed = client.post(ROUTE, json={"folder_ids": [shoot.folder]}).json()
    set_id = pressed["created"][0]["id"]
    write(path, [("ALTER TABLE photo_set_filling DROP COLUMN receipt_id", ())])
    app = client.app
    assert isinstance(app, FastAPI)
    sets = part_of_app(app, SERVICE)

    async def step() -> None:
        async with sets.database.write() as connection:
            await initialize_photo_set_undo(connection, 3)

    async def start() -> None:
        await part_of_app(app, filling.FILLING).resume(part_of_app(app, QUEUE))

    client.portal.call(step)  # type: ignore[union-attr]
    assert read(path, "SELECT act_id, receipt_id FROM photo_set_filling") == [
        {"act_id": None, "receipt_id": pressed["receipt"]}
    ]
    client.portal.call(start)  # type: ignore[union-attr]

    _filled(path, set_id)
    assert _items(path, set_id) == shoot.pictures
    items = client.get("/api/ledger", params={"limit": 20}).json()["items"]
    assert [one["id"] for one in items] == [pressed["receipt"]]
