# SPDX-License-Identifier: AGPL-3.0-or-later
"""A page of the wall and the filter panel's counts stop once the browser stopped asking: filters
ticked one after another each leave a read behind, and those held up the last one's."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.types import Message, Scope

from sift.kernel.http import SESSION_COOKIE_NAME
from sift.kernel.serving import ASKER_LEFT
from sift.slices.browse.service import BrowseService
from sift.slices.browse.tests.conftest import Library, sign_in

pytestmark = pytest.mark.integration


def _scope(client: TestClient, path: str, query: str) -> Scope:
    cookie = f"{SESSION_COOKIE_NAME}={client.cookies[SESSION_COOKIE_NAME]}"
    return {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": query.encode(),
        "headers": [(b"host", b"testserver"), (b"cookie", cookie.encode())],
        "client": ("testclient", 50000),
        "server": ("testserver", 80),
        "state": {},
    }


@pytest.mark.parametrize(
    ("path", "query", "reads"),
    [
        ("/api/assets", "tags=beach", "page"),
        ("/api/assets/facets", "facet=tags", "facets"),
        ("/api/assets/facets/columns", "facet=tags&facet=people", "facet_columns"),
    ],
)
def test_a_read_stops_when_its_page_has_gone(
    client: TestClient,
    library: Library,
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    query: str,
    reads: str,
) -> None:
    sign_in(client, "admin")
    ended: list[str] = []
    said: list[int] = []

    async def asked_and_left() -> None:
        reading, heard = asyncio.Event(), False

        async def endless(*_: Any, **__: Any) -> None:
            reading.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                ended.append(reads)
                raise

        monkeypatch.setattr(BrowseService, reads, endless)

        async def receive() -> Message:
            nonlocal heard
            if not heard:
                heard = True
                return {"type": "http.request", "body": b"", "more_body": False}
            await reading.wait()
            return {"type": "http.disconnect"}

        async def send(message: Message) -> None:
            if message["type"] == "http.response.start":
                said.append(message["status"])

        async with asyncio.timeout(10):
            await client.app(_scope(client, path, query), receive, send)

    assert client.portal is not None
    client.portal.call(asked_and_left)

    assert (ended, said) == ([reads], [ASKER_LEFT])
