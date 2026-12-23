# SPDX-License-Identifier: AGPL-3.0-or-later
"""Saving a file whose folder stops answering ends rather than hanging the request, and a copy that
is only slow is never given up."""

from __future__ import annotations

import io
import os
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel import lanes, places
from sift.kernel.tests.silent_disk import ALLOWED, SilentDisk
from sift.slices.browse.tests.conftest import Library, sign_in
from sift.slices.browse.tests.test_save_to_device import _located_jpeg


@pytest.fixture
def saved(client: TestClient, library: Library) -> Path:
    sign_in(client, "admin")
    path = library.media / "clips" / "shared.mp4"
    _located_jpeg(path)
    return path


@pytest.fixture
def disks(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> Iterator[SilentDisk]:
    silent = SilentDisk(monkeypatch, library=library.media)
    yield silent
    silent.release()


@pytest.mark.parametrize("method", ["HEAD", "GET"])
@pytest.mark.parametrize("call", [(os, "open"), (io, "FileIO")], ids=["its ends", "its bytes"])
def test_a_save_whose_folder_stopped_answering_ends(
    client: TestClient,
    library: Library,
    saved: Path,
    disks: SilentDisk,
    method: str,
    call: tuple[object, str],
) -> None:
    module, name = call
    disks.hangs(module, name, about=saved)
    began = time.monotonic()
    answer = client.request(method, f"/api/assets/{library.shared}/save-to-device")
    assert answer.status_code == 404
    assert time.monotonic() - began < 5, "waited for the folder instead of giving up"
    assert lanes.stuck() == {"library": 1}


def test_a_slow_copy_that_keeps_moving_is_handed_over(
    client: TestClient,
    library: Library,
    saved: Path,
    disks: SilentDisk,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sift.kernel.storage_waits import Heard

    reads: list[float] = []

    def slowly(self: Heard, buffer: Any) -> int | None:
        with self._waited:
            time.sleep(ALLOWED * 0.6)
            reads.append(time.monotonic())
            return self._opened.readinto(buffer)

    monkeypatch.setattr(Heard, "readinto", slowly)
    answer = client.get(f"/api/assets/{library.shared}/save-to-device")
    assert answer.status_code == 200
    assert reads[-1] - reads[0] > ALLOWED, "the copy took longer than one answer may"
    assert len(places._plan_bytes(answer.content)) == 0
