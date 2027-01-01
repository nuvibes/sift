# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

import pytest

from sift.kernel.jobs import family_of, registered_handlers
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.queue import JobCanceled
from sift.slices.watermarks import jobs

pytestmark = [pytest.mark.anyio]


@dataclass
class Feature:
    on: bool = True
    read: list[str] = field(default_factory=list)
    forced: list[bool] = field(default_factory=list)
    chunks: tuple[int, ...] = (10, 20, 30, 40, 50, 60, 70, 80, 90, 100)
    expected: int = 100
    stopped_at: int | None = None
    warmup: int = 0

    async def enabled(self) -> bool:
        return self.on

    async def read_asset(self, asset_id: str) -> None:
        self.read.append(asset_id)

    async def install_models(self, *, progress: Any = None, force: bool = False) -> list[str]:
        self.forced.append(force)
        for _ in range(self.warmup):
            await asyncio.sleep(0)
        for written in self.chunks:
            if progress is not None and not progress(written, self.expected):
                self.stopped_at = written
                return []
            await asyncio.sleep(0)
        return ["finder", "reader"] if self.chunks else []


@dataclass
class Queue:
    unblocked: list[str | None] = field(default_factory=list)

    async def unblock(
        self, *, job_type: str | None = None, waiting_for: str | None = None
    ) -> list[str]:
        self.unblocked.append(job_type)
        return ["parked"]


@dataclass
class Context:
    queue: Queue = field(default_factory=Queue)
    payload: dict[str, Any] = field(default_factory=dict)
    reported: list[float] = field(default_factory=list)
    canceled: bool = False

    async def set_progress(self, value: float) -> None:
        self.reported.append(value)

    async def raise_if_canceled(self) -> None:
        if self.canceled:
            raise JobCanceled("cancelled")


async def test_reading_one_file_reads_it_and_reports_it_finished() -> None:
    feature = Feature()
    context = Context(payload={"asset_id": "asset-1"})

    await jobs.read_one(context, service=feature)  # type: ignore[arg-type]

    assert feature.read == ["asset-1"]
    assert context.reported == [1.0]


async def test_a_read_claimed_after_the_feature_was_switched_off_does_nothing() -> None:
    feature = Feature(on=False)
    context = Context(payload={"asset_id": "asset-1"})

    await jobs.read_one(context, service=feature)  # type: ignore[arg-type]

    assert feature.read == []
    assert context.reported == []


async def test_a_download_claimed_after_the_feature_was_switched_off_fetches_nothing() -> None:
    feature = Feature(on=False)
    context = Context()

    await jobs.fetch_models(context, service=feature)  # type: ignore[arg-type]

    assert feature.forced == []
    assert context.reported == []


async def test_the_download_reports_where_it_got_to_and_finishes_at_the_end(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(jobs, "_PROGRESS_TICK", 0)
    feature = Feature()
    context = Context()

    await jobs.fetch_models(context, service=feature)  # type: ignore[arg-type]

    assert feature.forced == [False]
    assert context.reported[-1] == 1.0
    assert any(0 < value < 1 for value in context.reported)


@pytest.mark.parametrize("chunks", [(100,), ()])
async def test_the_models_arriving_release_the_files_parked_on_another_product(
    monkeypatch: pytest.MonkeyPatch, chunks: tuple[int, ...]
) -> None:
    monkeypatch.setattr("sift.kernel.jobs.registered_product_carriers", lambda: {"makes_several"})
    feature = Feature(chunks=chunks)
    context = Context()

    await jobs.fetch_models(context, service=feature)  # type: ignore[arg-type]

    assert context.queue.unblocked == (["makes_several"] if chunks else [])


async def test_nothing_is_published_before_the_first_byte_arrives(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(jobs, "_PROGRESS_TICK", 0)
    context = Context()

    await jobs.fetch_models(context, service=Feature(warmup=3))  # type: ignore[arg-type]

    assert context.reported[0] > 0


async def test_fetching_again_asks_for_files_already_on_disk() -> None:
    feature = Feature()

    await jobs.fetch_models(Context(payload={"again": True}), service=feature)  # type: ignore[arg-type]

    assert feature.forced == [True]


async def test_cancelling_stops_the_transfer_rather_than_tearing_it_down(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(jobs, "_PROGRESS_TICK", 0)
    feature = Feature()

    with pytest.raises(JobCanceled):
        await jobs.fetch_models(Context(canceled=True), service=feature)  # type: ignore[arg-type]

    assert feature.stopped_at is not None, "the transfer ran to the end after being cancelled"
    assert feature.stopped_at < feature.expected


def test_both_jobs_are_registered_and_reading_is_part_of_identify(clean_handlers: None) -> None:
    jobs.register_handlers(service=Feature())  # type: ignore[arg-type]

    registered = registered_handlers()
    assert {jobs.WATERMARK_READ, jobs.WATERMARK_FETCH_MODELS} <= set(registered)
    assert family_of(jobs.WATERMARK_READ) is Family.IDENTIFY
    assert family_of(jobs.WATERMARK_FETCH_MODELS) is Family.OTHER


async def test_a_registered_handler_runs_the_job_it_was_registered_for(
    clean_handlers: None,
) -> None:
    feature = Feature()
    jobs.register_handlers(service=feature)  # type: ignore[arg-type]

    handlers = registered_handlers()
    await handlers[jobs.WATERMARK_READ](Context(payload={"asset_id": "a"}))  # type: ignore[arg-type]
    await handlers[jobs.WATERMARK_FETCH_MODELS](Context())  # type: ignore[arg-type]

    assert feature.read == ["a"]
    assert feature.forced == [False]
