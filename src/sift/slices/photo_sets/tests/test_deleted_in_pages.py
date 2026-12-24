# SPDX-License-Identifier: AGPL-3.0-or-later
"""A set's pictures are let go a page per write before the set goes, and every kept count ends
where a delete in one write would leave it."""

from __future__ import annotations

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import visibility
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.slices.photo_sets import service_deleting
from sift.slices.photo_sets.tests.conftest import (
    PASSWORD,
    Shoot,
    db_path,
    edit_items,
    grant_on_set,
    make_set,
    read,
    sign_in,
    write,
)
from sift.testing.auth import TEST_PIN, establish_session, hide_for_caller

PICTURES = 130

_SHOWN = (
    "SELECT COUNT(*) AS n FROM viewer_assets"
    " WHERE user_id = ? AND asset_id IN (SELECT value FROM json_each(?))"
)

_LEFT_WHEN_GONE = """
CREATE TRIGGER pictures_left_when_the_set_goes BEFORE DELETE ON photo_sets BEGIN
  INSERT INTO pictures_left SELECT COUNT(*) FROM photo_set_items WHERE photo_set_id = OLD.id;
END
"""


def _pictures(client: TestClient, shoot: Shoot) -> list[str]:
    ids = [new_id() for _ in range(PICTURES)]
    statements: list[tuple[str, tuple[object, ...]]] = []
    for at, asset in enumerate(ids):
        statements.append(
            (
                "INSERT INTO assets (id, identity, media_type, size_bytes, original_filename,"
                " added_at) VALUES (?, ?, 'image', 1, ?, 0)",
                (asset, f"paged-{at}", f"{at}.jpg"),
            )
        )
        statements.append(
            (
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
                " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, 0, 0)",
                (new_id(), asset, shoot.root, shoot.folder, f"shoot/{at}.jpg", f"{at}.jpg"),
            )
        )
    write(db_path(client), statements)
    return ids


def _differences(client: TestClient) -> list[object]:
    async def run() -> list[object]:
        database = Database(db_path(client), readers=1)
        await database.connect()
        try:
            async with database.write() as connection:
                return list(await visibility.differences(connection))
        finally:
            await database.close()

    return asyncio.run(run())


def _shown(client: TestClient, guest: str, ids: list[str]) -> int:
    rows = read(db_path(client), _SHOWN, (guest, json.dumps(ids)))
    count = rows[0]["n"]
    assert isinstance(count, int)
    return count


def test_a_deleted_sets_pictures_go_in_pages_and_the_counts_end_true(
    client: TestClient, shoot: Shoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client, "admin")
    guest, _token, _csrf = establish_session(
        db_path(client), role="guest", username="sets-guest-paged", password=PASSWORD
    )
    ids = _pictures(client, shoot)
    set_id = make_set(client, "paged")
    assert edit_items(client, set_id, ids).status_code < 300
    grant_on_set(client, set_id, guest)
    assert _shown(client, guest, ids) == PICTURES
    write(
        db_path(client),
        [("CREATE TABLE pictures_left (n INTEGER)", ()), (_LEFT_WHEN_GONE, ())],
    )
    monkeypatch.setattr(service_deleting, "DELETE_FIRST_PAGE", 20)

    assert client.delete(f"/api/photo-sets/{set_id}").status_code == 204

    assert read(db_path(client), "SELECT n FROM pictures_left") == [{"n": 0}]
    assert _shown(client, guest, ids) == 0
    assert _differences(client) == []


@pytest.mark.parametrize("hidden", [True, False])
def test_whose_hidden_held_a_set_is_kept_before_its_pictures_are_let_go(
    client: TestClient, shoot: Shoot, hidden: bool
) -> None:
    """Every picture of it is in the admin's Hidden, which nothing says once they are let go."""
    sign_in(client, "admin")
    gone, ids = make_set(client, "Quillmere"), _pictures(client, shoot)
    assert edit_items(client, gone, ids).status_code < 300
    for one in ids if hidden else []:
        hide_for_caller(client, "asset", one)
    assert client.post("/api/vault/unlock", json={"pin": TEST_PIN}).status_code < 300
    assert client.delete(f"/api/photo-sets/{gone}").status_code < 300
    rows = read(
        db_path(client),
        "SELECT held FROM gone_from_hidden WHERE kind = 'photo_set' AND thing_id = ?",
        (gone,),
    )
    assert [row["held"] for row in rows] == ([1] if hidden else [])
