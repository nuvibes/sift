# SPDX-License-Identifier: AGPL-3.0-or-later
"""The faces a removal from a selection of files would un-name, counted in one request first."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sift.kernel.ids import new_id
from sift.slices.faces.tests import test_routes as routes
from sift.slices.faces.tests.test_routes import Scene, db_path, sign_in, write

pytestmark = pytest.mark.integration

app = routes.app
client = routes.client

DOOR = "/api/faces/naming"


@pytest.fixture
def two(client: TestClient, tmp_path: Path) -> tuple[Scene, Scene]:
    """Two files, each with a face confirmed as the first one's person."""
    first, second = Scene(client, tmp_path), Scene(client, tmp_path / "b", name="other")
    write(
        db_path(client),
        [
            (
                "UPDATE face_tracks SET person_id = ?, attribution = 'confirmed' WHERE id = ?",
                (first.person, one.track),
            )
            for one in (first, second)
        ],
    )
    return first, second


def _ask(client: TestClient, person: str, *files: str) -> dict[str, object]:
    answer = client.post(DOOR, json={"person_id": person, "asset_ids": list(files)})
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def test_every_face_naming_the_person_is_counted_with_the_files_by_name(
    client: TestClient, two: tuple[Scene, Scene]
) -> None:
    """Asked with recognition off, as the removal works then too."""
    first, second = two
    sign_in(client)

    said = _ask(client, first.person, first.asset, second.asset, new_id())

    assert said["faces"] == 2
    files = said["files"]
    assert isinstance(files, list)
    assert {(one["id"], one["name"]) for one in files} == {
        (first.asset, "clip.mp4"),
        (second.asset, "other.mp4"),
    }
    assert _ask(client, first.person, second.asset)["faces"] == 1


def test_a_question_waiting_is_not_a_name(client: TestClient, two: tuple[Scene, Scene]) -> None:
    first, second = two
    sign_in(client)
    write(
        db_path(client),
        [("UPDATE face_tracks SET attribution = 'suggested' WHERE id = ?", (second.track,))],
    )
    assert _ask(client, first.person, first.asset, second.asset)["faces"] == 1
    assert _ask(client, second.person, first.asset, second.asset) == {"faces": 0, "files": []}


def test_a_file_out_of_reach_is_not_counted(client: TestClient, two: tuple[Scene, Scene]) -> None:
    """The removal passes over a Hidden file, so a count of it would say that it is there."""
    first, second = two
    admin = sign_in(client)
    second.hide(client, "asset", second.asset, admin)

    said = _ask(client, first.person, first.asset, second.asset)

    assert said["faces"] == 1
    assert second.asset not in str(said)


def test_only_an_admin_asks_and_only_of_a_person_there_is(
    client: TestClient, two: tuple[Scene, Scene]
) -> None:
    first, _second = two
    sign_in(client)
    missing = client.post(DOOR, json={"person_id": new_id(), "asset_ids": [first.asset]})
    assert missing.status_code == 404
    sign_in(client, "guest")
    refused = client.post(DOOR, json={"person_id": first.person, "asset_ids": [first.asset]})
    assert refused.status_code == 403
