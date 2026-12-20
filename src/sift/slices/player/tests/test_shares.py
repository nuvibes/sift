# SPDX-License-Identifier: AGPL-3.0-or-later
"""One User asking for many conversions at once does not make another wait behind all of them."""

from __future__ import annotations

import asyncio
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.config import Settings
from sift.kernel.hardware import HardwareReport
from sift.kernel.jobs import Job, JobState
from sift.kernel.media import Accelerator, Encoder
from sift.slices.player import policy, tuning
from sift.slices.player.cache import SegmentCache
from sift.slices.player.jobs import job_limits
from sift.slices.player.service import (
    TRANSCODE,
    PlayerService,
    SegmentUnavailable,
    segments_at_once,
)
from sift.slices.player.shares import Shares
from sift.slices.player.tests.conftest import asset as an_asset

pytestmark = pytest.mark.integration

#: How long the stand-in for one segment's build takes.
BUILD_SECONDS = 0.02

#: Every quality of ten files, asked for together.
FILES, QUALITIES = 10, 5


class _InOrder:
    """The queue as conversions meet it: built in the order asked, so many at a time."""

    def __init__(self, at_once: int) -> None:
        self._slots = asyncio.Semaphore(at_once)
        self._jobs: dict[str, JobState] = {}
        self._order: asyncio.Queue[str] = asyncio.Queue()
        self.most_waiting = 0
        #: Each job's asset, and the jobs in the order their builds began.
        self.assets: dict[str, str] = {}
        self.began: list[str] = []
        self._building: set[asyncio.Future[None]] = set()
        self._worker = asyncio.ensure_future(self._work())

    async def _work(self) -> None:
        while True:
            job_id = await self._order.get()
            await self._slots.acquire()
            build = asyncio.ensure_future(self._build(job_id))
            self._building.add(build)
            build.add_done_callback(self._building.discard)

    async def _build(self, job_id: str) -> None:
        if self._jobs[job_id] is JobState.QUEUED:
            self._jobs[job_id] = JobState.RUNNING
            self.began.append(job_id)
            await asyncio.sleep(BUILD_SECONDS)
            self._jobs[job_id] = JobState.DONE
        self._slots.release()

    async def enqueue(self, job_type: str, payload: Any = None, **options: Any) -> str:
        job_id = f"job-{len(self._jobs)}"
        self._jobs[job_id] = JobState.QUEUED
        self.assets[job_id] = payload["asset_id"]
        self._order.put_nowait(job_id)
        self.most_waiting = max(self.most_waiting, self._order.qsize())
        return job_id

    async def get(self, job_id: str) -> Job | None:
        return Job(
            id=job_id, parent_id=None, type=TRANSCODE, state=self._jobs[job_id], priority=100,
            payload={}, progress=0.0, attempts=1, max_attempts=1, claimed_by=None,
            heartbeat_at=None, error=None, note=None, run_after=None, created_at=0, updated_at=0,
        )  # fmt: skip

    async def cancel(self, job_id: str, **_why: Any) -> None:
        self._jobs[job_id] = JobState.CANCELED

    def stop(self) -> None:
        self._worker.cancel()


def _service(tmp_path: Path, queue: Any) -> PlayerService:
    report = HardwareReport(
        cpu_count=4, total_ram_bytes=8 << 30, worker_concurrency=2, cuda=False, rocm=False,
        transcode_encoders=(), warnings=(),
    )  # fmt: skip
    return PlayerService(
        SegmentCache(tmp_path / "cache", max_bytes=1_000_000),
        queue,
        settings=Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache"),
        accelerator=Accelerator(report),
    )


async def _asked(service: PlayerService, who: str, file: int, height: int | None) -> float:
    """Ask for one segment, and say how long the answer took."""
    plan = policy.Plan(route=policy.Route.TRANSCODE, reason="", scale_height=height)
    began = time.perf_counter()
    with pytest.raises(SegmentUnavailable, match="couldn't be produced"):
        await service.segment(replace(an_asset(), id=f"file-{file}"), index=1, plan=plan, who=who)
    return time.perf_counter() - began


async def test_somebody_starting_to_play_waits_for_one_build_not_for_fifty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tuning, "JOB_POLL_SECONDS", 0.002)
    queue = _InOrder(segments_at_once(Encoder.CPU))
    service = _service(tmp_path, queue)
    flood = [
        asyncio.ensure_future(_asked(service, "a-guest", file, 240 * (quality + 1)))
        for file in range(FILES)
        for quality in range(QUALITIES)
    ]
    await asyncio.sleep(0)

    built = len(queue.began)
    await _asked(service, "somebody-else", 99, None)

    [mine] = [job for job, asset in queue.assets.items() if asset == "file-99"]
    ahead = queue.began.index(mine) - built
    # Behind what one User may hold of the order, never behind all fifty.
    assert ahead <= segments_at_once(Encoder.CPU), f"{ahead} builds went first"
    assert queue.most_waiting <= 2
    assert all(took > 0 for took in await asyncio.gather(*flood))
    assert service._shares._by_user == {}
    queue.stop()


async def test_a_user_holds_as_many_places_as_are_built_together_and_theirs_go_in_order() -> None:
    at_once = 3
    shares = Shares(lambda: at_once)
    inside: list[int] = []
    most = 0

    async def one(asked: int) -> None:
        nonlocal most
        async with shares.turn("a-guest"):
            inside.append(asked)
            most = max(most, len(inside) - len(done))
            await asyncio.sleep(0.005)
            done.append(asked)

    done: list[int] = []
    await asyncio.gather(*(one(asked) for asked in range(9)))
    assert most == at_once
    assert inside == list(range(9))


def test_the_share_is_what_the_queue_builds_together() -> None:
    assert job_limits(Encoder.CPU) == {TRANSCODE: segments_at_once(Encoder.CPU)} == {TRANSCODE: 1}
    assert job_limits(Encoder.NVENC)[TRANSCODE] == tuning.HARDWARE_SEGMENT_JOBS
