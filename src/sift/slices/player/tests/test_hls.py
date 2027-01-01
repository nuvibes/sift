# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import importlib
import json
import subprocess
import tempfile
import time
from pathlib import Path
from typing import cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.attention import Played
from sift.kernel.config import Settings
from sift.kernel.ids import new_id
from sift.kernel.jobs import DEFAULT_PRIORITY, PRESSED_PRIORITY
from sift.kernel.mp4 import NEEDS_REPAIR_BYTES
from sift.kernel.wiring import QUEUE, part_of_app
from sift.slices.player import policy, tuning
from sift.slices.player.tests.conftest import (
    _EPOCH,
    _INSERT_ASSET,
    _INSERT_LOCATION,
    ANCIENT,
    CLIP_SECONDS,
    MODERN,
    NO_MATROSKA,
    Library,
    db_path,
    read,
    share,
    sign_in,
    write,
)

pytestmark = [pytest.mark.integration]

_ROUTES = importlib.import_module("sift.slices.player.router")
_HLS = importlib.import_module("sift.slices.player.router_hls")

_SERVICE = importlib.import_module("sift.slices.player.service")


@pytest.fixture
def renders(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    made: list[list[str]] = []
    real = _SERVICE.segment_args

    def recorded(spec: object, *, settings: Settings) -> list[str]:
        argv: list[str] = real(spec, settings=settings)
        made.append(argv)
        return argv

    monkeypatch.setattr(_SERVICE, "segment_args", recorded)
    return made


def _option(argv: list[str], name: str) -> str:
    return argv[argv.index(name) + 1]


def _plan(
    client: TestClient, asset_id: str, capabilities: dict[str, list[str]]
) -> dict[str, object]:
    response = client.post(f"/api/assets/{asset_id}/playback", json=capabilities)
    assert response.status_code == 200
    return response.json()  # type: ignore[no-any-return]


def test_a_browser_that_cannot_decode_the_codec_is_sent_to_hls(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    plan = _plan(client, library.id_of("hevc"), ANCIENT)

    assert plan["route"] == "transcode"
    assert "/hls/index.m3u8" in str(plan["url"])
    assert "route=transcode" in str(plan["url"])


def _unread_row(client: TestClient, library: Library, *, mime: str) -> str:
    asset_id = new_id()
    write(
        db_path(client),
        [
            (
                _INSERT_ASSET,
                (
                    asset_id,
                    f"digest-{asset_id}",
                    mime,
                    None,
                    None,
                    None,
                    None,
                    1024,
                    None,
                    None,
                    None,
                    "unread.bin",
                    _EPOCH,
                    None,
                    None,
                    None,
                ),
            ),
            (
                _INSERT_LOCATION,
                (
                    new_id(),
                    asset_id,
                    library.root,
                    library.folder,
                    "clips/unread.bin",
                    "unread.bin",
                    _EPOCH,
                    _EPOCH,
                ),
            ),
        ],
    )
    return asset_id


def _reads_queued_for(client: TestClient, asset_id: str) -> int:
    rows = read(
        db_path(client),
        "SELECT COUNT(*) AS queued FROM jobs "
        "WHERE type = 'probe' AND state IN ('queued','running') "
        "AND json_extract(payload, '$.asset_id') = ?",
        (asset_id,),
    )
    return int(rows[0]["queued"])


def test_a_file_nobody_has_read_is_answered_as_unread_and_the_read_is_queued(
    idle_workers: None, client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = _unread_row(client, library, mime="video/x-matroska")

    plan = _plan(client, asset_id, NO_MATROSKA)

    assert plan["route"] == "unread"
    assert "hasn't processed" in str(plan["reason"])
    assert plan["qualities"] == []
    assert _reads_queued_for(client, asset_id) == 1

    _plan(client, asset_id, NO_MATROSKA)
    assert _reads_queued_for(client, asset_id) == 1, "a second press does not queue a second read"


def test_a_read_that_cannot_be_queued_is_logged_and_the_answer_is_still_unread(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client)
    asset_id = _unread_row(client, library, mime="video/x-matroska")
    queue = part_of_app(cast("FastAPI", client.app), QUEUE)

    async def refusing(*_: object, **__: object) -> str:
        raise RuntimeError("the queue is closed")

    monkeypatch.setattr(queue, "enqueue", refusing)

    plan = _plan(client, asset_id, NO_MATROSKA)

    assert plan["route"] == "unread"
    assert _reads_queued_for(client, asset_id) == 0


def test_a_read_already_waiting_behind_a_scan_is_raised_rather_than_skipped(
    idle_workers: None, client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = _unread_row(client, library, mime="video/x-matroska")
    write(
        db_path(client),
        [
            (
                "INSERT INTO jobs (id, type, state, priority, payload, created_at, updated_at) "
                "VALUES (?, 'probe', 'queued', ?, ?, 1, 1)",
                (new_id(), DEFAULT_PRIORITY, json.dumps({"asset_id": asset_id})),
            )
        ],
    )

    _plan(client, asset_id, NO_MATROSKA)

    waiting = read(
        db_path(client),
        "SELECT priority FROM jobs WHERE type = 'probe' "
        "AND json_extract(payload, '$.asset_id') = ?",
        (asset_id,),
    )
    assert [int(row["priority"]) for row in waiting] == [PRESSED_PRIORITY]


def test_a_file_the_read_gave_up_on_says_why_and_is_not_read_again(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = _unread_row(client, library, mime="video/x-matroska")
    write(
        db_path(client),
        [
            (
                "INSERT INTO file_verdicts (asset_id, product, code, reason, transient, at)"
                " VALUES (?, 'probe', 'not_decodable', 'this file could not be read as video', 0, 1)",
                (asset_id,),
            )
        ],
    )

    plan = _plan(client, asset_id, NO_MATROSKA)

    assert plan["route"] == "unread"
    assert (
        plan["reason"]
        == "Sift couldn't open the file. Details: this file could not be read as video"
    )
    assert _reads_queued_for(client, asset_id) == 0


def test_a_format_sift_leaves_out_is_said_in_a_box_the_browser_opens_too(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = _unread_row(client, library, mime="video/x-matroska")
    said = "This version of Sift doesn't support the Dirac format."
    write(
        db_path(client),
        [
            (
                "INSERT INTO file_verdicts (asset_id, product, code, reason, transient, at)"
                " VALUES (?, 'probe', 'format_not_processed', ?, 0, 1)",
                (asset_id, said),
            )
        ],
    )

    plan = _plan(client, asset_id, {**NO_MATROSKA, "containers": ["mp4", "mkv", "webm"]})

    assert (plan["route"], plan["reason"]) == ("unread", said)
    assert _reads_queued_for(client, asset_id) == 0


def test_a_reason_already_said_whole_is_not_said_again_as_its_details(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = _unread_row(client, library, mime="video/x-matroska")
    said = "This version of Sift doesn't support the CineForm format."
    write(
        db_path(client),
        [
            (
                "INSERT INTO file_verdicts (asset_id, product, code, reason, transient, at)"
                " VALUES (?, 'probe', 'format_not_processed', ?, 0, 1)",
                (asset_id, said),
            )
        ],
    )
    assert _plan(client, asset_id, NO_MATROSKA)["reason"] == said


def test_a_tools_own_words_about_a_file_reach_only_an_admin(
    client: TestClient, library: Library
) -> None:
    asset_id = _unread_row(client, library, mime="video/x-matroska")
    told = "ffprobe failed: C:/library/private/clip.mkv: Invalid data"
    write(
        db_path(client),
        [
            (
                "INSERT INTO file_verdicts (asset_id, product, code, reason, transient, at)"
                " VALUES (?, 'probe', 'not_decodable', ?, 0, 1)",
                (asset_id, told),
            )
        ],
    )
    guest = sign_in(client, "guest", who="shown")
    share(client, asset_id, guest)
    assert told not in str(_plan(client, asset_id, NO_MATROSKA)["reason"])
    sign_in(client)
    assert told in str(_plan(client, asset_id, NO_MATROSKA)["reason"])


def test_an_unread_file_in_a_box_the_browser_opens_plays_as_it_is(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = _unread_row(client, library, mime="video/mp4")

    plan = _plan(client, asset_id, MODERN)

    assert plan["route"] == "direct"
    assert str(plan["url"]).endswith("/stream")
    assert _reads_queued_for(client, asset_id) == 0, "a file that plays as it is needs no hurry"


def _copies_queued_for(client: TestClient, asset_id: str) -> int:
    rows = read(
        db_path(client),
        "SELECT COUNT(*) AS queued FROM jobs "
        "WHERE type = 'remux' AND state IN ('queued','running') "
        "AND json_extract(payload, '$.asset_id') = ?",
        (asset_id,),
    )
    return int(rows[0]["queued"])


def test_a_container_problem_converts_now_and_asks_for_a_copy_for_next_time(
    idle_workers: None, client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("hevc_mkv")

    plan = _plan(client, asset_id, NO_MATROSKA)

    assert plan["route"] == "transcode", "the first viewing cannot wait for a whole-file copy"
    assert _copies_queued_for(client, asset_id) == 1, (
        "no repackaged copy was asked for, so the second viewing would convert as well"
    )


def test_asking_twice_does_not_queue_two_copies_of_the_same_file(
    idle_workers: None, client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("hevc_mkv")

    for _ in range(3):
        _plan(client, asset_id, NO_MATROSKA)

    queued = _copies_queued_for(client, asset_id)
    assert queued == 1, f"{queued} copies of one file were queued"


def test_an_hdr_file_is_mapped_to_an_ordinary_picture_on_the_shipped_ffmpeg(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    plan = _plan(client, library.id_of("hdr"), ANCIENT)
    assert plan["route"] == "transcode"
    assert "HDR" in str(plan["reason"])

    body = client.get(str(plan["url"])).text
    first = next(line for line in body.splitlines() if line.startswith("/api/") and ".m4s" in line)
    init = body.split('URI="')[1].split('"')[0]
    segment = client.get(first)
    assert segment.status_code == 200, segment.text
    with tempfile.TemporaryDirectory() as scratch:
        joined = Path(scratch) / "first.mp4"
        joined.write_bytes(client.get(init).content + segment.content)
        probed = subprocess.run(
            [
                str(Settings().ffprobe_path),
                "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=pix_fmt,color_transfer",
                "-of", "default=noprint_wrappers=1", str(joined),
            ],
            capture_output=True, encoding="utf-8", check=True,
        )  # fmt: skip
    assert "pix_fmt=yuv420p" in probed.stdout
    assert "color_transfer=bt709" in probed.stdout


def test_the_plan_is_carried_all_the_way_to_the_segment(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    plan = _plan(client, library.id_of("hevc_mkv"), NO_MATROSKA)
    route = str(plan["route"])

    playlist_url = str(plan["url"])
    assert f"route={route}" in playlist_url, "the plan must be in the URL the player is handed"

    body = client.get(playlist_url).text
    segment_urls = [line for line in body.splitlines() if line.startswith("/api/")]
    assert segment_urls, "the playlist listed no segments"
    assert all(f"route={route}" in url for url in segment_urls), (
        "every segment URL must carry the plan, or the segment is built under a different one"
    )
    assert 'URI="' in body and f"route={route}" in body.split('URI="')[1].split('"')[0]


def test_a_segment_is_asked_for_in_the_share_of_the_user_asking(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.slices.player.service import PlayerService, SegmentUnavailable

    asked: list[str] = []

    async def refuses(self: object, asset: object, *, index: int, plan: object, who: str) -> None:
        asked.append(who)
        raise SegmentUnavailable("not built in this test")

    monkeypatch.setattr(PlayerService, "segment", refuses)
    sign_in(client)
    me = client.get("/api/auth/me").json()["id"]

    answer = client.get(f"/api/assets/{library.id_of('hevc_mkv')}/hls/0.m4s")

    assert answer.status_code == 503
    assert asked == [me]


def test_segments_declare_the_duration_they_actually_contain(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id, route = library.id_of("hevc"), "transcode"

    body = client.get(f"/api/assets/{asset_id}/hls/index.m3u8?route={route}").text
    assert f"route={route}" in body, "the playlist did not come back on the route asked for"
    declared = [
        float(line.removeprefix("#EXTINF:").rstrip(","))
        for line in body.splitlines()
        if line.startswith("#EXTINF:")
    ]
    urls = [line for line in body.splitlines() if line.startswith("/api/")]
    init = client.get(body.split('URI="')[1].split('"')[0]).content
    assert len(declared) == len(urls), "every segment must declare a duration"

    for index, (url, promised) in enumerate(zip(urls[:-1], declared, strict=False)):
        response = client.get(url)
        assert response.status_code == 200

        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as handle:
            handle.write(init)
            handle.write(response.content)
            probe_path = Path(handle.name)

        try:
            result = subprocess.run(
                [
                    "ffprobe",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "csv=p=0",
                    str(probe_path),
                ],
                capture_output=True,
                encoding="utf-8",
                check=False,
            )
            duration = float(result.stdout.strip() or 0)
        finally:
            probe_path.unlink(missing_ok=True)

        assert duration == pytest.approx(promised, abs=0.35), (
            f"{route} segment {index}: the playlist promises {promised:.3f}s and it holds "
            f"{duration:.2f}s: segments that do not match their declared duration overlap, and "
            "the timeline handed to the player is nonsense"
        )


def test_a_capable_browser_direct_plays_the_hevc_file(client: TestClient, library: Library) -> None:
    sign_in(client)
    plan = _plan(client, library.id_of("hevc"), MODERN)

    assert plan["route"] == "direct"


def test_the_playlist_describes_every_segment(client: TestClient, library: Library) -> None:
    sign_in(client)
    asset_id = library.id_of("hevc")

    response = client.get(f"/api/assets/{asset_id}/hls/index.m3u8")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/vnd.apple.mpegurl")
    body = response.text

    expected = policy.segment_count(CLIP_SECONDS * 1000)
    assert body.count("#EXTINF:") == expected
    assert "#EXT-X-ENDLIST" in body
    assert "#EXT-X-PLAYLIST-TYPE:VOD" in body
    assert tuning.INIT_SEGMENT_NAME in body


def test_the_playlist_is_never_cached_by_anything_shared(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    response = client.get(f"/api/assets/{library.id_of('hevc')}/hls/index.m3u8")
    assert response.headers["cache-control"] == "private, no-cache"


def test_a_segment_is_produced_and_is_real_video(client: TestClient, library: Library) -> None:
    sign_in(client)
    asset_id = library.id_of("hevc")

    response = client.get(f"/api/assets/{asset_id}/hls/0{tuning.SEGMENT_SUFFIX}")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith(tuning.SEGMENT_MIME)
    assert len(response.content) > 1000

    body = response.content
    assert b"moof" in body[:512]
    assert b"mdat" in body

    assert b"moov" not in body, "the header belongs in the init segment, not in every segment"


def test_the_initialisation_segment_is_served(client: TestClient, library: Library) -> None:
    sign_in(client)
    response = client.get(f"/api/assets/{library.id_of('hevc')}/hls/{tuning.INIT_SEGMENT_NAME}")

    assert response.status_code == 200
    assert b"ftyp" in response.content[:32], "an init segment leads with the file-type box"


def test_a_segment_read_is_heard_as_playing(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    played = Played(clock=lambda: 50.0)
    monkeypatch.setattr(_HLS, "PLAYED", played)
    sign_in(client)
    assert played.seconds_since() is None

    client.get(f"/api/assets/{library.id_of('hevc')}/hls/{tuning.INIT_SEGMENT_NAME}")

    assert played.seconds_since() == 0.0


def test_the_first_segment_decodes_one_segment_and_not_the_file(
    client: TestClient, library: Library, renders: list[list[str]]
) -> None:
    sign_in(client)
    asset_id = library.id_of("hevc")

    response = client.get(f"/api/assets/{asset_id}/hls/0{tuning.SEGMENT_SUFFIX}")

    assert response.status_code == 200
    assert len(renders) == 1, "one run of ffmpeg for one segment"
    _, length = policy.segment_bounds(0, CLIP_SECONDS * 1000)
    assert length < CLIP_SECONDS, "the fixture must be longer than a segment"
    assert _option(renders[0], "-t") == f"{length:.3f}", "decoded past the first segment"


def test_a_second_request_for_the_same_segment_is_served_from_the_cache(
    client: TestClient, library: Library, renders: list[list[str]]
) -> None:
    sign_in(client)
    asset_id = library.id_of("hevc")
    url = f"/api/assets/{asset_id}/hls/0{tuning.SEGMENT_SUFFIX}"

    first = client.get(url)
    second = client.get(url)

    assert first.content == second.content
    assert len(renders) == 1, "a cache hit should not be re-transcoding"


def test_seeking_deep_into_a_file_costs_about_what_starting_at_zero_does(
    client: TestClient, library: Library, renders: list[list[str]]
) -> None:
    sign_in(client)
    asset_id = library.id_of("hevc")
    last = policy.segment_count(CLIP_SECONDS * 1000) - 1
    assert last >= 2, "the fixture must be long enough for a deep seek to mean anything"

    first = client.get(f"/api/assets/{asset_id}/hls/0{tuning.SEGMENT_SUFFIX}")
    deep = client.get(f"/api/assets/{asset_id}/hls/{last}{tuning.SEGMENT_SUFFIX}")

    assert first.status_code == 200
    assert deep.status_code == 200
    start, length = policy.segment_bounds(last, CLIP_SECONDS * 1000)
    argv = renders[-1]
    assert _option(argv, "-ss") == f"{start:.3f}"
    assert argv.index("-ss") < argv.index("-i"), "this is what `-ss` after `-i` looks like"
    assert _option(argv, "-t") == f"{length:.3f}"


def test_a_mid_file_segment_holds_the_video_from_that_point(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("hevc")

    first = client.get(f"/api/assets/{asset_id}/hls/0{tuning.SEGMENT_SUFFIX}")
    third = client.get(f"/api/assets/{asset_id}/hls/2{tuning.SEGMENT_SUFFIX}")

    assert first.status_code == 200
    assert third.status_code == 200
    assert first.content != third.content


def _install_repair(client: TestClient, asset_id: str, body: bytes) -> None:
    relative = f"re/pa/{asset_id}-remux.mp4"
    repaired = Path(client.app.state.settings.cache_dir) / relative  # type: ignore[attr-defined]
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


def test_a_segment_is_cut_from_the_repaired_copy_when_there_is_one(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("hevc")
    original = library.media / "clips" / "hevc-hevc.mp4"
    playable = original.read_bytes()
    original.write_bytes(b"not a video at all")
    _install_repair(client, asset_id, playable)

    response = client.get(f"/api/assets/{asset_id}/hls/0{tuning.SEGMENT_SUFFIX}")

    assert response.status_code == 200, "the segment was cut from the unreadable original"
    assert b"moof" in response.content[:512]


def test_a_repaired_matroska_file_is_planned_from_the_copy_that_will_be_sent(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("hevc_mkv")
    _install_repair(client, asset_id, b"the plan never opens this")

    plan = _plan(client, asset_id, NO_MATROSKA)

    assert plan["route"] == "remux"
    assert str(plan["url"]).endswith("/stream")
    assert plan["copy_kind"] == "repackaged"


def test_a_file_that_stutters_asks_for_its_repaired_copy_when_it_is_first_played(
    idle_workers: None, client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("hevc")
    write(
        db_path(client),
        [("UPDATE assets SET interleave_gap = ? WHERE id = ?", (NEEDS_REPAIR_BYTES, asset_id))],
    )

    _plan(client, asset_id, MODERN)
    _plan(client, asset_id, MODERN)

    rows = read(
        db_path(client),
        "SELECT json_extract(payload, '$.because') AS because FROM jobs WHERE type = 'remux'"
        " AND state IN ('queued','running') AND json_extract(payload, '$.asset_id') = ?",
        (asset_id,),
    )
    assert [row["because"] for row in rows] == ["interleave"]


def test_playing_a_copy_stamps_when_it_was_played(client: TestClient, library: Library) -> None:
    sign_in(client)
    asset_id = library.id_of("hevc_mkv")
    _install_repair(client, asset_id, b"the plan never opens this")
    before = int(time.time())

    _plan(client, asset_id, NO_MATROSKA)

    (row,) = read(
        db_path(client),
        "SELECT played_at FROM derivatives WHERE asset_id = ? AND kind = 'remux'",
        (asset_id,),
    )
    assert row["played_at"] is not None and row["played_at"] >= before


def test_a_copy_is_named_only_when_it_is_what_plays(client: TestClient, library: Library) -> None:
    sign_in(client)
    asset_id = library.id_of("hevc_mkv")
    _install_repair(client, asset_id, b"the plan never opens this")

    plan = _plan(client, asset_id, {})

    assert plan["route"] != "remux"
    assert plan["copy_kind"] is None


def test_a_file_with_no_repair_is_still_cut_from_the_original(
    client: TestClient, library: Library
) -> None:
    sign_in(client)

    response = client.get(f"/api/assets/{library.id_of('hevc')}/hls/0{tuning.SEGMENT_SUFFIX}")

    assert response.status_code == 200
    assert b"moof" in response.content[:512]


def test_a_thumbnail_is_not_mistaken_for_a_repaired_copy(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("hevc")
    relative = f"th/um/{asset_id}-thumb.png"
    thumb = Path(client.app.state.settings.cache_dir) / relative  # type: ignore[attr-defined]
    thumb.parent.mkdir(parents=True, exist_ok=True)
    thumb.write_bytes(b"\x89PNG\r\n\x1a\n not a video")
    write(
        db_path(client),
        [
            (
                "INSERT INTO derivatives"
                " (id, asset_id, kind, rel_cache_path, params, size_bytes, created_at)"
                " VALUES (?, ?, 'thumb', ?, '{}', ?, 1)",
                (new_id(), asset_id, relative, thumb.stat().st_size),
            )
        ],
    )

    response = client.get(f"/api/assets/{asset_id}/hls/0{tuning.SEGMENT_SUFFIX}")

    assert response.status_code == 200, "the thumbnail was handed to ffmpeg as the source"
    assert b"moof" in response.content[:512]


_NOT_SEGMENTS = [
    "9999.m4s",
    "notanumber.m4s",
    "0.mp4",
    "../../etc/passwd",
    "0.m4s.m4s",
    "\u00b2.m4s",
    "\u00b9\u00b2\u00b3.m4s",
    "\u0663\u0669\u0669\u0669.m4s",
    "-1.m4s",
]


def test_a_segment_name_that_is_not_one_is_refused(client: TestClient, library: Library) -> None:
    sign_in(client)
    under = f"/api/assets/{library.id_of('hevc')}/hls"
    answers = {name: client.get(f"{under}/{name}").status_code for name in _NOT_SEGMENTS}
    assert {name: got for name, got in answers.items() if got != 404} == {}


def test_a_crafted_height_cannot_ask_for_an_arbitrary_scale(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("hevc")

    response = client.get(
        f"/api/assets/{asset_id}/hls/0{tuning.SEGMENT_SUFFIX}?height=99999&route=transcode"
    )

    assert response.status_code == 200


_NOT_HEIGHTS = ("\u00b2", "\u00b9\u00b2\u00b3", "not-a-number", "", "-1", "0", "1e9")


def test_a_height_that_is_not_a_number_is_ignored_rather_than_raised_on(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("hevc")

    first = f"/api/assets/{asset_id}/hls/0{tuning.SEGMENT_SUFFIX}?route=transcode"
    answers = {asked: client.get(f"{first}&height={asked}").status_code for asked in _NOT_HEIGHTS}
    assert {asked: got for asked, got in answers.items() if got != 200} == {}


def test_a_long_session_never_pushes_the_cache_over_its_cap(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    cache = client.app.state.segment_cache  # type: ignore[attr-defined]
    asset_id = library.id_of("hevc")
    total = policy.segment_count(CLIP_SECONDS * 1000)

    first = client.get(f"/api/assets/{asset_id}/hls/0{tuning.SEGMENT_SUFFIX}")
    assert first.status_code == 200
    cache._max_bytes = max(1, cache.total_bytes * 2)

    for _round in range(3):
        for index in range(total):
            response = client.get(f"/api/assets/{asset_id}/hls/{index}{tuning.SEGMENT_SUFFIX}")
            assert response.status_code == 200
            assert cache.total_bytes <= cache.max_bytes

    on_disk = sum(
        child.stat().st_size
        for child in cache.path_for("").parent.iterdir()
        if child.is_file() and not child.name.startswith(".")
    )
    assert on_disk <= cache.max_bytes


def test_a_segment_larger_than_the_whole_cap_is_served_and_not_kept(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client)
    cache = client.app.state.segment_cache  # type: ignore[attr-defined]
    monkeypatch.setattr(cache, "resize", lambda max_bytes: False)
    cache._max_bytes = 1
    asset_id = library.id_of("hevc")

    response = client.get(f"/api/assets/{asset_id}/hls/0{tuning.SEGMENT_SUFFIX}")

    assert response.status_code == 200
    assert len(response.content) > 1
    assert cache.total_bytes <= cache.max_bytes
    assert len(cache) == 0


def test_the_master_playlist_is_served_and_lists_the_variants(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    answer = client.get(f"/api/assets/{library.id_of('h264')}/hls/master.m3u8")

    assert answer.status_code == 200
    assert answer.headers["content-type"].startswith("application/vnd.apple.mpegurl")
    body = answer.text
    assert body.startswith("#EXTM3U")
    assert "#EXT-X-STREAM-INF:" in body


def test_a_segment_is_served_only_at_a_height_the_ladder_offers() -> None:
    import importlib
    from types import SimpleNamespace

    from sift.slices.player import policy

    plan_from_query = importlib.import_module("sift.slices.player.router_hls")._plan_from_query
    asset = SimpleNamespace(width=1920, height=1080)
    offered = policy.rungs(1920, 1080)[0].height

    def asking(height: str) -> object:
        return SimpleNamespace(query_params={"route": "transcode", "height": height})

    assert plan_from_query(asking(str(offered)), asset).scale_height == offered
    assert plan_from_query(asking("123"), asset).scale_height is None
    assert plan_from_query(asking("1079"), asset).scale_height is None
    assert plan_from_query(asking(str(offered)), asset).route is policy.Route.TRANSCODE


def test_every_byte_answering_route_answers_head_as_it_answers_get(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")

    playlist = f"/api/assets/{asset_id}/hls/index.m3u8?route=transcode"
    listed = client.get(playlist).text
    segment = next(line for line in listed.splitlines() if line.startswith("/api/"))

    for path in (
        f"/api/assets/{asset_id}/stream",
        f"/api/assets/{asset_id}/hls/master.m3u8",
        playlist,
        segment,
    ):
        head = client.head(path)
        got = client.get(path)
        assert head.status_code == got.status_code == 200, path
        assert head.headers["content-type"] == got.headers["content-type"], path
        assert head.content == b"", path


def test_the_master_playlist_is_never_cached_by_anything_shared(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    answer = client.get(f"/api/assets/{library.id_of('h264')}/hls/master.m3u8")

    assert "private" in answer.headers.get("cache-control", "")


def test_a_guest_shown_nothing_cannot_fetch_the_master_playlist(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "guest", who="outsider")

    refused = client.get(f"/api/assets/{library.id_of('h264')}/hls/master.m3u8")
    absent = client.get(f"/api/assets/{new_id()}/hls/master.m3u8")

    assert refused.status_code == 404
    assert refused.json() == absent.json(), "a refusal must not read differently from a miss"


def test_a_queue_that_refuses_the_copy_does_not_break_the_playback_answer(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = cast("FastAPI", client.app)
    queue = part_of_app(app, QUEUE)

    async def refuse(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("the queue is not taking anything")

    monkeypatch.setattr(queue, "is_live", refuse)
    sign_in(client)

    plan = _plan(client, library.id_of("hevc_mkv"), NO_MATROSKA)

    assert plan["route"] in {"transcode", "remux"}
