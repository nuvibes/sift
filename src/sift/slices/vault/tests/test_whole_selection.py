# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hidden over a selection Sift keeps: a task, the PIN asked at the press, and each file out of
sight once the task has reached it."""

from __future__ import annotations

import asyncio
import time
from itertools import count
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel import ledger
from sift.kernel.db import Database
from sift.kernel.selections import store
from sift.slices.vault.tests.conftest import (
    Library,
    db_path,
    grid_ids,
    lock,
    sign_in,
    sign_in_with_pin,
    unlock,
)
from sift.testing.eventually import until_here

pytestmark = [pytest.mark.integration]


@pytest.fixture(autouse=True)
def a_file_a_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(store, "PAGE_FILES", 1)


def _read(client: TestClient, sql: str) -> list[dict[str, object]]:
    """Rows read back on a connection of this helper's own."""

    async def run() -> list[dict[str, object]]:
        database = Database(db_path(client), readers=1)
        await database.connect()
        try:
            return [dict(row) for row in await database.fetch_all(sql)]
        finally:
            await database.close()

    return asyncio.run(run())


def _select(client: TestClient, **query: str) -> dict[str, Any]:
    made = client.post("/api/selections", params=query)
    assert made.status_code == 201, made.text
    return dict(made.json())


def _done(client: TestClient, selection_id: str, job_id: str) -> dict[str, Any]:
    def ended() -> dict[str, Any] | None:
        task = client.get(f"/api/selections/{selection_id}").json()["task"]
        assert task["job_id"] == job_id
        return dict(task) if task["state"] in ("done", "failed") else None

    return until_here(ended, "the task ends")


def _press(client: TestClient, selected: dict[str, Any], vault: bool, **more: object) -> Any:
    return client.post(
        "/api/assets/vault", json={"selection": {"id": selected["id"], **more}, "vault": vault}
    )


def test_everything_is_hidden_by_one_task_whose_words_say_no_way(
    client: TestClient, library: Library
) -> None:
    sign_in_with_pin(client, "admin")
    assert unlock(client) == 200
    everything = set(grid_ids(client))
    assert {library.first, library.second, library.elsewhere} <= everything
    selected = _select(client)

    answer = _press(client, selected, True)
    assert answer.status_code == 200, answer.text
    assert (answer.json()["changed"], answer.json()["skipped"]) == (0, 0)
    done = _done(client, selected["id"], answer.json()["job_id"])

    assert done["state"] == "done"
    assert done["title"] == f"Update Hidden for {len(everything)} files"
    assert done["note"] == f"Updated Hidden for {len(everything)} files."
    assert lock(client) in (200, 204)
    assert grid_ids(client) == []
    # A page a file here, and History still holds the press as one: every act, one press.
    [held] = _read(
        client,
        "SELECT COUNT(*) AS acts, COUNT(DISTINCT press_id) AS presses"
        " FROM workbench_decisions WHERE verb = 'hidden'",
    )
    assert (held["acts"], held["presses"]) == (len(everything), 1)


def test_a_hide_is_one_press_however_long_its_pages_take(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The record's clock an hour on at every act, as a task paused between its pages finds it."""
    sign_in_with_pin(client, "admin")
    assert unlock(client) == 200
    files = len(grid_ids(client))
    began, reads = int(time.time()), count(1)
    monkeypatch.setattr(ledger, "time", SimpleNamespace(time=lambda: began + 3600 * next(reads)))
    selected = _select(client)

    answer = _press(client, selected, True)
    assert _done(client, selected["id"], answer.json()["job_id"])["state"] == "done"

    [held] = _read(
        client,
        "SELECT COUNT(*) AS acts, COUNT(DISTINCT press_id) AS presses,"
        " COUNT(DISTINCT decided_at) AS moments FROM workbench_decisions WHERE verb = 'hidden'",
    )
    assert (held["acts"], held["presses"], held["moments"]) == (files, 1, 1)


def test_a_file_unticked_stays_on_the_wall(client: TestClient, library: Library) -> None:
    sign_in_with_pin(client, "admin")
    assert unlock(client) == 200
    selected = _select(client)

    answer = _press(client, selected, True, except_ids=[library.second])
    _done(client, selected["id"], answer.json()["job_id"])

    assert lock(client) in (200, 204)
    assert grid_ids(client) == [library.second]


def test_what_was_hidden_is_brought_back_by_a_selection_of_hidden(
    client: TestClient, library: Library
) -> None:
    sign_in_with_pin(client, "admin")
    assert unlock(client) == 200
    hidden = client.post(
        "/api/assets/vault", json={"asset_ids": [library.first, library.second], "vault": True}
    )
    assert hidden.json()["changed"] == 2
    selected = _select(client, hidden="true")
    assert selected["files"] == 2

    answer = _press(client, selected, False)
    _done(client, selected["id"], answer.json()["job_id"])

    assert lock(client) in (200, 204)
    assert {library.first, library.second} <= set(grid_ids(client))


@pytest.mark.parametrize("vault", [True, False])
def test_a_task_counts_only_the_files_it_changed(
    client: TestClient, library: Library, vault: bool
) -> None:
    sign_in_with_pin(client, "admin")
    assert unlock(client) == 200
    everything = grid_ids(client)
    if not vault:
        client.post("/api/assets/vault", json={"asset_ids": everything, "vault": True})
    client.post("/api/assets/vault", json={"asset_ids": [library.first], "vault": vault})
    verb = "hidden" if vault else "revealed"

    def lines() -> int:
        told = _read(client, "SELECT verb FROM workbench_decisions")
        return sum(row["verb"] == verb for row in told)

    before = lines()
    selected = _select(client)

    answer = _press(client, selected, vault)
    done = _done(client, selected["id"], answer.json()["job_id"])

    moved = len(everything) - 1
    # Not how many needed no change: that would count what somebody's Hidden held.
    assert done["note"] == f"Updated Hidden for {moved} files."
    assert lines() - before == moved


def test_hiding_a_selection_asks_for_the_pin_at_the_press(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    selected = _select(client)

    refused = _press(client, selected, True)

    assert refused.status_code >= 400
    assert client.get(f"/api/selections/{selected['id']}").json()["task"] is None
    assert library.first in grid_ids(client)


def test_a_press_names_files_or_a_selection_and_not_both(
    client: TestClient, library: Library
) -> None:
    sign_in_with_pin(client, "admin")
    selected = _select(client)
    both = {"asset_ids": [library.first], "selection": {"id": selected["id"]}, "vault": True}

    assert client.post("/api/assets/vault", json=both).status_code == 422
    assert client.post("/api/assets/vault", json={"vault": True}).status_code == 422
