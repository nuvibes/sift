# SPDX-License-Identifier: AGPL-3.0-or-later
"""While Hidden is locked, a hidden thing's name is answered as a free one is.

Every kind of thing whose names may repeat is held to it, for creating and for renaming. A tag's
and a Site's name are unique in the table, so theirs are held only to what the wall shows.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sift.slices.songs.tests.conftest import (
    Clips,
    db_path,
    field_of,
    named_by_acoustid,
    read,
    sign_in,
)
from sift.testing.auth import TEST_PIN, hide_for_caller

pytestmark = [pytest.mark.integration]

HIDDEN, SHOWN, OTHER, FREE = "Harbour Lights", "Night Drive", "Second Tide", "Low Water"

WALLS = {
    "song": "/api/songs",
    "person": "/api/people",
    "collection": "/api/collections",
    "photo_set": "/api/photo-sets",
    "tag": "/api/tags",
    "site": "/api/sites",
}
REPEATING = ("song", "person", "collection", "photo_set")


def _made(client: TestClient, kind: str, name: str) -> str:
    answer = client.post(WALLS[kind], json={"name": name})
    assert answer.status_code == 201, answer.text
    return str(answer.json()["id"])


def _wall(client: TestClient, kind: str) -> dict[str, str]:
    answer = client.get(WALLS[kind], params={"limit": 50})
    assert answer.status_code == 200, answer.text
    return {str(one["id"]): str(one["name"]) for one in answer.json()["items"]}


def _said(answer, *varies: str) -> tuple[int, dict[str, object]]:  # type: ignore[no-untyped-def]
    """An answer's status and body, without what differs between any two new things."""
    body = answer.json()
    return answer.status_code, {
        key: value for key, value in body.items() if key not in ("id", "created_at", *varies)
    }


@pytest.mark.parametrize("kind", REPEATING)
@pytest.mark.parametrize("typed", [HIDDEN, HIDDEN.upper()])
def test_a_hidden_name_makes_a_thing_of_its_own_as_a_free_name_does(
    client: TestClient, kind: str, typed: str
) -> None:
    sign_in(client)
    held = _made(client, kind, HIDDEN)
    hide_for_caller(client, kind, held)
    assert _wall(client, kind) == {}

    free = client.post(WALLS[kind], json={"name": FREE})
    taken = client.post(WALLS[kind], json={"name": typed})
    assert taken.status_code == 201, taken.text
    assert _said(taken, "name") == _said(free, "name")
    new = taken.json()["id"]
    assert new != held
    assert _wall(client, kind) == {free.json()["id"]: FREE, new: typed}

    # The hidden one is as it was, and both are there once Hidden is open.
    assert client.get(f"{WALLS[kind]}/{held}").status_code == 404
    assert client.post("/api/vault/unlock", json={"pin": TEST_PIN}).status_code == 200
    assert _wall(client, kind) == {held: HIDDEN, free.json()["id"]: FREE, new: typed}


@pytest.mark.parametrize("kind", REPEATING)
def test_a_thing_renamed_to_a_hidden_name_is_renamed_as_to_a_free_one(
    client: TestClient, kind: str
) -> None:
    sign_in(client)
    held, other, another = (_made(client, kind, one) for one in (HIDDEN, SHOWN, OTHER))
    hide_for_caller(client, kind, held)
    free = client.put(f"{WALLS[kind]}/{other}", json={"name": FREE})
    taken = client.put(f"{WALLS[kind]}/{another}", json={"name": HIDDEN})
    assert taken.status_code == 200, taken.text
    assert _said(taken, "name") == _said(free, "name")
    assert _wall(client, kind) == {other: FREE, another: HIDDEN}


@pytest.mark.parametrize("kind", ["song", "site"])
def test_a_shown_name_answers_the_thing_that_carries_it(client: TestClient, kind: str) -> None:
    sign_in(client)
    held, seen = _made(client, kind, HIDDEN), _made(client, kind, SHOWN)
    hide_for_caller(client, kind, held)
    assert _made(client, kind, SHOWN) == seen
    assert client.post("/api/vault/unlock", json={"pin": TEST_PIN}).status_code == 200
    assert _made(client, kind, HIDDEN) == held, "with Hidden open the name means it again"


@pytest.mark.parametrize("kind", list(WALLS))
def test_a_thing_whose_every_file_is_hidden_is_still_on_the_wall_by_name(
    client: TestClient, clips: Clips, kind: str
) -> None:
    """So its name being taken says nothing the wall does not."""
    sign_in(client)
    held = _made(client, kind, HIDDEN)
    files: dict[str, object] = {"asset_ids": [clips.first]}
    if kind in ("person", "tag", "site"):
        address = {"person": "people", "tag": "tags", "site": "sites"}[kind]
        put = client.post(f"/api/assets/{address}", json={**files, f"{kind}_ids": [held]})
    else:
        address = "files" if kind == "song" else "items"
        put = client.post(f"{WALLS[kind]}/{held}/{address}", json=files)
    assert put.status_code == 200, put.text
    hide_for_caller(client, "asset", clips.first)
    assert client.get(f"/api/assets/{clips.first}").status_code == 404
    assert _wall(client, kind) == {held: HIDDEN}


def test_a_name_passes_over_the_hidden_song_for_the_shown_one_of_that_name(
    client: TestClient, clips: Clips
) -> None:
    """Pressed twice it makes one song, whichever of the two is the older, and the hidden song
    keeps its files."""
    sign_in(client)
    held = named_by_acoustid(client, clips.first, HIDDEN, "rec-1")
    hide_for_caller(client, "song", held)
    new = _made(client, "song", HIDDEN)
    assert new != held
    assert _made(client, "song", HIDDEN) == new
    hide_for_caller(client, "song", held, hidden=False)
    hide_for_caller(client, "song", new)
    assert _made(client, "song", HIDDEN) == held
    assert field_of(client, clips.first) == HIDDEN
    rows = read(db_path(client), "SELECT song_id FROM song_files")
    assert rows == [{"song_id": held}]


def test_a_hidden_songs_name_in_a_files_music_field_makes_a_song_of_its_own(
    client: TestClient, clips: Clips
) -> None:
    """The file stays in sight: on the hidden song it would leave with it, which says it is there."""
    sign_in(client)
    held = named_by_acoustid(client, clips.first, HIDDEN, "rec-1")
    hide_for_caller(client, "song", held)

    put = client.put(f"/api/assets/{clips.second}", json={"music": HIDDEN})
    assert put.status_code in (200, 204), put.text

    assert client.get(f"/api/assets/{clips.second}").status_code == 200
    assert field_of(client, clips.second) == HIDDEN
    rows = read(db_path(client), "SELECT song_id FROM song_files ORDER BY rowid")
    assert len(rows) == 2 and rows[0] == {"song_id": held} and rows[1]["song_id"] != held


@pytest.mark.parametrize(("kind", "made"), [("tag", 409), ("site", 404)])
def test_a_name_the_table_holds_once_is_refused_to_a_second(
    client: TestClient, kind: str, made: int
) -> None:
    """Hidden or not, a second tag or Site of the name is never written."""
    sign_in(client)
    held, other = _made(client, kind, HIDDEN), _made(client, kind, OTHER)
    hide_for_caller(client, kind, held)
    assert client.post(WALLS[kind], json={"name": HIDDEN}).status_code == made
    renamed = client.put(f"{WALLS[kind]}/{other}", json={"name": HIDDEN})
    assert renamed.status_code == 409
    assert _wall(client, kind) == {other: OTHER}
