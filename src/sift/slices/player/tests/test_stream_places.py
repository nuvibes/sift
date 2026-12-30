# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the stream, the rendition and a segment send somebody who is not an admin: never a place.

An admin is sent the file as it is. Anybody else is sent it with every place blanked where it lies
(same length, so a range still means what it meant), or the door's copy where a blank would change
the length, or a 422 where nobody can say the file carries none. A long send asks again who is
asking, and stops when the answer changes.
"""

from __future__ import annotations

import asyncio
import importlib
import io
import struct
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sift.kernel import places, places_kept, places_served
from sift.kernel.tests.silent_disk import SilentDisk
from sift.kernel.tests.test_places import _FTYP, _XYZ, _box, _exif, _picture, _png, _text
from sift.slices.player import tuning
from sift.slices.player.router_common import _player
from sift.slices.player.service import Segment
from sift.slices.player.tests.conftest import Library, db_path, share, sign_in, write

pytestmark = [pytest.mark.integration]

player_router = importlib.import_module("sift.slices.player.router")


def _gps_jpeg() -> bytes:
    out = io.BytesIO()
    _picture().save(out, format="JPEG", exif=_exif(), quality=90)
    return out.getvalue()


def _placed_mp4() -> bytes:
    return _FTYP + _box(b"moov", _box(b"udta", _XYZ)) + _box(b"mdat", bytes(range(256)) * 64)


def _placed(path: Path, data: bytes) -> Path:
    path.write_bytes(data)
    places_served.forget()
    return path


def _held(data: bytes) -> int:
    return len(places._plan_bytes(data))


def _the_file(library: Library) -> tuple[str, Path]:
    return library.id_of("h264"), next(library.media.glob("clips/h264-*.mp4"))


def _as_guest(client: TestClient, asset_id: str) -> str:
    guest = sign_in(client, "guest")
    share(client, asset_id, guest)
    return guest


@pytest.mark.parametrize("data", [_gps_jpeg(), _placed_mp4()], ids=["jpeg", "mp4"])
def test_a_guest_is_streamed_the_file_with_its_place_blanked_at_its_own_length(
    client: TestClient, library: Library, data: bytes
) -> None:
    asset_id, path = _the_file(library)
    _placed(path, data)
    assert _held(data)
    _as_guest(client, asset_id)

    whole = client.get(f"/api/assets/{asset_id}/stream")
    first = client.get(f"/api/assets/{asset_id}/stream", headers={"Range": "bytes=0-99"})
    rest = client.get(f"/api/assets/{asset_id}/stream", headers={"Range": "bytes=100-"})

    assert whole.status_code == 200
    assert len(whole.content) == len(data)
    assert _held(whole.content) == 0
    assert first.status_code == rest.status_code == 206
    assert first.content + rest.content == whole.content
    assert path.read_bytes() == data, "the original was changed"


def test_an_admin_is_streamed_the_file_as_it_is(client: TestClient, library: Library) -> None:
    asset_id, path = _the_file(library)
    data = _placed(path, _gps_jpeg()).read_bytes()
    sign_in(client, "admin")

    assert client.get(f"/api/assets/{asset_id}/stream").content == data


def test_a_place_that_changes_the_length_is_streamed_as_the_doors_copy(
    client: TestClient, library: Library
) -> None:
    asset_id, path = _the_file(library)
    data = _png(_text("GPSPosition", b"48.8577 2.2945"))
    _placed(path, data)
    _as_guest(client, asset_id)

    sent = client.get(f"/api/assets/{asset_id}/stream")

    assert sent.status_code == 200
    assert _held(sent.content) == 0
    assert len(sent.content) < len(data)
    outgoing = Path(client.app.state.settings.cache_dir) / places.OUTGOING_FOLDER  # type: ignore[attr-defined]
    assert not any(outgoing.glob("unplaced-*/*")), "the copy was left behind"


def test_asking_again_and_again_keeps_one_copy_of_the_file(
    client: TestClient, library: Library
) -> None:
    """However often it is asked for, a bad range included, a version of a file costs one copy."""
    asset_id, path = _the_file(library)
    _placed(path, _png(_text("GPSPosition", b"48.8577 2.2945")))
    _as_guest(client, asset_id)

    for _ in range(20):
        bad = client.get(f"/api/assets/{asset_id}/stream", headers={"range": "bytes=999999-"})
        assert bad.status_code == 416
        assert client.get(f"/api/assets/{asset_id}/stream").status_code == 200

    outgoing = Path(client.app.state.settings.cache_dir) / places.OUTGOING_FOLDER  # type: ignore[attr-defined]
    assert len([one for one in outgoing.rglob("*") if one.is_file()]) == 1


def test_a_doors_copy_removed_before_it_opens_is_not_found_and_made_again_when_next_asked(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    asset_id, path = _the_file(library)
    data = _placed(path, _png(_text("GPSPosition", b"48.8577 2.2945"))).read_bytes()
    _as_guest(client, asset_id)
    kept_copy = places_kept.kept_copy

    def removed_once_kept(source: Path, scratch: Path) -> Path | None:
        copy = kept_copy(source, scratch)
        assert copy is not None
        copy.unlink()
        return copy

    with monkeypatch.context() as patched:
        patched.setattr(places_kept, "kept_copy", removed_once_kept)
        refused = client.get(f"/api/assets/{asset_id}/stream")
    assert refused.status_code == 404
    assert refused.json()["detail"] == "Sift couldn't find this file."

    sent = client.get(f"/api/assets/{asset_id}/stream")
    assert sent.status_code == 200
    assert 0 < len(sent.content) < len(data)
    assert _held(sent.content) == 0


def test_a_doors_copy_whose_drive_stops_answering_is_given_up(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The copy is asked of its drive as a stream's reads are: refused, never waited for."""
    asset_id, path = _the_file(library)
    _placed(path, _png(_text("GPSPosition", b"48.8577 2.2945")))
    _as_guest(client, asset_id)
    disk = SilentDisk(monkeypatch, library=path.parent)
    try:
        disk.hangs(places, "remove_places", about=path)
        began = time.monotonic()
        refused = client.get(f"/api/assets/{asset_id}/stream")
        assert (refused.status_code, refused.json()["detail"]) == (
            404,
            "Sift couldn't find this file.",
        )
        assert time.monotonic() - began < 4, "it was waited for"
    finally:
        client.portal.call(disk.answers)  # type: ignore[union-attr]


def test_a_file_nobody_can_read_far_enough_is_refused_to_a_guest_and_not_to_an_admin(
    client: TestClient, library: Library
) -> None:
    asset_id, path = _the_file(library)
    data = _FTYP + _box(b"moov", struct.pack(">I", 4) + b"udta")
    _placed(path, data)
    _as_guest(client, asset_id)

    assert client.get(f"/api/assets/{asset_id}/stream").status_code == 422
    sign_in(client, "admin")
    assert client.get(f"/api/assets/{asset_id}/stream").content == data


def test_a_file_with_no_place_reaches_a_guest_unchanged(
    client: TestClient, library: Library
) -> None:
    asset_id, path = _the_file(library)
    data = path.read_bytes()
    _as_guest(client, asset_id)

    assert client.get(f"/api/assets/{asset_id}/stream").content == data


def test_a_long_send_stops_when_its_guest_is_turned_off(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    asset_id, path = _the_file(library)
    data = bytes(range(256)) * 4096
    _placed(path, data)
    guest = _as_guest(client, asset_id)
    monkeypatch.setattr(tuning, "STREAM_CHUNK_BYTES", 64 * 1024)
    monkeypatch.setattr(tuning, "RECHECK_BYTES", 128 * 1024)
    asked: list[bool] = []
    allowed = player_router._still_allowed

    async def turned_off_after_the_first_ask(*args: object) -> bool:
        if asked:
            await asyncio.to_thread(
                write, db_path(client), [("UPDATE users SET disabled = 1 WHERE id = ?", (guest,))]
            )
        asked.append(bool(await allowed(*args)))
        return asked[-1]

    monkeypatch.setattr(player_router, "_still_allowed", turned_off_after_the_first_ask)

    with client.stream("GET", f"/api/assets/{asset_id}/stream") as sent:
        got = b"".join(sent.iter_bytes()) if sent.status_code == 200 else b""

    assert asked == [True, False]
    assert 0 < len(got) < len(data), "the send ran on after its guest was turned off"


def test_a_long_send_stops_when_the_file_is_taken_back(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    asset_id, path = _the_file(library)
    data = bytes(range(256)) * 4096
    _placed(path, data)
    _as_guest(client, asset_id)
    monkeypatch.setattr(tuning, "STREAM_CHUNK_BYTES", 64 * 1024)
    monkeypatch.setattr(tuning, "RECHECK_BYTES", 128 * 1024)

    async def taken_back(*_args: object) -> bool:
        await asyncio.to_thread(
            write, db_path(client), [("DELETE FROM acl_grants WHERE object_id = ?", (asset_id,))]
        )
        return bool(await allowed(*_args))

    allowed = player_router._still_allowed
    monkeypatch.setattr(player_router, "_still_allowed", taken_back)

    with client.stream("GET", f"/api/assets/{asset_id}/stream") as sent:
        got = b"".join(sent.iter_bytes())

    assert 0 < len(got) < len(data)


def test_a_rendition_holding_a_place_reaches_nobody_with_it(
    client: TestClient, library: Library
) -> None:
    asset_id, _path = _the_file(library)
    cache_dir = Path(client.app.state.settings.cache_dir)  # type: ignore[attr-defined]
    relative = f"re/nd/{asset_id}/rendition.jpg"
    made = cache_dir / relative
    made.parent.mkdir(parents=True, exist_ok=True)
    data = _gps_jpeg()
    _placed(made, data)
    write(
        db_path(client),
        [
            (
                "INSERT INTO derivatives"
                " (id, asset_id, kind, rel_cache_path, params, size_bytes, created_at)"
                " VALUES ('01HX00000000000000000000R1', ?, 'rendition', ?, '{}', ?, 1)",
                (asset_id, relative, len(data)),
            )
        ],
    )
    for role in ("guest", "admin"):
        if role == "guest":
            _as_guest(client, asset_id)
        else:
            sign_in(client, "admin")
        sent = client.get(f"/api/assets/{asset_id}/rendition")
        assert sent.status_code == 200
        assert _held(sent.content) == 0
        assert len(sent.content) == len(data)
        again = client.get(
            f"/api/assets/{asset_id}/rendition", headers={"If-None-Match": sent.headers["etag"]}
        )
        assert again.status_code == 304


def test_a_segment_holding_a_place_is_sent_without_it(tmp_path: Path) -> None:

    from sift.slices.player.router_hls import _place_free

    segment = _placed(tmp_path / "init.mp4", _placed_mp4())
    plain = _placed(tmp_path / "0.m4s", _FTYP + _box(b"mdat", bytes(64)))

    sent = asyncio.run(_place_free(segment))
    assert sent is not None
    assert _held(sent) == 0
    assert asyncio.run(_place_free(plain)) is None


class _OneSegment:
    """The player, answering every segment with one file made for this request alone."""

    def __init__(self, path: Path) -> None:
        self.path = path

    async def segment(self, *_args: object, **_kwargs: object) -> Segment:
        return Segment(path=self.path, cached=False, ephemeral=True)


def _segment_for_a_guest(client: TestClient, library: Library, tmp_path: Path) -> tuple[str, Path]:
    asset_id = library.id_of("hevc")
    made = _placed(tmp_path / "made.m4s", _placed_mp4())
    client.app.dependency_overrides[_player] = lambda: _OneSegment(made)  # type: ignore[attr-defined]
    _as_guest(client, asset_id)
    return asset_id, made


def test_a_guest_is_sent_a_segment_without_its_place_and_the_one_made_for_them_goes(
    client: TestClient, library: Library, tmp_path: Path
) -> None:
    asset_id, made = _segment_for_a_guest(client, library, tmp_path)

    sent = client.get(f"/api/assets/{asset_id}/hls/0{tuning.SEGMENT_SUFFIX}")

    assert sent.status_code == 200
    assert sent.headers["content-type"] == tuning.SEGMENT_MIME
    assert _held(sent.content) == 0
    assert len(sent.content) > 0
    assert not made.exists()


def test_a_segment_nobody_can_say_is_free_of_a_place_reaches_no_guest(
    client: TestClient, library: Library, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asset_id, made = _segment_for_a_guest(client, library, tmp_path)

    def unreadable(_path: Path) -> bytes | None:
        raise places.CannotRemovePlaces("tables past the end")

    monkeypatch.setattr(places_served, "sent_instead", unreadable)

    sent = client.get(f"/api/assets/{asset_id}/hls/0{tuning.SEGMENT_SUFFIX}")

    assert sent.status_code == 404
    assert not made.exists()


def test_a_file_gone_while_its_places_are_read_is_not_found_for_a_guest(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    asset_id, _path = _the_file(library)
    _as_guest(client, asset_id)

    def gone(*_args: object) -> object:
        raise FileNotFoundError("removed underneath the read")

    monkeypatch.setattr(places_served, "blanks_for", gone)

    assert client.get(f"/api/assets/{asset_id}/stream").status_code == 404
