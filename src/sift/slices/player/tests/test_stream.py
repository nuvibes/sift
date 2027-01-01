# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
import importlib
import logging
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sift.kernel import lanes
from sift.kernel.access import Repository, Viewer
from sift.kernel.attention import Played
from sift.kernel.content import Asset, Location, identity_places
from sift.kernel.content.mounts import Storage
from sift.kernel.content.opened import OpenedFile
from sift.kernel.ids import new_id
from sift.slices.player import tuning
from sift.slices.player.tests.conftest import MODERN, Library, db_path, sign_in, write

pytestmark = [pytest.mark.integration]

_ROUTES = importlib.import_module("sift.slices.player.router")
_SERVICE = importlib.import_module("sift.slices.player.service")


# quirk: Windows' tasklist does not say which process started another, where Win32_Process does
_LISTING = (
    [
        "powershell.exe",
        "-NoProfile",
        "-Command",
        "Get-CimInstance Win32_Process | ForEach-Object "
        '{ "$($_.ProcessId) $($_.ParentProcessId) $($_.Name)" }',
    ]
    if sys.platform == "win32"
    else ["ps", "-o", "pid=,ppid=,comm=", "-e"]
)


def _own_ffmpeg_processes() -> int:
    try:
        listing = subprocess.run(
            _LISTING, capture_output=True, encoding="utf-8", errors="replace", check=False
        )
    except OSError as error:  # pragma: no cover
        pytest.skip(f"no process listing on this platform: {error}")

    children: dict[int, list[int]] = {}
    names: dict[int, str] = {}
    for line in listing.stdout.splitlines():
        parts = line.split(maxsplit=2)
        if len(parts) < 3:
            continue
        try:
            pid, parent = int(parts[0]), int(parts[1])
        except ValueError:
            continue
        name = parts[2]
        children.setdefault(parent, []).append(pid)
        names[pid] = name

    found = 0
    queue = [os.getpid()]
    while queue:
        current = queue.pop()
        if "ffmpeg" in names.get(current, ""):
            found += 1
        queue.extend(children.get(current, ()))
    return found


def test_a_playable_file_is_direct_played(client: TestClient, library: Library) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")

    response = client.post(f"/api/assets/{asset_id}/playback", json=MODERN)

    assert response.status_code == 200
    plan = response.json()
    assert plan["route"] == "direct"
    assert plan["url"].endswith("/stream")
    assert plan["streamable"] is True


def test_a_fallback_plan_converts_and_every_plan_is_one_line(
    client: TestClient, library: Library, caplog: pytest.LogCaptureFixture
) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    unsure = {**MODERN, "video_codecs": ["hevc"], "video_codecs_maybe": ["h264"]}
    blind = {**MODERN, "video_codecs": []}
    asked = f"/api/assets/{asset_id}/playback"

    with caplog.at_level(logging.INFO, logger="sift.slices.player.router"):
        plans = [
            client.post(asked, json=MODERN).json(),
            client.post(f"{asked}?fallback=true", json=MODERN).json(),
            client.post(asked, json=unsure).json(),
            client.post(asked, json=blind).json(),
        ]

    assert [plan["route"] for plan in plans] == ["direct", "transcode", "transcode", "transcode"]
    assert "/hls/index.m3u8?route=transcode" in plans[1]["url"]
    said = [record.msg for record in caplog.records if isinstance(record.msg, dict)]
    lines = [line for line in said if line.get("event") == "player.planned"]
    assert [(ln["reason"], ln["can_play"], ln["fallback"]) for ln in lines] == [
        ("plays", "yes", False),
        ("fallback", "yes", True),
        ("video_codec", "maybe", False),
        ("video_codec", "no", False),
    ]
    assert (lines[0]["asset_id"], lines[0]["vcodec"], lines[0]["container"]) == (
        asset_id,
        "h264",
        "mp4",
    )


@pytest.mark.parametrize("headers", [{}, {"range": "bytes=0-"}], ids=["whole", "range"])
@pytest.mark.parametrize(("kind", "heard"), [("video", True), ("image", False)])
def test_a_clip_read_is_heard_as_playing_and_a_picture_is_not(
    client: TestClient,
    library: Library,
    monkeypatch: pytest.MonkeyPatch,
    headers: dict[str, str],
    kind: str,
    heard: bool,
) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    write(db_path(client), [("UPDATE assets SET media_type = ? WHERE id = ?", (kind, asset_id))])
    played = Played(clock=lambda: 50.0)
    monkeypatch.setattr(_ROUTES, "PLAYED", played)

    assert client.get(f"/api/assets/{asset_id}/stream", headers=headers).status_code in (200, 206)
    assert (played.seconds_since() == 0.0) is heard


def test_direct_play_spawns_no_ffmpeg(client: TestClient, library: Library) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")

    before = _own_ffmpeg_processes()
    response = client.get(f"/api/assets/{asset_id}/stream")
    after = _own_ffmpeg_processes()

    assert response.status_code == 200
    assert after <= before, "direct play must never start a transcode"


def test_the_whole_file_comes_back_when_no_range_is_asked_for(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    source = next(library.media.glob("clips/h264-*.mp4"))

    response = client.get(f"/api/assets/{asset_id}/stream")

    assert response.status_code == 200
    assert response.headers["accept-ranges"] == "bytes"
    assert response.content == source.read_bytes()


def test_a_range_request_comes_back_as_206_with_exactly_those_bytes(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    source = next(library.media.glob("clips/h264-*.mp4"))
    body = source.read_bytes()

    response = client.get(f"/api/assets/{asset_id}/stream", headers={"Range": "bytes=100-199"})

    assert response.status_code == 206
    assert response.headers["content-range"] == f"bytes 100-199/{len(body)}"
    assert response.headers["content-length"] == "100"
    assert response.content == body[100:200]


def test_a_mid_file_range_is_served_from_the_middle(client: TestClient, library: Library) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    source = next(library.media.glob("clips/h264-*.mp4"))
    body = source.read_bytes()
    middle = len(body) // 2

    response = client.get(
        f"/api/assets/{asset_id}/stream", headers={"Range": f"bytes={middle}-{middle + 49}"}
    )

    assert response.status_code == 206
    assert response.content == body[middle : middle + 50]


def test_an_open_ended_range_runs_to_the_end_of_the_file(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    source = next(library.media.glob("clips/h264-*.mp4"))
    body = source.read_bytes()
    start = len(body) - 300

    response = client.get(f"/api/assets/{asset_id}/stream", headers={"Range": f"bytes={start}-"})

    assert response.status_code == 206
    assert response.headers["content-range"] == f"bytes {start}-{len(body) - 1}/{len(body)}"
    assert response.content == body[start:]


def test_a_suffix_range_returns_the_last_bytes(client: TestClient, library: Library) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    source = next(library.media.glob("clips/h264-*.mp4"))
    body = source.read_bytes()

    response = client.get(f"/api/assets/{asset_id}/stream", headers={"Range": "bytes=-128"})

    assert response.status_code == 206
    assert response.content == body[-128:]


def test_a_range_that_runs_past_the_end_is_clamped_rather_than_refused(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    source = next(library.media.glob("clips/h264-*.mp4"))
    size = source.stat().st_size

    response = client.get(
        f"/api/assets/{asset_id}/stream", headers={"Range": f"bytes=0-{size + 10_000}"}
    )

    assert response.status_code == 206
    assert response.headers["content-range"] == f"bytes 0-{size - 1}/{size}"


def test_a_range_starting_past_the_end_is_refused_with_416(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    size = next(library.media.glob("clips/h264-*.mp4")).stat().st_size

    response = client.get(
        f"/api/assets/{asset_id}/stream", headers={"Range": f"bytes={size + 1}-{size + 100}"}
    )

    assert response.status_code == 416
    assert response.headers["content-range"] == f"bytes */{size}"


def test_a_malformed_range_gets_the_whole_file(client: TestClient, library: Library) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")

    response = client.get(f"/api/assets/{asset_id}/stream", headers={"Range": "kilobytes=1-2"})

    assert response.status_code == 200


def test_streamed_bytes_are_never_cached_anywhere_but_the_asking_browser(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    response = client.get(f"/api/assets/{library.id_of('h264')}/stream")
    assert response.headers["cache-control"] == "private, no-cache"


def test_a_file_whose_bytes_have_gone_reads_as_missing(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    next(library.media.glob("clips/h264-*.mp4")).unlink()

    assert client.get(f"/api/assets/{asset_id}/stream").status_code == 404


def test_an_open_ended_range_is_answered_with_a_bounded_piece_of_the_file(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tuning, "MAX_OPEN_RANGE_BYTES", 1024)
    sign_in(client)
    asset_id = library.id_of("h264")

    response = client.get(f"/api/assets/{asset_id}/stream", headers={"Range": "bytes=0-"})

    assert response.status_code == 206
    assert int(response.headers["content-length"]) == 1024
    assert response.headers["content-range"].startswith("bytes 0-1023/")
    assert len(response.content) == 1024


def test_a_range_that_names_both_ends_is_answered_in_full(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tuning, "MAX_OPEN_RANGE_BYTES", 16)
    sign_in(client)

    response = client.get(
        f"/api/assets/{library.id_of('h264')}/stream", headers={"Range": "bytes=0-4095"}
    )

    assert int(response.headers["content-length"]) == 4096


def test_the_last_bytes_of_a_file_are_answered_in_full(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tuning, "MAX_OPEN_RANGE_BYTES", 16)
    sign_in(client)

    response = client.get(
        f"/api/assets/{library.id_of('h264')}/stream", headers={"Range": "bytes=-500"}
    )

    assert int(response.headers["content-length"]) == 500


def _repair(client: TestClient, asset_id: str, body: bytes) -> Path:
    cache_dir = Path(client.app.state.settings.cache_dir)  # type: ignore[attr-defined]
    relative = f"re/pa/{asset_id}-remux.mp4"
    repaired = cache_dir / relative
    repaired.parent.mkdir(parents=True, exist_ok=True)
    repaired.write_bytes(body)
    write(
        db_path(client),
        [
            (
                "INSERT INTO derivatives"
                " (id, asset_id, kind, rel_cache_path, params, size_bytes, created_at)"
                " VALUES (?, ?, 'remux', ?, '{}', ?, 1)",
                (new_id(), asset_id, relative, len(body)),
            )
        ],
    )
    return repaired


def test_a_repaired_copy_is_served_instead_of_the_original(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    body = b"repaired-bytes-standing-in-for-a-remuxed-file"
    _repair(client, asset_id, body)

    response = client.get(f"/api/assets/{asset_id}/stream")

    assert response.status_code == 200
    assert response.content == body


def test_a_repaired_copy_is_announced_as_mp4_whatever_the_original_was(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("hevc_mkv")
    _repair(client, asset_id, b"repaired")

    response = client.get(f"/api/assets/{asset_id}/stream")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("video/mp4")


def test_a_range_request_reads_from_the_repaired_copy(client: TestClient, library: Library) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    body = bytes(range(256)) * 4
    _repair(client, asset_id, body)

    response = client.get(f"/api/assets/{asset_id}/stream", headers={"Range": "bytes=10-19"})

    assert response.status_code == 206
    assert response.content == body[10:20]
    assert response.headers["content-range"] == f"bytes 10-19/{len(body)}"


def test_without_a_repaired_copy_the_original_is_still_served(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    original = (library.media / "clips").glob("h264-*")

    response = client.get(f"/api/assets/{asset_id}/stream")

    assert response.status_code == 200
    assert response.content == next(original).read_bytes()


@pytest.mark.parametrize("headers", [{}, {"range": "bytes=0-"}], ids=["whole", "range"])
def test_a_stream_gives_way_on_its_storage_while_its_bytes_are_read_and_says_slow_first_bytes(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch, headers: dict[str, str]
) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    marks: list[str] = []
    said: list[dict[str, object]] = []

    class Lanes:
        StoppedAnswering = lanes.StoppedAnswering
        answer = staticmethod(lanes.answer)

        @staticmethod
        @contextlib.asynccontextmanager
        async def watching(path: Path) -> AsyncIterator[None]:
            marks.append("open")
            yield
            marks.append("closed")

        @staticmethod
        def storage_for(path: Path) -> Storage:
            return Storage(key="C:\\", remote=False)

    class Log:
        @staticmethod
        def info(event: str, **fields: object) -> None:
            said.append({"event": event, **fields})

    monkeypatch.setattr(_ROUTES, "lanes", Lanes)
    monkeypatch.setattr(_ROUTES, "log", Log)
    monkeypatch.setattr(_SERVICE, "lanes", Lanes)
    monkeypatch.setattr(_SERVICE, "log", Log)
    monkeypatch.setattr(_SERVICE, "SLOW_FIRST_BYTES_SECONDS", 0.0)
    monkeypatch.setattr(lanes, "looked_at", lambda _path: marks.append("asked"))
    checked = identity_places.Places.open_to_watch

    async def slow_check(self: identity_places.Places, location: Location) -> OpenedFile:
        await asyncio.sleep(0.05)
        return await checked(self, location)

    monkeypatch.setattr(identity_places.Places, "open_to_watch", slow_check)
    allowed = Repository.open_asset

    async def slow_answer(self: Repository, viewer: Viewer, asset_id: str) -> Asset | None:
        await asyncio.sleep(0.05)
        return await allowed(self, viewer, asset_id)

    monkeypatch.setattr(Repository, "open_asset", slow_answer)

    assert client.get(f"/api/assets/{asset_id}/stream", headers=headers).status_code in (200, 206)

    assert marks == ["asked", "open", "closed"]
    (slow,) = [one for one in said if one["event"] == "player.stream_slow"]
    parts = [float(str(slow[name])) for name in ("found_ms", "open_ms", "read_ms")]
    assert slow["remote"] is False and min(parts) >= 0
    assert abs(sum(parts) - float(str(slow["first_bytes_ms"]))) < 1
    steps = [float(str(slow[name])) for name in ("access_ms", "derivative_ms", "locate_ms")]
    assert min(steps) >= 0 and min(steps[0], steps[2]) >= 40 and parts[1] >= 50
    assert abs(sum(steps) - parts[0]) <= 0.2


def test_a_stream_with_quick_first_bytes_says_nothing(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client)
    said: list[str] = []
    monkeypatch.setattr(_ROUTES.log, "info", lambda event, **_: said.append(event))
    monkeypatch.setattr(_SERVICE, "SLOW_FIRST_BYTES_SECONDS", 60.0)

    response = client.get(f"/api/assets/{library.id_of('h264')}/stream")

    assert response.status_code == 200 and "player.stream_slow" not in said


async def test_a_watched_stream_says_its_first_bytes_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    said: list[object] = []
    monkeypatch.setattr(_SERVICE, "said_if_slow", lambda _path, marks: said.append(marks))

    async def chunks() -> AsyncIterator[bytes]:
        yield b"a"
        yield b"b"

    marks = _SERVICE.OpenMarks(0.0, 0.0, 0.0, 0.0, 0.0)
    out = [chunk async for chunk in _SERVICE.watched(tmp_path / "f.mp4", chunks(), marks)]
    assert out == [b"a", b"b"]
    assert said == [marks]
