# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Photo Set's press files, paged over HTTP by a signed-in guest (`testing.press_pages`)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from sift.slices.photo_sets.tests.conftest import db_path, edit_items, make_set, sign_in
from sift.testing.press_pages import guest_pages_only_their_own_files


def test_a_guest_pages_only_their_own_files_of_a_press_on_a_photo_set(client: TestClient) -> None:
    sign_in(client)
    guest_pages_only_their_own_files(
        client,
        db_path(client),
        sign_in,
        route="/api/photo-sets",
        kind="photo_set",
        shared=make_set(client, "Shoot"),
        unshared=make_set(client, "Elsewhere"),
        add=lambda page, files: _added(edit_items(client, page, files)),
    )


def _added(response) -> None:  # type: ignore[no-untyped-def]
    assert response.status_code == 200, response.text
