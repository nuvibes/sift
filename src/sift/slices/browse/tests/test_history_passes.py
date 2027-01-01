# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import Concealment, Role, Viewer
from sift.slices.auth.sessions import current_viewer
from sift.slices.browse.tests.conftest import Library, db_path, share, sign_in, write
from sift.testing.auth import hide_for_caller

pytestmark = [pytest.mark.integration]

_LATER = 1_700_003_600


def _passes_on(client: TestClient, asset_id: str) -> None:
    write(
        db_path(client),
        [
            (
                "INSERT INTO music_lookups (asset_id, looked_up_at, lengths_sent, status)"
                " VALUES (?, ?, '[61]', 'nothing')",
                (asset_id, _LATER),
            ),
            (
                "INSERT INTO file_verdicts (asset_id, product, code, reason, transient, at)"
                " VALUES (?, 'previews', 'not_decodable', 'x', 0, ?)",
                (asset_id, _LATER),
            ),
        ],
    )


def test_the_passes_are_drawn_for_whoever_may_see_the_file(
    client: TestClient, library: Library
) -> None:
    _passes_on(client, library.shared)
    guest = sign_in(client, "guest")
    share(client, library.shared, guest)

    said = [
        event["what"]
        for event in client.get(f"/api/assets/{library.shared}/history").json()["items"]
    ]
    assert "Sift asked AcoustID about shared.mp4 and AcoustID didn't know the Song" in said
    assert "Sift couldn't generate a hover preview for shared.mp4" in said


def test_a_file_in_the_vault_or_not_shared_draws_none_of_them(
    client: TestClient, library: Library
) -> None:
    _passes_on(client, library.private)
    sign_in(client, "guest")
    answer = client.get(f"/api/assets/{library.private}/history")
    assert answer.status_code == 404
    assert "AcoustID" not in answer.text and "hover preview" not in answer.text

    sign_in(client, "admin")
    assert "AcoustID" in client.get(f"/api/assets/{library.private}/history").text
    hide_for_caller(client, "asset", library.private)
    answer = client.get(f"/api/assets/{library.private}/history")
    assert answer.status_code == 404
    assert "AcoustID" not in answer.text and "hover preview" not in answer.text


@pytest.mark.parametrize("role", ["admin", "guest"])
@pytest.mark.parametrize(
    "concealment", [Concealment.FULLY_GONE, Concealment.PLACEHOLDER], ids=["hidden", "placeholder"]
)
def test_a_files_history_answers_as_the_file_itself_does(
    client: TestClient, library: Library, role: str, concealment: Concealment
) -> None:
    user_id = sign_in(client, role)
    if role == "guest":
        share(client, library.shared, user_id)
    for revealed in (False, True):
        viewer = Viewer(id=user_id, role=Role(role), show_hidden=revealed, concealment=concealment)
        client.app.dependency_overrides[current_viewer] = (  # type: ignore[attr-defined]
            lambda viewer=viewer: viewer
        )
        for hidden in (False, True):
            hide_for_caller(client, "asset", library.shared, hidden=hidden)
            for one in (library.shared, library.private, "01HX00000000000000000NONE1"):
                file = client.get(f"/api/assets/{one}")
                history = client.get(f"/api/assets/{one}/history")
                assert history.status_code == file.status_code, (one, hidden, revealed)
                if file.status_code != 200:
                    assert history.json() == file.json()
                else:
                    assert bool(history.json()["total"]) is not file.json()["concealed"]
