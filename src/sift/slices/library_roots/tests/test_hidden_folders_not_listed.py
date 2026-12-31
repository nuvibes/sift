# SPDX-License-Identifier: AGPL-3.0-or-later
"""Settings > Folders lists no library folder in Hidden while Hidden is locked, whichever way it was
hidden, and says that one is left out."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sift.slices.library_roots.tests import test_api as asking
from sift.slices.library_roots.tests.test_api import FOLDERS, ROOTS, add_root, sign_in
from sift.testing.auth import TEST_PIN, give_pin

app, client, library = asking.app, asking.client, asking.library

pytestmark = pytest.mark.integration


def _as_a_library_folder(client: TestClient, root_id: str) -> None:
    assert client.patch(f"{ROOTS}/{root_id}", json={"vault": True}).is_success


def _from_its_menu(client: TestClient, _root_id: str) -> None:
    """The menu hides the library folder's top folder."""
    (top,) = [one for one in client.get(FOLDERS).json()["folders"] if one["parent_id"] is None]
    assert client.put(f"/api/folders/{top['id']}/vault", json={"vault": True}).is_success


@pytest.mark.parametrize("hide", [_as_a_library_folder, _from_its_menu])
def test_a_library_folder_in_hidden_is_listed_only_while_hidden_is_open(
    client: TestClient, library: Path, hide: Callable[[TestClient, str], None]
) -> None:
    give_pin(client.app.state.database.path, sign_in(client, "admin"))  # type: ignore[attr-defined]
    root_id = str(add_root(client, library)["id"])
    shown = client.get(ROOTS).json()
    assert [one["id"] for one in shown["roots"]] == [root_id]
    assert shown["hidden_left_out"] is False

    hide(client, root_id)
    assert client.get(ROOTS).json() == {"roots": [], "hidden_left_out": True}

    assert client.post("/api/vault/unlock", json={"pin": TEST_PIN}).is_success
    opened = client.get(ROOTS).json()
    assert [one["id"] for one in opened["roots"]] == [root_id]
    assert opened["hidden_left_out"] is False
