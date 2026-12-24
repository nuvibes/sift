# SPDX-License-Identifier: AGPL-3.0-or-later
"""A folder put in Hidden and then deleted is named nowhere while Hidden is locked, and Hidden lists
no folder that is not there."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sift.slices.delete.tests import test_api as api
from sift.slices.delete.tests.test_api import A_SUBFOLDER, FOLDERS, _seed_a_subtree, sign_in
from sift.testing.auth import TEST_PIN, give_pin

app, client, library = api.app, api.client, api.library

pytestmark = [pytest.mark.integration]


def test_a_folder_deleted_out_of_hidden_is_named_with_hidden_open_alone(
    client: TestClient, library: Path
) -> None:
    user = sign_in(client, "admin")
    _seed_a_subtree(client, library)
    path = client.app.state.database.path  # type: ignore[attr-defined]
    give_pin(path, user)
    assert client.post("/api/vault/unlock", json={"pin": TEST_PIN}).status_code < 300
    hidden = client.put(f"/api/folders/{A_SUBFOLDER}/vault", json={"vault": True})
    assert hidden.status_code < 300, hidden.text
    assert "sets" in client.get("/api/ledger").text

    assert client.delete(f"{FOLDERS}/{A_SUBFOLDER}").status_code == 200

    opened = client.get("/api/ledger")
    assert "You hid the folder" in _words(opened.json()) and "sets" in _words(opened.json())
    folders = client.get("/api/library/folders").json()["folders"]
    assert A_SUBFOLDER not in [one["id"] for one in folders]
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as connection:
        assert connection.execute("SELECT * FROM folder_user_state").fetchall() == []

    assert client.post("/api/vault/lock").status_code < 300
    for asked in ("/api/ledger", "/api/jobs", "/api/ledger?decisions=true"):
        said = client.get(asked)
        assert said.status_code == 200
        assert "sets" not in said.text, asked


def _words(answer: dict[str, list[dict[str, list[dict[str, str]]]]]) -> str:
    return " ".join("".join(piece["text"] for piece in line["pieces"]) for line in answer["items"])
