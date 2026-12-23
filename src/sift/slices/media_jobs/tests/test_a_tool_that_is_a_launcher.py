# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where the ffmpeg Sift found cannot run, a job says so and no file is marked for it."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import pytest

from sift.kernel import subprocess
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, Ingested, VerdictProduct
from sift.kernel.hardware import HardwareReport
from sift.kernel.jobs import JobContext, JobFailedPermanently, register_handler
from sift.slices.media_jobs import jobs, registration

pytestmark = pytest.mark.unit

Context = Callable[..., Awaitable[JobContext]]

#: What reads a file's header or drops a copy, and starts no tool.
NO_TOOL = {jobs.REIDENTIFY, jobs.RECLASSIFY, jobs.UNPLAYED_COPIES}


@pytest.fixture
def bound(
    handlers: None,
    monkeypatch: pytest.MonkeyPatch,
    settings: Settings,
    hardware: HardwareReport,
) -> dict[str, Callable[[JobContext], Awaitable[None]]]:
    """Every handler this feature registers, as the queue would call it."""
    found: dict[str, Callable[[JobContext], Awaitable[None]]] = {}

    def keep(job_type: str, handler: Callable[[JobContext], Awaitable[None]], **_: object) -> None:
        found[job_type] = handler

    monkeypatch.setattr(registration, "register_handler", keep)
    registration.register_handlers(settings=settings, hardware=hardware)
    return found


async def test_every_job_that_starts_a_tool_fails_in_words_and_marks_no_file(
    monkeypatch: pytest.MonkeyPatch,
    bound: dict[str, Callable[[JobContext], Awaitable[None]]],
    settings: Settings,
    ingested_video: Ingested,
    context_for: Context,
    content_store: ContentStore,
) -> None:
    asked: list[tuple[str, ...]] = []

    async def refused(*programs: str) -> None:
        asked.append(programs)
        raise subprocess._launcher("ffmpeg")

    monkeypatch.setattr(subprocess, "refuse_launchers", refused)
    for job_type in sorted(set(bound) - NO_TOOL):
        context = await context_for(job_type, {"asset_id": ingested_video.asset.id})
        with pytest.raises(JobFailedPermanently) as failed:
            await bound[job_type](context)
        assert str(failed.value).startswith("Sift can't run the ffmpeg you have installed.")

    assert set(asked) == {(settings.ffmpeg_path, settings.ffprobe_path)}
    assert len(asked) == len(bound) - len(NO_TOOL)
    for product in VerdictProduct:
        assert await content_store.verdict_of(ingested_video.asset.id, product) is None


async def test_work_that_starts_no_tool_runs_without_one(
    monkeypatch: pytest.MonkeyPatch,
    bound: dict[str, Callable[[JobContext], Awaitable[None]]],
    context_for: Context,
) -> None:
    async def refused(*_: str) -> None:
        raise AssertionError("asked for a tool it never starts")

    monkeypatch.setattr(subprocess, "refuse_launchers", refused)
    for job_type in sorted(NO_TOOL):
        await bound[job_type](await context_for(job_type, {}))


async def test_a_file_s_own_task_fails_in_words_before_any_product_reads_the_file(
    monkeypatch: pytest.MonkeyPatch,
    handlers: None,
    settings: Settings,
    ingested_video: Ingested,
    context_for: Context,
    content_store: ContentStore,
) -> None:
    """The per-file task of a pressed Generate or Identify builds its products itself."""
    from functools import partial
    from typing import TYPE_CHECKING, Any, cast

    if TYPE_CHECKING:
        from sift.slices.importing.products import ProductRegistry

    from sift.slices.importing import jobs as file_jobs
    from sift.slices.media_jobs.shared import with_tools_that_run

    found: dict[str, Callable[[JobContext], Awaitable[None]]] = {}
    built: list[str] = []

    claim = register_handler

    def keep(job_type: str, handler: Callable[[JobContext], Awaitable[None]], **more: Any) -> None:
        found[job_type] = handler
        claim(job_type, handler, **more)

    async def build(context: JobContext, **_: object) -> None:
        built.append(context.job.type)

    async def refused(*programs: str) -> None:
        raise subprocess._launcher("ffmpeg")

    monkeypatch.setattr(file_jobs, "register_handler", keep)
    monkeypatch.setattr(file_jobs, "build_file", build)
    monkeypatch.setattr(subprocess, "refuse_launchers", refused)
    file_jobs.register_handlers(
        content=content_store,
        products=cast("ProductRegistry", object()),
        tools_that_run=partial(with_tools_that_run, settings=settings),
    )

    for _run_type, file_type in file_jobs.RUNS.values():
        context = await context_for(file_type, {"asset_id": ingested_video.asset.id})
        with pytest.raises(JobFailedPermanently) as failed:
            await found[file_type](context)
        assert "launcher" in str(failed.value)
    assert built == []
    for product in VerdictProduct:
        assert await content_store.verdict_of(ingested_video.asset.id, product) is None
