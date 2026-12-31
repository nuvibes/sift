# SPDX-License-Identifier: AGPL-3.0-or-later
"""Select everything a wall matches: made from the query the wall itself takes, for its viewer."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import Role, Viewer
from sift.kernel.ids import new_id
from sift.kernel.jobs import JobState
from sift.kernel.selections.acting import ACT_ON_SELECTION, NAME
from sift.kernel.selections.store import GONE, LIST_FILES, UNDO
from sift.slices.auth import current_viewer
from sift.slices.browse.selections_router import NOTHING_HERE, _undo_of
from sift.slices.browse.tests.conftest import Library, db_path, share, sign_in, write
from sift.testing.auth import hide_for_caller
from sift.testing.jobs import seed_job

pytestmark = [pytest.mark.integration]

NEVER_EXISTED = "01HX0000000000000000000099"

_JOB_OF = "UPDATE selections SET job_id = ? WHERE id = ?"


def _files_in(client: TestClient, selection_id: str) -> list[str]:
    """What is kept, read as the next task would: no route hands the ids back."""
    import asyncio

    from sift.kernel.db import Database

    async def run() -> list[str]:
        database = Database(db_path(client), readers=1)
        await database.connect()
        try:
            rows = await database.fetch_all(
                "SELECT files FROM selection_pages WHERE selection_id = ? ORDER BY page",
                (selection_id,),
            )
        finally:
            await database.close()
        return [one for row in rows for one in json.loads(row["files"])]

    return asyncio.run(run())


def test_every_file_a_wall_shows_is_selected(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")

    made = client.post("/api/selections?wall=browse&sort=oldest")

    assert made.status_code == 201, made.text
    body = made.json()
    ready = {"id": body["id"], "files": 2, "hidden": None, "state": "ready", "task": None}
    assert body == ready
    assert set(_files_in(client, body["id"])) == {library.shared, library.private}
    assert client.get(f"/api/selections/{body['id']}").json() == body


@pytest.mark.parametrize("query", ["q=shared", "media=video&q=private", "in=clips", "media=image"])
def test_the_walls_own_query_narrows_the_selection_as_it_narrows_the_wall(
    client: TestClient, library: Library, query: str
) -> None:
    sign_in(client, "admin")
    wall = client.get(f"/api/assets?{query}").json()

    made = client.post(f"/api/selections?{query}")

    if not wall["total"]:
        assert (made.status_code, made.json()["detail"]) == (409, NOTHING_HERE)
        return
    assert made.json()["files"] == wall["total"]
    assert set(_files_in(client, made.json()["id"])) == {one["id"] for one in wall["items"]}


def test_a_guest_selects_only_what_was_shared_with_them(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest")
    assert client.post("/api/selections").status_code == 409
    share(client, library.shared, guest)

    made = client.post("/api/selections").json()

    assert made["files"] == 1
    assert _files_in(client, made["id"]) == [library.shared]


def test_hiddens_own_wall_selects_what_is_in_hidden(client: TestClient, library: Library) -> None:
    admin = sign_in(client, "admin")
    hide_for_caller(client, "asset", library.private)

    locked = client.post("/api/selections?hidden=true")
    outside = client.post("/api/selections").json()
    client.app.dependency_overrides[current_viewer] = lambda: Viewer(  # type: ignore[attr-defined]
        id=admin, role=Role.ADMIN, show_hidden=True
    )
    opened = client.post("/api/selections?hidden=true&wall=hidden").json()

    assert locked.status_code == 409
    assert _files_in(client, outside["id"]) == [library.shared]
    assert _files_in(client, opened["id"]) == [library.private]


def test_a_selection_says_how_many_of_its_files_hidden_holds_only_while_it_is_open(
    client: TestClient, library: Library
) -> None:
    admin = sign_in(client, "admin")
    assert client.post("/api/selections").json()["hidden"] is None
    client.app.dependency_overrides[current_viewer] = lambda: Viewer(  # type: ignore[attr-defined]
        id=admin, role=Role.ADMIN, show_hidden=True
    )

    def held(query: str = "") -> tuple[int, int]:
        one = client.post(f"/api/selections{query}").json()
        return one["files"], one["hidden"]

    assert held() == (2, 0)
    hide_for_caller(client, "asset", library.private)
    assert held() == (2, 1)
    assert held("?hidden=true") == (1, 1)


def test_a_walls_username_narrows_it(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")

    assert client.post(f"/api/selections?username={NEVER_EXISTED}").status_code == 409


def test_a_selection_is_its_users_own(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    made = client.post("/api/selections").json()["id"]

    sign_in(client, "guest")
    for answer in (
        client.get(f"/api/selections/{made}"),
        client.delete(f"/api/selections/{made}"),
        client.get(f"/api/selections/{NEVER_EXISTED}"),
    ):
        assert (answer.status_code, answer.json()["detail"]) == (404, GONE)

    sign_in(client, "admin")
    assert client.delete(f"/api/selections/{made}").status_code == 204
    assert client.get(f"/api/selections/{made}").status_code == 404
    assert _files_in(client, made) == []


def test_a_selection_says_what_the_task_at_it_is_doing(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    made = client.post("/api/selections").json()["id"]
    running, ended = new_id(), new_id()
    said = {"title": [["#", 2, "Tag {n} file", "Tag {n} files", {}, []]]}
    note = {"note": [["#", 2, "Tagged {n} file.", "Tagged {n} files.", {}, []]]}
    seed_job(db_path(client), running, state=JobState.BLOCKED, job_type=ACT_ON_SELECTION)
    seed_job(
        db_path(client),
        ended,
        state=JobState.DONE,
        job_type=ACT_ON_SELECTION,
        payload={"title": "Tag 2 files", "said": {**said, **note}},
    )

    write(db_path(client), [(_JOB_OF, (running, made))])
    waiting = client.get(f"/api/selections/{made}").json()["task"]
    write(db_path(client), [(_JOB_OF, (ended, made))])
    done = client.get(f"/api/selections/{made}").json()["task"]

    assert waiting == {
        "job_id": running,
        "title": NAME,
        "state": "blocked",
        "progress": 0.0,
        "note": None,
        "undo": None,
    }
    assert (done["title"], done["note"], done["state"]) == (
        "Tag 2 files",
        "Tagged 2 files.",
        "done",
    )


def test_a_selection_says_whether_its_files_are_listed(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    made = client.post("/api/selections").json()["id"]
    listing = new_id()
    seed_job(db_path(client), listing, state=JobState.BLOCKED, job_type=LIST_FILES)
    write(
        db_path(client),
        [("UPDATE selections SET question = '{}', job_id = ? WHERE id = ?", (listing, made))],
    )
    assert client.get(f"/api/selections/{made}").json() == {
        "id": made,
        "files": 2,
        "hidden": None,
        "state": "listing",
        "task": None,
    }

    write(db_path(client), [("UPDATE jobs SET state = 'failed' WHERE id = ?", (listing,))])
    assert client.get(f"/api/selections/{made}").json()["state"] == "failed"


@pytest.mark.parametrize(
    ("state", "kept", "offered"),
    [
        (JobState.DONE, {"kind": "decision", "id": "r"}, ("decision", "r")),
        (JobState.RUNNING, {"kind": "decision", "id": "r"}, None),
        (JobState.DONE, None, None),
        (JobState.DONE, {"kind": "press", "id": "p", "of": 2}, ("press", "p")),
        # Another move folded into the same line: its Undo would take that one back too.
        (JobState.DONE, {"kind": "press", "id": "p", "of": 1}, None),
    ],
)
async def test_the_undo_of_a_task_is_offered_once_it_is_over_and_only_for_its_own_files(
    monkeypatch: pytest.MonkeyPatch,
    state: JobState,
    kept: dict[str, Any] | None,
    offered: tuple[str, str] | None,
) -> None:
    async def of_the_line(*_asked: Any) -> list[str]:
        return ["one", "two"]

    # The package hands out the router under its module's name, so the module is reached by its own.
    monkeypatch.setitem(_undo_of.__globals__, "press_of", of_the_line)
    nobody: Any = None
    job: Any = SimpleNamespace(state=state, payload={UNDO: kept})
    undo = await _undo_of(job, nobody, nobody)
    assert (undo and (undo.kind, undo.id)) == offered
