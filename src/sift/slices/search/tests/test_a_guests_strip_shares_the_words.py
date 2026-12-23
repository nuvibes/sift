# SPDX-License-Identifier: AGPL-3.0-or-later
"""Browse asks for a guest's page and their favorites holding the same words at once: the words are
matched once for the two."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import AssetFilter, Repository, Viewer
from sift.slices.search.tests.conftest import World, db_path, share, sign_in, write

pytestmark = pytest.mark.integration

_PAGE = {"q": "sunset", "sort": "relevance", "limit": "200"}
_STRIP = {"q": "sunset fav:yes", "limit": "8", "counted": "false"}


def _ids(client: TestClient, asked: dict[str, str]) -> list[str]:
    answer = client.get("/api/assets", params=asked)
    assert answer.status_code == 200, answer.text
    return [item["id"] for item in answer.json()["items"]]


def test_a_page_and_its_favorites_match_a_guests_words_once(
    client: TestClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    guest = sign_in(client, "guest")
    share(client, "item", world.beach, guest)
    share(client, "item", world.walk, guest)
    write(
        db_path(client),
        [
            (
                "INSERT INTO asset_user_state (asset_id, user_id, favorite, updated_at)"
                " VALUES (?, ?, 1, 0)",
                (world.beach, guest),
            )
        ],
    )
    matched: list[str] = []
    real = Repository.word_matches

    async def slowly(self: Repository, viewer: Viewer, asset_filter: AssetFilter) -> Any:
        matched.append(viewer.id)
        # Long enough for the second request to ask while the first is still matching.
        await asyncio.sleep(1)
        return await real(self, viewer, asset_filter)

    monkeypatch.setattr(Repository, "word_matches", slowly)
    # Nothing is kept, so only a match under way can be shared.
    monkeypatch.setattr("sift.slices.browse.service.WORD_IDS_KEPT", -1)
    with ThreadPoolExecutor(2) as both:
        page, strip = both.map(lambda asked: _ids(client, asked), (_PAGE, _STRIP))

    assert sorted(page) == sorted([world.beach, world.walk])
    assert strip == [world.beach]
    assert matched == [guest]
