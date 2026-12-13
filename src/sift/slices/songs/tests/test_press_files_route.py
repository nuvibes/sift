# SPDX-License-Identifier: AGPL-3.0-or-later
"""A song's press files, paged over HTTP by a signed-in guest (`testing.press_pages`)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from sift.slices.songs.tests.conftest import Clips, db_path, named_by_acoustid, sign_in
from sift.testing.press_pages import guest_pages_only_their_own_files


def test_a_guest_pages_only_their_own_files_of_a_press_on_a_song(
    client: TestClient, clips: Clips
) -> None:
    sign_in(client)
    guest_pages_only_their_own_files(
        client,
        db_path(client),
        sign_in,
        route="/api/songs",
        kind="song",
        shared=named_by_acoustid(client, clips.first, "Blue - Marla Quist"),
        unshared=named_by_acoustid(client, clips.second, "Red - Ada Byron", recording="rec-2"),
    )
