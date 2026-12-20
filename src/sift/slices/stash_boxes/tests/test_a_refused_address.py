# SPDX-License-Identifier: AGPL-3.0-or-later
"""A stash-box address the public-only rule refuses: refused when it is added, and said in a
sentence when a connection to it is refused."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from sift.kernel.public_net import UrlRejected
from sift.slices.stash_boxes.adapter import (
    Box,
    SessionFactory,
    StashBoxAdapter,
    StashBoxUnreachable,
)
from sift.slices.stash_boxes.tests.api_support import sign_in

A_BOX = Box(id="box-1", name="StashDB", endpoint="https://stashdb.example/graphql", api_key="k")


class _Refusing:
    """A session whose every connection the guard refuses, as the real connector does."""

    def _refuse(self, url: str, **_: Any) -> Any:
        raise UrlRejected("private", reason="private_address")

    post = _refuse
    get = _refuse


def _adapter() -> StashBoxAdapter:
    @asynccontextmanager
    async def open_session(**_: Any) -> AsyncIterator[_Refusing]:
        yield _Refusing()

    return StashBoxAdapter(cast("SessionFactory", open_session), clock=lambda: 1000.0)


async def test_a_refused_connection_is_a_sentence_naming_the_box() -> None:
    with pytest.raises(StashBoxUnreachable) as refused:
        await _adapter().search(A_BOX, "anybody")

    assert str(refused.value) == (
        "StashDB's address is on a private or local network, so Sift didn't ask it."
    )


async def test_a_refused_picture_is_a_missing_picture() -> None:
    assert await _adapter().picture(A_BOX, "https://stashdb.example/a.jpg") is None


@pytest.mark.integration
@pytest.mark.parametrize(
    ("endpoint", "said"),
    [
        (
            "http://192.168.1.20:9999/graphql",
            "That address is on a private or local network. Enter the stash-box's public address.",
        ),
        (
            "http://localhost:9999/graphql",
            "That address is on a private or local network. Enter the stash-box's public address.",
        ),
        (
            "ftp://stashdb.example/graphql",
            "That doesn't look like a web address. Enter one that starts with https://.",
        ),
        (
            "stashdb.example/graphql",
            "That doesn't look like a web address. Enter one that starts with https://.",
        ),
    ],
)
def test_an_address_the_rule_refuses_is_never_added(
    client: TestClient, endpoint: str, said: str
) -> None:
    sign_in(client, "admin")

    answer = client.post(
        "/api/stash-boxes", json={"name": "StashDB", "endpoint": endpoint, "api_key": None}
    )

    assert answer.status_code == 422
    assert answer.json()["detail"] == said
    assert client.get("/api/stash-boxes").json()["boxes"] == []
