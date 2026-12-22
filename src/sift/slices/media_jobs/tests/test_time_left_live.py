# SPDX-License-Identifier: AGPL-3.0-or-later
"""A live run's time left: said in the log on its own clock, whether or not a screen asks, and
Identify's files left counted by media kind for the time it prices."""

from __future__ import annotations

import asyncio
import importlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import structlog
from fastapi import FastAPI
from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from sift.kernel import wiring
from sift.kernel.config import get_settings
from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue, WorkerPool
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.jobs.work_ahead import WorkAhead
from sift.main import create_app
from sift.slices.media_jobs import pooled
from sift.testing.eventually import EVENTUALLY_SECONDS, until

#: The module, not the package's route table of the same name.
router = importlib.import_module("sift.slices.media_jobs.router")


class _Book:
    """A ledger with a run open or not."""

    def __init__(self) -> None:
        self.open: set[Family] = set()

    def open_run(self, family: Family) -> object | None:
        return object() if family in self.open else None


async def _until(check: Any, stop: asyncio.Event, task: asyncio.Task[None]) -> None:
    await until(check)
    stop.set()
    await asyncio.wait_for(task, EVENTUALLY_SECONDS)


async def test_the_rows_are_said_only_while_a_run_lives_and_no_screen_has(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[object] = []

    async def said(*parts: object) -> None:
        calls.append(parts)
        if len(calls) == 2:
            raise RuntimeError("a read that failed")

    monkeypatch.setattr(router, "_say_now", said)
    # A logger bound here, so the capture sees it whichever test used the router's own first.
    monkeypatch.setattr(router, "log", structlog.get_logger("said"))
    monkeypatch.setattr(pooled, "_LAST_SAID", [float("-inf")])
    book = _Book()
    stop = asyncio.Event()
    clock = router.say_while_running(None, None, book, None, None, stop, every=0.01)
    task = asyncio.create_task(clock)
    await asyncio.sleep(0.05)
    assert calls == [], "no run open, nothing to say"
    # A screen that has just said the rows: the clock waits on it.
    pooled._LAST_SAID[0] = float("inf")
    book.open.add(Family.IDENTIFY)
    await asyncio.sleep(0.05)
    assert calls == []
    pooled._LAST_SAID[0] = float("-inf")
    with capture_logs() as logs:
        await _until(lambda: len(calls) >= 3, stop, task)
    assert len(calls) >= 3, "a failed read does not stop the clock"
    assert any(one["event"] == "jobs.said_unasked_failed" for one in logs)
    costs = [one for one in logs if one["event"] == "jobs.said_unasked"]
    assert costs and {"wall_ms", "reads", "writer_held_ms"} <= set(costs[0]), "each saying its cost"


async def test_a_stop_ends_the_clock_while_it_waits() -> None:
    stop = asyncio.Event()
    task = asyncio.create_task(
        router.say_while_running(None, None, _Book(), None, None, stop, every=60.0)
    )
    await asyncio.sleep(0)
    stop.set()
    await asyncio.wait_for(task, EVENTUALLY_SECONDS)


async def test_the_rows_are_read_as_the_page_reads_them(
    temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    await temp_db.initialize_schema()
    book = Ledger(temp_db)
    await book.start()
    monkeypatch.setattr(pooled, "_LAST_SAID", [float("-inf")])
    queue = JobQueue(temp_db, summary_fresh_for=0)
    ahead = WorkAhead(fresh_for=3600.0)
    await router._say_now(queue, ahead, book, None, None)
    assert pooled.said_within(60.0), "the families were read and their rows said"


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))

    async def _no_workers(self: WorkerPool) -> None: ...

    monkeypatch.setattr(WorkerPool, "start", _no_workers)
    get_settings.cache_clear()
    yield create_app()
    get_settings.cache_clear()


def test_identify_s_products_are_counted_by_media_kind(app: FastAPI) -> None:
    """A video's Identify costs several photographs': its files left are counted by kind, as
    Generate's are, so a queue whose videos come first is not priced at its first minutes."""
    with TestClient(app):
        ahead = wiring.part_of_app(app, wiring.WORK_AHEAD)
        kinds = set(ahead._kind_counters)
    assert {"face_scan", "watermark_read", "semantic_describe", "fingerprint_file"} <= kinds
