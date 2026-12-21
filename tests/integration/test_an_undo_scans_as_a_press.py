# SPDX-License-Identifier: AGPL-3.0-or-later
"""Undo of copies removed from Sift scans their places as a press, in short writes."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pytest
from fastapi import FastAPI

from sift.kernel import wiring
from sift.slices import library_roots
from sift.wiring import file_actions
from sift.wiring.file_actions import Returning

pytestmark = pytest.mark.integration


class _Library:
    def __init__(self) -> None:
        self.pages: list[int] = []

    async def bring_back_many(self, files: Sequence[tuple[str, str]]) -> list[str | None]:
        self.pages.append(len(files))
        return ["removed" for _ in files]


class _Queue:
    def __init__(self) -> None:
        self.asked: list[dict[str, Any]] = []

    async def enqueue(self, job_type: str, shape: object, **how: Any) -> str:
        self.asked.append({"type": job_type, **how})
        return "scan"


async def test_the_scan_is_asked_for_by_whoever_pressed_undo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # With Scan turned off a scan nobody asked for is refused, and the Undo stopped half done.
    monkeypatch.setattr(file_actions, "BROUGHT_BACK_PER_WRITE", 2)
    app, library, queue = FastAPI(), _Library(), _Queue()
    wiring.provide(app, library_roots.SERVICE, library)
    wiring.provide(app, wiring.QUEUE, queue)
    places = [("root", f"a/{n}.jpg") for n in range(5)]

    brought = await Returning(app).bring_back(places, by="admin")

    assert brought == 5
    assert library.pages == [2, 2, 1]
    scans = [one for one in queue.asked if one["type"] == library_roots.SCAN]
    assert scans and all(one["requested_by"] == "admin" for one in scans)
