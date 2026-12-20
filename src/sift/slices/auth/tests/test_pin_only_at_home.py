# SPDX-License-Identifier: AGPL-3.0-or-later
"""A PIN is answered only at home: never to a request the front door judges to be from outside."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from starlette.requests import Request

from sift.kernel.front_door import FRONT_DOOR, FrontDoor
from sift.kernel.wiring import SETTINGS, provide
from sift.slices.auth.router import _over_the_local_network

pytestmark = [pytest.mark.unit]


def _request(port: int, host: str = "localhost") -> Request:
    app = FastAPI()
    provide(app, SETTINGS, SimpleNamespace(cors_origins=(), outside_listener_port=5172))
    provide(app, FRONT_DOOR, FrontDoor(host="sift.example.com"))
    return Request(
        {
            "type": "http",
            "app": app,
            "client": ("127.0.0.1", 50000),
            "server": ("127.0.0.1", port),
            "headers": [(b"host", host.encode())],
        }
    )


def test_a_pin_is_answered_on_this_network_and_not_through_a_proxy_that_says_nothing() -> None:
    assert _over_the_local_network(_request(5171))
    # On the listener kept for a proxy, and at Sift's public name: both from this computer, with
    # no header a proxy would add.
    assert not _over_the_local_network(_request(5172))
    assert not _over_the_local_network(_request(5171, host="sift.example.com"))
