# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file past Windows' limit is played, converted, dragged out and drawn as any other."""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.testclient import TestClient

from sift.kernel import (
    media_buffers,
    media_stills,
    mp4,
    places,
    places_kept,
    places_served,
    serving,
)
from sift.kernel.config import Settings
from sift.kernel.long_paths import (
    listed,
    open_whole,
    read_bytes,
    stat_whole,
    system_path,
    system_tree,
    write_bytes,
)
from sift.kernel.storage_waits import HeardPath, Waited
from sift.kernel.tests.test_places import _exif, _picture
from sift.slices.player.transcode import segment_args
from sift.testing.short_paths import long_paths_really_off

from .conftest import ANCIENT, Library, db_path, sign_in, write
from .test_transcode import spec

DEEP = "d" * 110

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="the limit is Windows' own")


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    """On Sift's own computer: only there is a drag told the path."""
    with TestClient(app, client=("127.0.0.1", 51234)) as running:
        yield running


@pytest.fixture
def off() -> Iterator[None]:
    with long_paths_really_off():
        yield


def _sunk(client: TestClient, library: Library, name: str) -> tuple[str, Path]:
    """The file moved into a folder past the limit, and its row with it."""
    asset_id = library.id_of(name)
    (near,) = (library.media / "clips").glob(f"{name}-*")
    rel_path = f"clips/{DEEP}/{DEEP}/{near.name}"
    deep = library.media / rel_path
    os.makedirs(system_tree(deep.parent))
    os.rename(near, system_path(deep))
    assert len(str(deep)) > 260
    change = "UPDATE asset_locations SET rel_path = ? WHERE asset_id = ?"
    write(db_path(client), [(change, (rel_path, asset_id))])
    return asset_id, deep


def test_it_is_streamed_dragged_and_named_in_its_ordinary_form(
    client: TestClient, library: Library, off: None
) -> None:
    sign_in(client)
    asset_id, deep = _sunk(client, library, "h264")
    body = read_bytes(deep)

    part = client.get(f"/api/assets/{asset_id}/stream", headers={"Range": "bytes=100-199"})
    assert (part.status_code, part.content) == (206, body[100:200])
    sent = client.get(f"/api/assets/{asset_id}/outgoing")
    assert (sent.status_code, sent.content) == (200, body)
    assert client.head(f"/api/assets/{asset_id}/outgoing").status_code == 200
    answer = client.get(f"/api/assets/{asset_id}/local-file")
    assert answer.json()["path"] == str(deep)
    assert "?" not in answer.text


def test_it_is_converted_for_a_browser_that_cannot_read_it(
    client: TestClient, library: Library, off: None
) -> None:
    sign_in(client)
    asset_id, deep = _sunk(client, library, "hevc")
    # Told whole: ffmpeg opens it by itself only where the PC has long paths on.
    assert system_tree(deep) in segment_args(spec(source=deep), settings=Settings())
    plan = client.post(f"/api/assets/{asset_id}/playback", json=ANCIENT)
    assert plan.status_code == 200, plan.text
    playlist = client.get(plan.json()["url"])
    assert playlist.status_code == 200, playlist.text
    lines = [line for line in playlist.text.splitlines() if line and not line.startswith("#")]
    segment = client.get(str(playlist.url.join(lines[0])))
    assert segment.status_code == 200 and len(segment.content) > 1000


def test_a_photograph_leaves_without_its_place(tmp_path: Path, off: None) -> None:
    deep = tmp_path / DEEP / DEEP / "a.jpg"
    os.makedirs(system_tree(deep.parent))
    with open_whole(deep, "wb") as writing:
        _picture().save(writing, "JPEG", exif=_exif())
    scratch = tmp_path / ("s" * 110) / ("s" * 110)

    waited = Waited()
    copy = places_kept.kept_copy(HeardPath(deep, waited), scratch)
    assert copy is not None and places.places_in(copy) == 0 and places.places_in(deep) == 1
    assert places_kept.kept_copy(deep, scratch) == copy
    assert not str(copy).startswith("\\\\?\\")
    assert places_served.blanks_for(deep, None) is not None
    assert media_stills._read(deep) == read_bytes(deep)
    assert places_served._whole(deep) == read_bytes(deep)
    taken = places.remove_places(deep, scratch)
    assert taken is not None and "?" not in str(taken)
    places.discard(taken)
    places_kept.sweep(scratch)
    assert listed(scratch) == []

    built = deep.with_name("built.jpg")
    with open_whole(built, "wb") as writing:
        writing.write(read_bytes(deep))
    assert places.remove_places_from_own(built) and places.places_in(built) == 0


async def test_a_picture_too_large_for_one_trip_is_sent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, off: None
) -> None:
    deep = tmp_path / DEEP / DEEP / "a.jpg"
    os.makedirs(system_tree(deep.parent))
    with open_whole(deep, "wb") as writing:
        _picture().save(writing, "JPEG")
    monkeypatch.setattr(serving, "SMALL_FILE_BYTES", 0)
    asked = Request({"type": "http", "method": "GET", "query_string": b"", "headers": []})
    sent = await serving.serve_file(asked, deep, media_type="image/jpeg", headers={})
    assert isinstance(sent, FileResponse) and sent.path == system_tree(deep)


def test_asking_for_the_size_leaves_no_question_open(tmp_path: Path) -> None:
    """What comes next may be another wait, and the drive owes nothing then."""
    picture = tmp_path / "a.jpg"
    picture.write_bytes(b"picture")
    waited = Waited()
    assert stat_whole(HeardPath(picture, waited)).st_size == len(b"picture")
    assert not waited.asking


def test_its_index_is_found(clips: dict[str, object], tmp_path: Path, off: None) -> None:
    deep = tmp_path / DEEP / DEEP / "a.mp4"
    os.makedirs(system_tree(deep.parent))
    with open_whole(deep, "wb") as writing:
        writing.write(read_bytes(clips["h264"].path))  # type: ignore[attr-defined]
    assert mp4.index_box(deep, os.stat(system_path(deep)).st_size) is not None


def test_raw_frames_are_read_from_a_deep_scratch_folder(tmp_path: Path, off: None) -> None:
    made = tmp_path / DEEP / DEEP / "frame.raw"
    os.makedirs(system_tree(made.parent))
    write_bytes(made, b"pixels")
    pixels = media_buffers.file_pixels(made, 6)
    assert pixels is not None and bytes(pixels) == b"pixels"
    assert media_buffers.file_pixels(made, 7) is None
