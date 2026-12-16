# SPDX-License-Identifier: AGPL-3.0-or-later
"""A request as a tunnel hands it on from the internet, and the public address it comes to."""

from __future__ import annotations

from typing import Any

from sift.kernel.front_door import FRONT_DOOR
from sift.kernel.wiring import part_of_app

PUBLIC_HOST = "sift.example.com"


def open_to_outside(app: Any) -> None:
    """Name the public address on a running app, as saving the setting does."""
    part_of_app(app, FRONT_DOOR).host = PUBLIC_HOST


def from_outside(**more: str) -> dict[str, str]:
    """The headers of a request from the internet."""
    return {
        "host": PUBLIC_HOST,
        "x-forwarded-for": "203.0.113.9",
        "cf-connecting-ip": "203.0.113.9",
        "x-forwarded-proto": "https",
        **more,
    }
