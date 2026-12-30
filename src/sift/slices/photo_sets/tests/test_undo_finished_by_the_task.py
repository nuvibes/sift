# SPDX-License-Identifier: AGPL-3.0-or-later
"""An Undo of more pictures than its press lets go of: the sets are off the walls when it answers,
and the task 'Deleting Photo Sets' finishes them, one begun meanwhile and one that failed too."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from typing import Any, ClassVar, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.jobs import STOP_TO_HAND_BACK, JobContext
from sift.kernel.ledger import Actor
from sift.kernel.wiring import part_of_app
from sift.slices.photo_sets import SERVICE, by_hand, deleting, service
from sift.slices.photo_sets.tests.conftest import (
    Shoot,
    db_path,
    edit_items,
    make_set,
    read,
    set_ids,
    sign_in,
)

pytestmark = [pytest.mark.integration]

ROUTE = "/api/photo-sets/from-folders"


class _Context:
    """The parts of a job's context the task speaks to, kept as it says them."""

    payload: ClassVar[dict[str, Any]] = {}

    def __init__(self, *, stop: str | None = None) -> None:
        self.stop = stop
        self.units: list[int] = []
        self.progress: list[float] = []
        self.note: str | None = None
        self.said: dict[str, Any] = {}

    async def keep(self, more: dict[str, Any]) -> None:
        self.said = more

    async def set_units(self, units: int) -> None:
        self.units.append(units)

    async def report_progress(self, fraction: float) -> None:
        self.progress.append(fraction)

    def stopping(self) -> str | None:
        return self.stop

    async def carry_forward(self, payload: dict[str, Any]) -> None:
        del payload
        raise _HandedBack

    async def set_note(self, note: str) -> None:
        self.note = note


class _HandedBack(Exception):
    pass


def _call(client: TestClient, act: Callable[[service.PhotoSetService], Awaitable[None]]) -> None:
    app = client.app
    assert isinstance(app, FastAPI)
    client.portal.call(act, part_of_app(app, SERVICE))  # type: ignore[union-attr]


def _run(client: TestClient, context: _Context) -> None:
    async def run(sets: service.PhotoSetService) -> None:
        await deleting.run(cast(JobContext, context), sets)

    _call(client, run)


def _all_to_the_task(monkeypatch: pytest.MonkeyPatch, *, started: list[str | None]) -> None:
    """No press deletes a set itself, and the task is only noted, never started."""

    async def noted(queue: object, *, by: str | None) -> None:
        del queue
        started.append(by)

    monkeypatch.setattr(by_hand, "UNDO_PHOTOS_IN_THE_PRESS", 0)
    monkeypatch.setattr(deleting, "start", noted)


def _undone(client: TestClient, pressed: dict[str, Any]) -> dict[str, Any]:
    answer = client.post(f"/api/workbench/decisions/{pressed['receipt']}/undo")
    assert answer.status_code == 200, answer.text
    return cast(dict[str, Any], answer.json())


def _tables(client: TestClient) -> tuple[int, int]:
    path = db_path(client)
    return (
        len(read(path, "SELECT id FROM photo_sets")),
        len(read(path, "SELECT photo_set_id FROM photo_set_deleting")),
    )


def test_an_undo_past_the_press_answers_with_its_set_off_the_walls(
    client: TestClient, shoot: Shoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[str | None] = []
    _all_to_the_task(monkeypatch, started=started)
    me = sign_in(client, "admin")
    kept = make_set(client, "kept by hand")
    assert edit_items(client, kept, [shoot.first]).status_code < 300
    pressed = client.post(ROUTE, json={"folder_ids": [shoot.folder]}).json()
    gone = pressed["created"][0]["id"]
    assert client.put(f"/api/photo-sets/{kept}", json={"name": "still here"}).status_code == 200

    undone = _undone(client, pressed)

    assert (undone["put_back"], undone["of"], undone["said"]) == (1, 1, None)
    assert started == [me]
    # Still in the table with its pictures, and shown nowhere.
    assert _tables(client) == (2, 1)
    wall = client.get("/api/photo-sets").json()
    assert ([one["id"] for one in wall["items"]], wall["total"]) == ([kept], 1)
    assert client.get("/api/photo-sets", params={"asset": shoot.second}).json()["items"] == []
    made = client.get("/api/photo-sets/facets", params={"facet": "created"}).json()["values"]
    assert sum(one["count"] for one in made) == 1
    for answer in (
        client.get(f"/api/photo-sets/{gone}"),
        client.get(f"/api/photo-sets/{gone}/history"),
        client.put(f"/api/photo-sets/{gone}", json={"name": "back"}),
        edit_items(client, gone, [shoot.first]),
        client.delete(f"/api/photo-sets/{gone}"),
    ):
        assert answer.status_code == 404, answer.text

    # The folder is free at once: creating a set from it again is not refused as already one.
    again = client.post(ROUTE, json={"folder_ids": [shoot.folder]}).json()
    assert [one["name"] for one in again["created"]] == ["shoot"]

    context = _Context()
    _run(client, context)

    assert set(set_ids(client)) == {kept, again["created"][0]["id"]}
    assert _tables(client) == (2, 0)
    assert context.units == [2]
    assert context.progress == [0.99]
    assert context.note == "Finished deleting 1 Photo Set."
    # The row names the one set to a reader who may be shown it: its id is kept, never its name.
    assert context.said == {
        "said": {"note": ["Finished deleting ", ["photo_set", gone, "1 Photo Set"], "."]}
    }
    # The receipt, drawn as undone, says it; and the pictures are files, and stay.
    lines = "SELECT id FROM workbench_decisions WHERE verb = 'deleted'"
    assert read(db_path(client), lines) == []
    assert len(read(db_path(client), "SELECT id FROM assets")) == 3


def test_the_task_itself_finishes_an_undo(
    client: TestClient, shoot: Shoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(by_hand, "UNDO_SETS_IN_THE_PRESS", 0)
    sign_in(client, "admin")
    pressed = client.post(ROUTE, json={"folder_ids": [shoot.folder]}).json()

    assert _undone(client, pressed)["put_back"] == 1

    until = time.monotonic() + 30
    while _tables(client) != (0, 0) and time.monotonic() < until:
        time.sleep(0.1)
    assert _tables(client) == (0, 0)
    jobs = read(db_path(client), "SELECT id FROM jobs WHERE type = ?", (deleting.FINISH_DELETING,))
    assert len(jobs) == 1


def test_a_small_undo_is_whole_when_it_answers_and_starts_no_task(
    client: TestClient, shoot: Shoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[str | None] = []
    _all_to_the_task(monkeypatch, started=started)
    monkeypatch.setattr(by_hand, "UNDO_PHOTOS_IN_THE_PRESS", len(shoot.pictures))
    sign_in(client, "admin")
    pressed = client.post(ROUTE, json={"folder_ids": [shoot.folder]}).json()

    assert _undone(client, pressed)["put_back"] == 1

    assert _tables(client) == (0, 0)
    assert started == []


def test_a_delete_that_fails_part_way_is_handed_to_the_task(
    client: TestClient, shoot: Shoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[str | None] = []
    _all_to_the_task(monkeypatch, started=started)
    me = sign_in(client, "admin")
    set_id = make_set(client, "harbour")
    assert edit_items(client, set_id, shoot.pictures).status_code < 300

    async def refused(self: service.PhotoSetService, photo_set_id: str, pacer: object) -> None:
        del self, photo_set_id, pacer
        raise RuntimeError("the database was busy")

    with monkeypatch.context() as held:
        held.setattr(service.PhotoSetService, "_empty", refused)
        assert client.delete(f"/api/photo-sets/{set_id}").status_code == 204

    assert started == [me]
    assert set_ids(client) == []
    _run(client, _Context())
    assert _tables(client) == (0, 0)
    lines = "SELECT actor_id FROM workbench_decisions WHERE verb = 'deleted'"
    assert read(db_path(client), lines) == [{"actor_id": me}]


def test_a_delete_that_never_began_says_so(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[str | None] = []
    _all_to_the_task(monkeypatch, started=started)
    sign_in(client, "admin")
    set_id = make_set(client, "harbour")

    async def refused(self: service.PhotoSetService, *args: object, **kwargs: object) -> None:
        del self, args, kwargs
        raise RuntimeError("the database was busy")

    monkeypatch.setattr(service.PhotoSetService, "begin_delete_on", refused)
    with pytest.raises(RuntimeError):
        client.delete(f"/api/photo-sets/{set_id}")

    assert started == []
    assert set_ids(client) == [set_id]


def _begun(client: TestClient, user: str, *set_ids: str) -> None:
    async def begin(sets: service.PhotoSetService) -> None:
        async with sets.database.write() as connection:
            for one in set_ids:
                await sets.begin_delete_on(connection, one, actor=Actor.user(user))

    _call(client, begin)


def test_the_task_takes_a_delete_begun_while_it_runs(client: TestClient, shoot: Shoot) -> None:
    me = sign_in(client, "admin")
    first, second = make_set(client, "pier"), make_set(client, "quay")
    assert edit_items(client, first, shoot.pictures).status_code < 300
    _begun(client, me, first)

    class _Meanwhile(_Context):
        async def report_progress(self, fraction: float) -> None:
            if not self.progress:
                async with sets.database.write() as connection:
                    await sets.begin_delete_on(connection, second, actor=Actor.user(me))
            await super().report_progress(fraction)

    app = client.app
    assert isinstance(app, FastAPI)
    sets = part_of_app(app, SERVICE)
    context = _Meanwhile()

    _run(client, context)

    assert _tables(client) == (0, 0)
    assert context.note == "Finished deleting 2 Photo Sets."
    # Several are counted, and "Show which" opens to them.
    listed = context.said["said"]["which"]
    assert (listed["kind"], len(listed["ids"]), listed["total"]) == ("photo_set", 2, 2)


def test_a_stop_hands_the_task_back_between_two_sets(client: TestClient) -> None:
    me = sign_in(client, "admin")
    _begun(client, me, make_set(client, "pier"), make_set(client, "quay"))

    with pytest.raises(_HandedBack):
        _run(client, _Context(stop=STOP_TO_HAND_BACK))

    assert _tables(client) == (1, 1)
    # A cancel or a pause does not leave sets off the walls and never deleted.
    _run(client, _Context(stop="cancel"))
    assert _tables(client) == (0, 0)


def test_a_set_being_deleted_takes_nothing_new(client: TestClient, shoot: Shoot) -> None:
    me = sign_in(client, "admin")
    set_id = make_set(client, "pier")
    assert edit_items(client, set_id, shoot.pictures).status_code < 300
    events = client.get(f"/api/photo-sets/{set_id}/history").json()["items"]
    change = next(one["undo"]["id"] for one in events if one["undo"])
    _begun(client, me, set_id)

    assert client.post(f"/api/photo-sets/changes/{change}/undo").status_code == 404

    async def holds_nothing(sets: service.PhotoSetService) -> None:
        assert await sets.holding(shoot.pictures) is None

    _call(client, holds_nothing)


def test_the_task_with_nothing_left_to_delete_says_so(client: TestClient, shoot: Shoot) -> None:
    sign_in(client, "admin")
    kept = make_set(client, "pier")
    assert edit_items(client, kept, shoot.pictures).status_code < 300
    context = _Context()

    _run(client, context)

    assert context.note == "This task is up to date."
    assert set_ids(client) == [kept]


def test_a_set_still_being_deleted_is_not_undone_a_second_time(
    client: TestClient, shoot: Shoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deleted by hand and left to the task part way: Undo has nothing of it to take back."""
    started: list[str | None] = []
    _all_to_the_task(monkeypatch, started=started)
    me = sign_in(client, "admin")
    pressed = client.post(ROUTE, json={"folder_ids": [shoot.folder]}).json()

    async def fails(*args: object) -> None:
        raise RuntimeError("the disk went away")

    monkeypatch.setattr(service.PhotoSetService, "_empty", fails)
    assert client.delete(f"/api/photo-sets/{pressed['created'][0]['id']}").status_code == 204
    assert (_tables(client), started) == ((1, 1), [me])

    undone = _undone(client, pressed)

    assert (undone["undone"], undone["put_back"], undone["of"]) == (False, 0, 1)
    page = client.get("/api/ledger", params={"limit": 20}).json()
    line = next(one for one in page["items"] if one["id"] == pressed["receipt"])
    assert line["receipt"]["final"] is True
