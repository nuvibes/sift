# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import Any

from sift.kernel.front_door import FRONT_DOOR
from sift.kernel.wiring import part_of_app

PUBLIC_HOST = "sift.example.com"


def open_to_outside(app: Any) -> None:
    part_of_app(app, FRONT_DOOR).host = PUBLIC_HOST


def from_outside(**more: str) -> dict[str, str]:
    return {
        "host": PUBLIC_HOST,
        "x-forwarded-for": "203.0.113.9",
        "cf-connecting-ip": "203.0.113.9",
        "x-forwarded-proto": "https",
        **more,
    }
