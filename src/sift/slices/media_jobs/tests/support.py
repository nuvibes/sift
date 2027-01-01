# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel import media
from sift.kernel import subprocess as kernel_subprocess
from sift.kernel.config import Settings
from sift.kernel.ids import new_id
from sift.kernel.jobs import (
    JobContext,
    JobQueue,
)
from sift.kernel.ml import steps
from sift.slices.media_jobs import ffmpeg, jobs, probing
from sift.testing.eventually import until_here

Context = Callable[[str, dict[str, object]], Awaitable[JobContext]]


def counted_page(client: TestClient, **params: object) -> dict[str, Any]:

    def counted() -> dict[str, Any] | None:
        body: dict[str, Any] = client.get("/api/jobs", params=params).json()
        ends = [one["record"]["ends"] for one in body["families"].values()]
        return None if any(one and one["unknown"] == "counting" for one in ends) else body

    return until_here(counted, "the first count after the start landed")


def force_the_gap(monkeypatch: pytest.MonkeyPatch, gap: int) -> None:
    real = steps.POOL.run

    def forced(step: steps.Step, picture: steps.Picture, params: Any, **kwargs: Any) -> Any:
        if step == probing.WORST_GAP:
            return {"gap": gap}
        return real(step, picture, params, **kwargs)

    monkeypatch.setattr(steps.POOL, "run", forced)


async def probe_and_fingerprint(context: JobContext, **kwargs: Any) -> None:
    await jobs.probe(context, **kwargs)
    for child in await context.queue.children(context.job.id):
        if child.type != jobs.FINGERPRINT_FILE:
            continue
        worker = new_id()
        claimed = await context.queue.claim(worker)
        while claimed is not None and claimed.id != child.id:
            claimed = await context.queue.claim(worker)
        assert claimed is not None, "the fingerprint job the read handed out was not there"
        await jobs.fingerprint_arrival(
            JobContext(
                job=claimed,
                worker_id=worker,
                queue=context.queue,
                capabilities=context.capabilities,
            ),
            settings=kwargs["settings"],
        )


def watch_enqueues(job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    started: list[str] = []
    original = job_queue.enqueue

    async def noting(job_type: str, payload: object = None, **kwargs: object) -> str:
        started.append(job_type)
        return await original(job_type, payload, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(job_queue, "enqueue", noting)
    return started


def watch_launches(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    seen: list[list[str]] = []
    real_run, real_capture = media.run, kernel_subprocess.capture

    async def counted_run(argv: list[str], **kwargs: Any) -> bytes:
        seen.append(argv)
        return await real_run(argv, **kwargs)

    async def counted_capture(argv: list[str], **kwargs: Any) -> Any:
        seen.append(argv)
        return await real_capture(argv, **kwargs)

    monkeypatch.setattr(media, "run", counted_run)
    monkeypatch.setattr(kernel_subprocess, "capture", counted_capture)
    return seen


def one_frame_args(path: Path, timestamp_ms: int, *, size: int, settings: Settings) -> list[str]:
    return media.raw_frame_args(
        path,
        ffmpeg.hash_frame_moment(timestamp_ms),
        filters=ffmpeg.hash_frame_filter(size),
        pixel_format=ffmpeg.HASH_PIXEL_FORMAT,
        settings=settings,
    )
