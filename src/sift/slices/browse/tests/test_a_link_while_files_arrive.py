# SPDX-License-Identifier: AGPL-3.0-or-later
"""A link to a file opens a page with that file on it while other files are being filed above it."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.ids import new_id
from sift.slices.browse.router import _ANCHOR_READS
from sift.slices.browse.service import BrowseService
from sift.slices.browse.tests.conftest import (
    _INSERT_ASSET,
    _INSERT_LOCATION,
    Library,
    db_path,
    sign_in,
    write,
)

pytestmark = pytest.mark.integration


def _newer(client: TestClient, library: Library, at: int) -> None:
    """One file more, newest of all, so every other file's place moves one down."""
    asset_id, name = new_id(), f"clip{at:02}.mp4"
    place = (new_id(), asset_id, library.root, library.folder, f"clips/{name}", name, 0, 0)
    added = (asset_id, f"digest-{name}", name, 1_800_000_000 + at)
    write(db_path(client), [(_INSERT_ASSET, added), (_INSERT_LOCATION, place)])


@pytest.mark.parametrize("writes", [1, 99], ids=["one write", "a write at every read"])
def test_a_page_opened_at_a_file_holds_it_though_a_write_moved_it(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch, writes: int
) -> None:
    sign_in(client, "admin")
    position_of = BrowseService.position_of
    asked = 0

    async def then_a_write(*args: Any, **kwargs: Any) -> int | None:
        nonlocal asked
        at = await position_of(*args, **kwargs)
        asked += 1
        if asked <= writes:
            await asyncio.to_thread(_newer, client, library, asked)
        return at

    monkeypatch.setattr(BrowseService, "position_of", then_a_write)
    body = client.get("/api/assets", params={"from": library.shared, "limit": 1}).json()
    if writes == 1:
        assert [item["id"] for item in body["items"]] == [library.shared]
        assert asked == 2
    else:
        # Never read for ever: the last page read is the answer.
        assert asked == _ANCHOR_READS and len(body["items"]) == 1
