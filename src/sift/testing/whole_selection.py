# SPDX-License-Identifier: AGPL-3.0-or-later
"""Everything a wall matches, acted on through a running app: select, press, follow the task."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from sift.kernel.selections import ACTIONS, Press
from sift.kernel.wiring import ACCESS, part_of_app
from sift.testing.eventually import until_here


def select_everything(client: TestClient) -> str:
    """The id of a selection of everything on Browse, as whoever is signed in sees it."""
    made = client.post("/api/selections")
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


def press_on_selection(client: TestClient, path: str, selection_id: str, **body: Any) -> str | None:
    """What the task of a press on a whole selection says it did, once it has ended."""
    answer = client.post(path, json={"selection": {"id": selection_id}, **body})
    assert answer.status_code == 200, answer.text
    job_id = answer.json()["job_id"]

    def ended() -> dict[str, Any] | None:
        task = client.get(f"/api/selections/{selection_id}").json()["task"]
        assert task["job_id"] == job_id
        return dict(task) if task["state"] in ("done", "failed") else None

    note: str | None = until_here(ended, "the task ends")["note"]
    return note


def carry_out_a_page(
    client: TestClient, action: str, user_id: str, files: list[str], **asked: Any
) -> None:
    """One page of an action, on the app's own loop, as its task does it."""
    app: Any = client.app

    async def page() -> None:
        viewer = await part_of_app(app, ACCESS).load_viewer(user_id)
        assert viewer is not None
        await part_of_app(app, ACTIONS)._actions[action].carry_out(Press(viewer, files, asked, {}))

    assert client.portal is not None
    client.portal.call(page)
