# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the queue's rows are read from where work names its products, waits for a model or has not
been queued yet."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel import wiring
from sift.kernel.jobs import JobState, registry
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.holding import Pause
from sift.kernel.jobs.queue_rows import FilesToRead, LiveProducts
from sift.slices.media_jobs import glance, pooled
from sift.slices.media_jobs.activity_records import made_elsewhere
from sift.slices.media_jobs.activity_wire import JobView, KindOfWork
from sift.slices.media_jobs.parked_work import with_a_turn
from sift.slices.media_jobs.pass_row import FamilyOfWork
from sift.slices.media_jobs.router_controls import held_views
from sift.slices.media_jobs.tests.test_api import app, client, seed, sign_in

pytestmark = [pytest.mark.integration]

__all__ = ["app", "client"]


async def test_a_paused_product_pauses_the_rows_that_make_only_it() -> None:
    made: dict[str, Any] = {"a": ["faces"], "b": ["faces", "meaning"], "c": None, "d": None}
    rows: Any = [
        JobView.model_construct(id=one, type="identify_file", state=JobState.QUEUED, steps=None)
        for one in made
    ]
    jobs: Any = [SimpleNamespace(id=one, payload={"products": it}) for one, it in made.items()]
    pause = Pause(products=frozenset({"faces"}))
    holding = SimpleNamespace(held_all=False, held=pause.types, products=pause.products)
    pool: Any = SimpleNamespace(holding=SimpleNamespace(**vars(holding), pause=pause))
    states = {one.id: one.state for one in await held_views(rows, jobs, pool)}
    assert states == {
        "a": JobState.PAUSED,
        "b": JobState.QUEUED,
        "c": JobState.QUEUED,
        "d": JobState.QUEUED,
    }


def test_pausing_a_run_that_names_no_products_pauses_its_own_type(client: TestClient) -> None:
    seed(client, "01HX00000000000000000000R1", state="queued", job_type="dedup_scan")
    sign_in(client, "admin")
    held = client.post("/api/jobs/pause", json={"run": "01HX00000000000000000000R1"}).json()
    assert held["types"] == ["dedup_scan"]


def test_a_parked_line_is_not_among_those_with_a_turn() -> None:
    parked, queued = (
        LiveProducts("identify_file", state, False, ("faces",), 3)
        for state in (JobState.BLOCKED, JobState.QUEUED)
    )
    assert with_a_turn([parked, queued]) == [queued]


async def test_files_still_to_be_read_are_another_pass_s_before_any_task_is_queued(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An import's first files: no Identify task yet, and Smart Search's will be made by one."""

    async def both() -> tuple[str, ...]:
        return ("faces", "meaning")

    monkeypatch.setitem(registry._UNNAMED_MAKE, "identify_file", both)
    reads: Any = SimpleNamespace(carriers=["identify_file"], lines=[])
    work = {
        "semantic_describe": KindOfWork(done=0, outstanding=0, failed=0, waiting=5, total=5),
    }
    unread = FilesToRead(by_kind={"image": 5.0})
    found = await made_elsewhere(reads, work, {}, {}, unread)
    assert found[Family.SEMANTIC].maker is Family.IDENTIFY
    assert found[Family.SEMANTIC].files == {"semantic_describe": 5}
    assert await made_elsewhere(reads, work, {}, {}, None) == {}


async def test_a_stalled_row_keeps_its_words_over_the_time_of_the_pass_that_makes_its_files(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row: Any = FamilyOfWork.model_construct(
        reason=None, time_unknown=pooled.STALLED, types=[], record=None
    )

    async def stalled(*_args: object, **_also: object) -> dict[str, Any]:
        return {"semantic": row}

    async def never(*_args: object) -> None:
        raise AssertionError("a stalled row was given another pass's time")

    monkeypatch.setattr(pooled, "_priced_each", stalled)
    monkeypatch.setattr(pooled, "_of_the_maker", never)
    carried: Any = {Family.SEMANTIC: SimpleNamespace(maker=Family.IDENTIFY, files={}, left=0)}
    nothing: Any = None
    said = await pooled.priced_together(
        {"semantic": row}, {}, {}, nothing, 4, False, frozenset(), carried=carried
    )
    assert said["semantic"] is row


async def test_the_live_connection_s_glance_is_read_from_the_application_s_own_parts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built = FastAPI()
    parts = (wiring.QUEUE, wiring.POOL, wiring.DATABASE, wiring.ACCESS)
    for part in parts:
        wiring.provide(built, part, part.name)

    async def read(*asked: object) -> tuple[object, ...]:
        return asked

    monkeypatch.setattr(glance, "glance_at", read)
    viewer: Any = "the viewer"
    asked: Any = await glance.glances_of(built)(viewer)
    assert asked == (*(part.name for part in parts), viewer)
