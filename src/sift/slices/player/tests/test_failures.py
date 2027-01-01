# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from sift.kernel.config import Settings
from sift.kernel.hardware import HardwareReport
from sift.kernel.jobs import Job, JobState
from sift.kernel.media import Accelerator, FFmpegError
from sift.kernel.wiring import QUEUE, part_of_app
from sift.slices.player import policy, tuning
from sift.slices.player.cache import SegmentCache
from sift.slices.player.service import PlayerService, SegmentUnavailable
from sift.slices.player.tests.conftest import (
    ANCIENT,
    PLAYS_NOTHING,
    REFUSED,
    Library,
    sign_in,
    write,
)
from sift.slices.player.tests.conftest import asset as an_asset
from sift.slices.player.tests.conftest import db_path as _db_path
from sift.slices.player.transcode import render

pytestmark = pytest.mark.integration


class _Queue:
    def __init__(self, *states: JobState, error: str | None = None) -> None:
        self._states = list(states)
        self._error = error
        self.enqueued: list[tuple[str, dict[str, Any]]] = []

    async def enqueue(self, job_type: str, payload: Any = None, **options: Any) -> str:
        self.enqueued.append((job_type, dict(payload or {})))
        return "01HX0000000000000000000001"

    async def get(self, job_id: str) -> Job | None:
        if not self._states:
            return None
        state = self._states.pop(0) if len(self._states) > 1 else self._states[0]
        return Job(
            id=job_id, parent_id=None, type="transcode", state=state, priority=100,
            payload={}, progress=0.0, attempts=1, max_attempts=1, claimed_by=None,
            heartbeat_at=None, error=self._error, note=None, run_after=None,
            created_at=0, updated_at=0,
        )  # fmt: skip


def _service(tmp_path: Path, queue: Any) -> PlayerService:
    return PlayerService(
        SegmentCache(tmp_path / "cache", max_bytes=1_000_000),
        queue,
        settings=Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache"),
        accelerator=Accelerator(
            HardwareReport(
                cpu_count=4,
                total_ram_bytes=8 << 30,
                worker_concurrency=2,
                cuda=False,
                rocm=False,
                transcode_encoders=(),
                warnings=(),
            )
        ),
    )


PLAN = policy.Plan(route=policy.Route.TRANSCODE, reason="")


async def test_a_transcode_that_fails_is_reported_rather_than_hung_on(tmp_path: Path) -> None:
    service = _service(tmp_path, _Queue(JobState.FAILED, error="the encoder gave up"))

    with pytest.raises(SegmentUnavailable, match="the encoder gave up"):
        await service.segment(an_asset(), index=0, plan=PLAN, who="u1")


async def test_a_cancelled_transcode_is_reported(tmp_path: Path) -> None:
    service = _service(tmp_path, _Queue(JobState.CANCELED))

    with pytest.raises(SegmentUnavailable):
        await service.segment(an_asset(), index=0, plan=PLAN, who="u1")


async def test_a_job_that_vanished_is_not_waited_on_forever(tmp_path: Path) -> None:
    service = _service(tmp_path, _Queue())

    with pytest.raises(SegmentUnavailable, match="disappeared"):
        await service.segment(an_asset(), index=0, plan=PLAN, who="u1")


class _LettingGoFails(_Queue):
    def __init__(self) -> None:
        super().__init__(JobState.FAILED, error="the encoder gave up")
        self.asked = 0

    async def get(self, job_id: str) -> Job | None:
        self.asked += 1
        if self.asked > 1:
            raise RuntimeError("the queue is closing")
        return await super().get(job_id)


async def test_a_job_that_cannot_be_let_go_of_leaves_the_segments_own_failure_said(
    tmp_path: Path,
) -> None:
    queue = _LettingGoFails()
    service = _service(tmp_path, queue)

    with pytest.raises(SegmentUnavailable, match="the encoder gave up"):
        await service.segment(an_asset(), index=0, plan=PLAN, who="u1")
    assert queue.asked == 2


async def test_a_transcode_that_never_finishes_gives_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tuning, "SEGMENT_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(tuning, "JOB_POLL_SECONDS", 0.01)
    service = _service(tmp_path, _Queue(JobState.RUNNING))

    with pytest.raises(SegmentUnavailable, match="didn't finish in time"):
        await service.segment(an_asset(), index=0, plan=PLAN, who="u1")


async def test_a_job_that_says_it_finished_without_leaving_a_segment_is_an_error(
    tmp_path: Path,
) -> None:
    service = _service(tmp_path, _Queue(JobState.DONE))

    with pytest.raises(SegmentUnavailable, match="couldn't be produced"):
        await service.segment(an_asset(), index=0, plan=PLAN, who="u1")


async def test_the_job_payload_carries_ids_and_never_a_path(tmp_path: Path) -> None:
    queue = _Queue(JobState.DONE)
    service = _service(tmp_path, queue)

    with pytest.raises(SegmentUnavailable):
        await service.segment(an_asset(), index=3, plan=PLAN, who="u1")

    _, payload = queue.enqueued[0]
    assert payload == {
        "asset_id": an_asset().id,
        "index": 3,
        "route": "transcode",
        "scale_height": None,
    }
    assert not any(isinstance(value, str) and "/" in value for value in payload.values())


async def test_a_non_zero_exit_becomes_an_error_carrying_the_tools_own_words(
    tmp_path: Path,
) -> None:
    destination = tmp_path / "out.m4s"

    with pytest.raises(FFmpegError):
        await render(["/bin/false", str(destination)], destination, stage="segment")


async def test_a_tool_that_cannot_be_started_at_all_is_reported_as_an_ffmpeg_failure(
    tmp_path: Path,
) -> None:
    destination = tmp_path / "out.m4s"

    with pytest.raises(FFmpegError):
        await render(["/nonexistent/ffmpeg", str(destination)], destination, stage="segment")


async def test_a_failed_render_leaves_no_half_written_segment(tmp_path: Path) -> None:
    destination = tmp_path / "out.m4s"

    with pytest.raises(FFmpegError):
        await render(["/bin/false", str(destination)], destination, stage="segment")

    assert not destination.exists()
    assert list(tmp_path.glob(".*partial*")) == []
    await asyncio.sleep(0)


def test_an_asset_with_no_location_on_disk_is_not_streamable(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    write(_db_path(client), [("DELETE FROM asset_locations WHERE asset_id = ?", (asset_id,))])

    assert client.get(f"/api/assets/{asset_id}/stream").status_code == 404


def test_an_asset_whose_only_copy_is_on_an_unplugged_drive_is_not_streamable(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    write(
        _db_path(client),
        [("UPDATE asset_locations SET status = 'missing' WHERE asset_id = ?", (asset_id,))],
    )

    assert client.get(f"/api/assets/{asset_id}/stream").status_code == 404


def test_a_file_with_nowhere_to_read_it_from_has_no_playback_plan(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    assert client.post(f"/api/assets/{asset_id}/playback", json=ANCIENT).status_code == 200
    write(
        _db_path(client),
        [("UPDATE asset_locations SET status = 'missing' WHERE asset_id = ?", (asset_id,))],
    )

    assert client.post(f"/api/assets/{asset_id}/playback", json=ANCIENT).status_code == 404


def test_a_plan_says_a_copy_can_be_read_when_it_can(client: TestClient, library: Library) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")

    plan = client.post(f"/api/assets/{asset_id}/playback", json=ANCIENT).json()

    assert plan["unreadable"] is None
    assert plan["scan_queued"] is False


def test_a_file_gone_from_a_folder_that_answers_is_said_to_be_gone(
    client: TestClient, library: Library, idle_workers: None
) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    for kept in (library.media / "clips").glob("h264-*"):
        kept.unlink()

    gone = client.post(f"/api/assets/{asset_id}/playback", json=REFUSED).json()
    assert gone["unreadable"] == "gone"
    assert gone["scan_queued"] is False

    queue = part_of_app(client.app, QUEUE)  # type: ignore[arg-type]
    client.portal.call(queue.enqueue, "scan", {"root_id": library.root})  # type: ignore[union-attr]
    coming = client.post(f"/api/assets/{asset_id}/playback", json=REFUSED).json()
    assert coming["scan_queued"] is True


def test_a_file_on_a_folder_that_does_not_answer_is_said_to_be_away(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    shutil.rmtree(library.media)

    plan = client.post(f"/api/assets/{asset_id}/playback", json=REFUSED).json()

    assert plan["unreadable"] == "away"


def test_an_empty_file_is_served_as_an_empty_response(client: TestClient, library: Library) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    next(library.media.glob("clips/h264-*.mp4")).write_bytes(b"")

    response = client.get(f"/api/assets/{asset_id}/stream")

    assert response.status_code == 200
    assert response.content == b""


def test_a_nonsense_route_in_the_query_falls_back_to_transcoding(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("hevc")

    response = client.get(f"/api/assets/{asset_id}/hls/0{tuning.SEGMENT_SUFFIX}?route=chmod-777")

    assert response.status_code == 200


def test_a_sensible_height_in_the_query_is_honoured(client: TestClient, library: Library) -> None:
    sign_in(client)
    asset_id = library.id_of("hevc")

    response = client.get(
        f"/api/assets/{asset_id}/hls/0{tuning.SEGMENT_SUFFIX}?route=transcode&height=120"
    )

    assert response.status_code == 200


def test_a_file_already_below_the_ceiling_that_still_cannot_keep_up_is_not_scaled() -> None:
    plan = policy.decide(
        replace(an_asset(vcodec="av1", width=1280, height=720, fps=240.0), acodec=None),
        PLAYS_NOTHING,
        max_height=1080,
        cpu_count=1,
    )

    assert plan.streamable is False
    assert plan.scale_height is None, "there is nothing above the ceiling to bring down"


async def test_a_file_deleted_while_its_plan_is_made_is_not_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from importlib import import_module

    from sift.kernel.media_sources import MissingAsset
    from sift.slices.player.router_common import NoSuchFile

    router = import_module("sift.slices.player.router")

    async def deleted(*_args: object) -> Any:
        raise MissingAsset("asset a1 no longer exists")

    monkeypatch.setattr(router, "resolve", deleted)
    with pytest.raises(NoSuchFile) as raised:
        await router._unreadable(cast(Any, None), "a1")
    assert raised.value.status == 404
