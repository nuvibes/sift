# SPDX-License-Identifier: AGPL-3.0-or-later
"""A pass's row counts the work that is its own: a check for changes is Scan's, and a task that
makes Fingerprint's products is Fingerprint's, whichever pass hands it out."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.db import Database
from sift.kernel.jobs import register_handler
from sift.kernel.jobs.families import CHECKS, Family
from sift.kernel.jobs.holding import Holding, Pause
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.jobs.queue_rows import LiveWork
from sift.kernel.jobs.registry import registered_job_names
from sift.kernel.jobs.switchboard import Switchboard
from sift.slices.media_jobs import pooled
from sift.slices.media_jobs.activity_families import _families
from sift.slices.media_jobs.activity_wire import KindOfWork
from sift.slices.media_jobs.job_types import STEPS_IN
from sift.slices.media_jobs.pass_row import FamilyOfWork
from sift.slices.media_jobs.tests.test_api import app, client, seed, sign_in
from sift.testing.jobs import seed_job

pytestmark = pytest.mark.integration

__all__ = ["app", "client"]

CHECK = "library_reconcile"


async def _kept(_pause: Pause) -> None:
    return None


async def _nothing(_context: object) -> None:
    return None


@dataclass
class _Pool:
    concurrency: int = 4
    limits: dict[str, int] = field(default_factory=dict)
    holding: Holding = field(default_factory=lambda: Holding(lambda: None, keep=_kept))

    def found_nothing_within(self, seconds: float) -> bool:
        return False


async def _rows(
    database: Database,
    work: dict[str, KindOfWork],
    states: dict[str, dict[str, int]],
    live: list[LiveWork],
    board: Switchboard | None = None,
) -> dict[str, FamilyOfWork]:
    await database.initialize_schema()
    pooled.LAST_RAN.clear()
    return await _families(
        work,
        Ledger(database),
        board or Switchboard(),
        pool=_Pool(),  # type: ignore[arg-type]
        queue=object(),  # type: ignore[arg-type]
        held={},
        states=states,
        live=live,
    )


async def test_a_music_run_is_fingerprints_and_not_generates(temp_db: Database) -> None:
    register_handler(
        "making", _nothing, name="Making", family=Family.GENERATE, carries_products=True
    )
    live = [LiveWork("making", False, ("music",), 916, 0, running=4)]
    rows = await _rows(
        temp_db,
        {"making": KindOfWork(done=0, outstanding=916, failed=0)},
        {"making": {"running": 4, "queued": 912}},
        live,
    )

    fingerprint, generate = rows["fingerprint"], rows["generate"]
    assert (fingerprint.outstanding, fingerprint.running, fingerprint.reason) == (916, 4, None)
    assert (generate.outstanding, generate.running) == (0, 0)


async def test_a_pressed_run_of_a_sub_task_that_is_off_is_counted_in_its_row(
    temp_db: Database,
) -> None:
    """Every file has its fingerprint and none its music: the row is not finished."""
    register_handler("fingerprint_file", _nothing, name="Prints", family=Family.FINGERPRINT)
    register_handler("audio_fingerprint", _nothing, name="Music", family=Family.FINGERPRINT)
    register_handler(
        "making", _nothing, name="Making", family=Family.GENERATE, carries_products=True
    )
    board = Switchboard()

    async def music_starts() -> bool:
        return False

    board.declare_shown(music_starts, "audio_fingerprint")
    work = {
        "fingerprint_file": KindOfWork(done=200, outstanding=0, failed=0, waiting=0, total=200),
        "audio_fingerprint": KindOfWork(done=0, outstanding=0, failed=0, waiting=200, total=200),
        "making": KindOfWork(done=0, outstanding=200, failed=0),
    }
    live = [LiveWork("making", False, ("music",), 200, 0, running=4)]

    row = (await _rows(temp_db, work, {}, live, board))["fingerprint"]
    assert (row.done, row.total) == (0, 200)

    row = (
        await _rows(
            temp_db, {**work, "making": KindOfWork(done=0, outstanding=0, failed=0)}, {}, [], board
        )
    )["fingerprint"]
    assert (row.done, row.total) == (200, 200), "off with no run of it: counted in nothing"


async def test_a_task_making_two_passes_products_runs_for_both(temp_db: Database) -> None:
    register_handler(
        "making", _nothing, name="Making", family=Family.GENERATE, carries_products=True
    )
    live = [
        LiveWork("making", False, ("thumbnails", "fingerprints"), 9, 0, running=3),
        LiveWork("making", False, ("thumbnails",), 1, 0, running=1),
    ]
    rows = await _rows(temp_db, {"making": KindOfWork(done=0, outstanding=10, failed=0)}, {}, live)
    assert (rows["generate"].running, rows["fingerprint"].running) == (4, 3)


async def test_a_pass_whose_last_task_ended_keeps_its_time_until_the_files_are_counted_again(
    temp_db: Database,
) -> None:
    register_handler("drawing", _nothing, name="Drawing", family=Family.GENERATE)
    await temp_db.initialize_schema()
    book = Ledger(temp_db, families_of={"drawing": Family.GENERATE})

    async def generate(**more: object) -> FamilyOfWork:
        """The queue holds none of its tasks; the count, from before the last ended, has three."""
        counted = KindOfWork(done=7, outstanding=0, failed=0, waiting=3, total=10)
        rows = await _families(
            {"drawing": counted},
            book,
            Switchboard(),
            pool=_Pool(),  # type: ignore[arg-type]
            held={},
            **more,  # type: ignore[arg-type]
        )
        return rows["generate"]

    pooled._STEADY.forget(Family.GENERATE)
    assert (await generate(recount=2.0)).outstanding == 0, "no run of it is ending"
    run = book.started("drawing")
    pooled._STEADY.show(Family.GENERATE, time.monotonic(), 20.0, 40.0, 3)
    ending = await generate(recount=2.0)
    assert ending.outstanding > 0 and ending.reason is None
    assert (ending.quick_seconds, ending.slow_seconds) != (None, None)

    assert (await generate(recount=None)).outstanding == 0, "counted since: the files wait"
    run.stopped = True
    assert (await generate(recount=2.0)).outstanding == 0, "canceled, not ending"


async def test_a_check_for_changes_is_scans_work_with_no_files_of_its_own(
    temp_db: Database,
) -> None:
    register_handler("reading", _nothing, name="Reading", family=Family.SCAN)
    register_handler("drawing", _nothing, name="Drawing", family=Family.GENERATE)
    register_handler(CHECK, _nothing, name="Checking")
    rows = await _rows(
        temp_db,
        {
            CHECK: KindOfWork(done=0, outstanding=2, failed=0),
            "drawing": KindOfWork(done=1, outstanding=0, failed=0, waiting=5, total=6),
        },
        {CHECK: {"queued": 1, "running": 1}},
        [],
    )
    scan = rows["scan"]
    assert (scan.outstanding, scan.running, scan.waiting) == (2, 1, 0)
    assert scan.reason is None and CHECK in scan.types
    assert rows["generate"].outstanding == 0, "a check hands Generate nothing yet"


def test_a_check_is_a_job_sift_runs_and_is_paused_and_canceled_with_its_pass(
    app: FastAPI, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert set(CHECKS) <= set(registered_job_names())
    flagged: list[list[str]] = []
    ledger = app.state.ledger
    monkeypatch.setattr(ledger, "stopped_by_hand", lambda types: flagged.append(list(types)))
    seed(client, "01HX00000000000000000000F1", state="queued", job_type=CHECK)
    sign_in(client, "admin")

    scan = client.get("/api/jobs").json()["families"]["scan"]["record"]
    assert scan["waiting"] + scan["running"] >= 1 and scan["state"] != "idle"
    assert CHECK in client.post("/api/jobs/pause", json={"family": "scan"}).json()["types"]
    assert client.get("/api/jobs").json()["families"]["scan"]["record"]["held"]["by"] == "paused"
    assert client.post("/api/jobs/resume", json={"family": "scan"}).json()["types"] == []

    assert client.post("/api/jobs/cancel-work", json={"family": "scan"}).json()["stopped"] >= 1
    assert flagged and CHECK not in flagged[0], "it is no run of Scan's, nor of the work beside it"


def test_a_row_says_no_task_runs_while_the_database_is_checked(
    app: FastAPI, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed(client, "01HX00000000000000000000H1", state="queued", job_type="scan")
    sign_in(client, "admin")
    database = app.state.database

    def scan() -> dict[str, Any]:
        row: dict[str, Any] = client.get("/api/jobs").json()["families"]["scan"]["record"]
        return row

    monkeypatch.setattr(database, "_first_check", asyncio.Event())
    assert database.being_checked
    held = scan()
    assert held["held"]["by"] == "database_check" and held["ends"] is None
    fingerprint = client.get("/api/jobs").json()["families"]["fingerprint"]["record"]
    assert (fingerprint["state"], fingerprint["held"]) == ("idle", None)

    database._first_check.set()
    assert scan()["held"] is None


def test_canceling_a_run_of_named_products_stops_the_run_they_are_of(client: TestClient) -> None:
    from sift.kernel.wiring import LEDGER

    one = "01HX0000000000000000000001"
    seed_job(
        client.app.state.database.path,  # type: ignore[attr-defined]
        one,
        state="queued",
        job_type="generate_file",
        payload={"products": ["fingerprints"]},
    )
    sign_in(client, "admin")
    ledger = getattr(client.app.state, LEDGER.name)  # type: ignore[attr-defined]
    prints = ledger.started("generate_file", products=["fingerprints"])
    pictures = ledger.started("generate_file", products=["thumbnails"])
    assert client.post(f"/api/jobs/{one}/cancel").status_code == 204
    assert (prints.stopped, pictures.stopped) == (True, False)


def test_what_is_left_is_counted_again_as_a_pause_lands(app: FastAPI, client: TestClient) -> None:
    """Work a pause holds still waits, so its finished files never made the count wrong."""
    ahead, queue = app.state.work_ahead, app.state.queue
    ahead._asked_at = 1.0
    queue._pause_waits_for(set())
    assert ahead._asked_at is None


def test_an_import_goes_on_alone_with_its_files_pictures(app: FastAPI, client: TestClient) -> None:
    """Its Resume freed the reading alone, so it could not finish; a run of Generate stays paused,
    whose tasks name the same products."""
    sign_in(client, "admin")
    client.post("/api/jobs/pause", json={})
    held = client.post("/api/jobs/resume", json={"importing": True}).json()
    pause = app.state.pool.holding.pause
    assert not held["paused"]
    assert not any(pause.holds(one) for one in ("scan", CHECK, *STEPS_IN))
    for product in ("thumbnails", "previews", "fingerprints"):
        assert pause.holds("generate_file", (product,)), product
    assert pause.holds("generate", ("thumbnails",)) and pause.holds("fingerprint_file")
    assert client.post("/api/jobs/resume-all").json() == {"paused": False, "types": []}


def test_a_run_of_fingerprints_alone_is_paused_and_resumed_as_what_it_makes(
    app: FastAPI, client: TestClient
) -> None:
    """Its row named Generate, whose pause and Resume reach none of its tasks."""
    one = "01HX0000000000000000000001"
    seed_job(
        app.state.database.path,
        one,
        state="blocked",
        job_type="generate",
        payload={"products": ["fingerprints"]},
    )
    sign_in(client, "admin")

    def held() -> tuple[bool, bool]:
        pause = app.state.pool.holding.pause
        mine, theirs = ("fingerprints",), ("thumbnails",)
        return pause.holds("generate_file", mine), pause.holds("generate_file", theirs)

    client.post("/api/jobs/pause", json={"run": one})
    assert held() == (True, False)
    client.post("/api/jobs/pause", json={})
    client.post("/api/jobs/resume", json={"run": one})
    assert held() == (False, True)
    client.post("/api/jobs/resume-all")
    assert client.post("/api/jobs/pause", json={"run": "gone"}).status_code == 404
