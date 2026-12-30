# SPDX-License-Identifier: AGPL-3.0-or-later
"""How the pool's division is fed: its own minutes, the previews, and a person's ceilings."""

from __future__ import annotations

from typing import Any

import pytest

from sift.kernel import attention, measured
from sift.kernel.jobs import pace
from sift.kernel.jobs.holding import Pause
from sift.kernel.tests.test_main_wiring import _Hub, _Importing, _pool_config
from sift.slices import faces, importing, library_roots, media_jobs, performance

pytestmark = pytest.mark.unit


async def test_the_pool_divides_by_its_own_minutes_and_the_previews_with_the_rest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """On the shares while nothing is measured, the previews held by their number alone; once
    three minutes are over, by what the pool's own minutes say, the previews divided too."""
    waiting = {media_jobs.PROBE: 99, library_roots.SCAN: 99, media_jobs.SPRITE: 99}
    asked: list[set[str]] = []

    class _Busy(_Importing):
        async def demand_by_type(
            self, kinds: Any, *, most: int, pause: Pause
        ) -> tuple[dict[str, int], dict[str, int]]:
            asked.append(set(kinds))
            return {kind: count for kind, count in waiting.items() if kind in kinds}, {}

    hub = _Hub(**{performance.WORKER_COUNT_KEY: 12})
    caught, _ = await _pool_config(monkeypatch, hub, queue=_Busy({}))
    minute = caught["minute"]

    half = performance.resolve_generation_limit(0, caught["initial_concurrency"])
    first = caught["initial_limits"]
    assert first[media_jobs.PREVIEW] == first[media_jobs.SPRITE] == half
    assert pace.in_force()[media_jobs.SPRITE].ceiling == half
    for _ in range(60):
        for _ in range(4):
            minute.began(library_roots.SCAN)
        for _ in range(4):
            waited = {"wall_ms": 60_000, "storage_wait_ms": 50_000}
            minute.ended(library_roots.SCAN, "done", waited)
        caught["now"] += 60
        _, limits = await caught["read_config"]()
        await minute.say(12, _Busy({}))

    assert media_jobs.SPRITE not in asked[0] and media_jobs.SPRITE in asked[-1]
    assert limits[library_roots.SCAN] == 1 < first[library_roots.SCAN]
    assert limits[media_jobs.SPRITE] <= half
    assert limits[media_jobs.SPRITE] + limits[media_jobs.PROBE] + 1 == caught["initial_concurrency"]
    assert pace.in_force()[library_roots.SCAN].reason == "storage"


@pytest.mark.parametrize(
    ("answers", "alone"),
    [
        ({faces.CORE_SHARE_KEY: 0}, 8),
        ({faces.CORE_SHARE_KEY: 25}, 2),
        ({faces.BUDGET_KEY: "threads", faces.THREAD_COUNT_KEY: 3, faces.CORE_SHARE_KEY: 25}, 3),
        ({faces.BUDGET_KEY: "threads", faces.THREAD_COUNT_KEY: 0, faces.CORE_SHARE_KEY: 25}, 8),
    ],
    ids=["automatic", "a share", "a fixed number", "a number left automatic"],
)
async def test_recognition_alone_has_every_worker_up_to_a_person_s_number(
    monkeypatch: pytest.MonkeyPatch, answers: dict[str, Any], alone: int
) -> None:
    monkeypatch.setattr(attention.ATTENTION, "_since_input", lambda: None)
    hub = _Hub(
        **{
            performance.WORKER_COUNT_KEY: 8,
            faces.ENABLED_KEY: True,
            faces.BUDGET_KEY: "share",
            **answers,
        }
    )
    queue = _Importing({importing.IDENTIFY_FILE: 99})
    caught, _ = await _pool_config(monkeypatch, hub, queue=queue)

    assert caught["initial_limits"][importing.IDENTIFY_FILE] == alone


async def test_recognition_on_automatic_has_an_even_share_whatever_the_benchmark_measured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(attention.ATTENTION, "_since_input", lambda: None)
    measured.install({faces.CORE_SHARE_KEY: 12})
    try:
        hub = _Hub(
            **{
                performance.WORKER_COUNT_KEY: 8,
                faces.ENABLED_KEY: True,
                faces.BUDGET_KEY: "share",
                faces.CORE_SHARE_KEY: 0,
            }
        )
        queue = _Importing({importing.IDENTIFY_FILE: 99, media_jobs.PROBE: 99})
        caught, _ = await _pool_config(monkeypatch, hub, queue=queue)
    finally:
        measured.install({})

    limits = caught["initial_limits"]
    assert limits[importing.IDENTIFY_FILE] == limits[media_jobs.PROBE] > 1
