# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a guest is sent waits on the check for a place; a folder that stops answering ends it."""

from __future__ import annotations

import io
import os
import time

import pytest
from fastapi.testclient import TestClient

from sift.kernel import lanes
from sift.kernel.tests.silent_disk import SilentDisk
from sift.slices.player.tests.conftest import Library
from sift.slices.player.tests.test_stream_places import _as_guest, _placed, _placed_mp4, _the_file

pytestmark = [pytest.mark.integration]


def test_a_stream_whose_place_check_goes_unanswered_ends(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    asset_id, path = _the_file(library)
    _placed(path, _placed_mp4())
    _as_guest(client, asset_id)
    disks = SilentDisk(monkeypatch, library=library.media)
    disks.hangs(os, "open", about=path)
    began = time.monotonic()
    try:
        assert client.get(f"/api/assets/{asset_id}/stream").status_code == 404
        assert time.monotonic() - began < 5, "waited for the folder instead of giving up"
        assert lanes.stuck() == {"library": 1}
    finally:
        disks.release()


def test_a_folder_that_stops_answering_once_the_file_is_open_reads_as_the_file_not_found(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The check opens the file again for itself, and only that open hangs here."""
    asset_id, path = _the_file(library)
    _placed(path, _placed_mp4())
    _as_guest(client, asset_id)
    disks = SilentDisk(monkeypatch, library=library.media)
    disks.hangs(io, "FileIO", about=path)
    try:
        refused = client.get(f"/api/assets/{asset_id}/stream")
        assert lanes.stuck() == {"library": 1}, "the check was not reached"
    finally:
        disks.release()

    assert refused.status_code == 404
    assert refused.json()["detail"] == "Sift couldn't find this file."
