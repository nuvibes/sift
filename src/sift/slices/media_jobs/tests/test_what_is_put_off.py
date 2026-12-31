# SPDX-License-Identifier: AGPL-3.0-or-later
"""Work whose moment is still ahead says when it starts and what it waits for: its schedule, the
changes that asked for it, or what it was put off for. It is not in the queue's run, nor due."""

from __future__ import annotations

import ast
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue, LaterFor, PutOff, Switchboard, WorkKind, WorkSummary
from sift.slices.media_jobs.activity_chores import _housekeeping
from sift.slices.media_jobs.activity_families import Away, over_folders
from sift.slices.media_jobs.tests.test_api import app, client, sign_in
from sift.testing.jobs import seed_job

pytestmark = pytest.mark.integration

__all__ = ["app", "client"]

SCHEDULED = "Waiting for its scheduled time."
QUIET = "Waiting for quiet hours."
SETTLING = "Waiting for changes to the library to finish."

SOURCE = Path(__file__).resolve().parents[3]


async def test_the_summary_counts_what_is_due_apart_from_what_is_put_off(
    job_queue: JobQueue,
) -> None:
    now = int(time.time())
    await job_queue.enqueue("backup_run", {}, require_handler=False, run_after=now + 3600)
    alone = (await job_queue.work_summary()).run["backup_run"]
    assert (alone.outstanding, alone.later) == (0, 1)

    fresh = JobQueue(job_queue._db)
    await fresh.enqueue("dedup_scan", {}, require_handler=False)
    await fresh.enqueue("dedup_scan", {"n": 1}, require_handler=False, run_after=now + 60)
    await fresh.enqueue("dedup_scan", {"n": 2}, require_handler=False, run_after=now - 60)
    run = (await fresh.work_summary()).run
    assert (run["dedup_scan"].outstanding, run["dedup_scan"].later) == (2, 1)
    # Made in the run or before it, a row put off is in none.
    assert (run["backup_run"].outstanding, run["backup_run"].later) == (0, 1)


def test_the_page_says_when_scheduled_and_put_off_work_starts_and_why(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The backup due in the morning, a duplicates scan asked for by a change, and an enrichment
    put off with words of its own."""
    later = int(time.time()) + 14 * 3600
    database = client.app.state.database  # type: ignore[attr-defined]
    # With no stash-box set up, enrichment reads as off.
    shown = client.app.state.queue.switchboard._shown  # type: ignore[attr-defined]
    monkeypatch.delitem(shown, "stash_box_scan", raising=False)
    assert client.portal is not None
    for job_id, kind, words in (
        ("01HX00000000000000000000C1", "backup_run", None),
        ("01HX00000000000000000000C2", "dedup_scan", None),
        ("01HX00000000000000000000C3", "stash_box_scan", "Waiting for the stash-box."),
    ):
        client.portal.call(database.execute, "DELETE FROM jobs WHERE type = ?", (kind,))
        seed_job(database.path, job_id, state="blocked", job_type=kind, error=words)
        client.portal.call(
            database.execute,
            "UPDATE jobs SET state = 'queued', run_after = ? WHERE id = ?",
            (later, job_id),
        )
    sign_in(client, "admin")

    page = client.get("/api/jobs", params={"fold": "true"}).json()

    chores = {one["job_type"]: one["record"] for one in page["housekeeping"]}
    backup, duplicates = chores["backup_run"], chores["dedup_scan"]
    assert backup["later"] == {"at": later, "why": "schedule", "said": SCHEDULED, "folders": []}
    assert (backup["state"], backup["waiting"], backup["ends"]) == ("later", 0, None)
    assert duplicates["later"] == {"at": later, "why": "settling", "said": SETTLING, "folders": []}
    assert duplicates["state"] == "later"
    enrichment = chores["stash_box_scan"]
    assert (enrichment["later"]["why"], enrichment["later"]["said"]) == (
        "put_off",
        "Waiting for the stash-box.",
    )
    rows = {one["type"]: one["later"] for one in page["jobs"]}
    assert rows["backup_run"] == backup["later"]
    assert rows["dedup_scan"] == duplicates["later"]
    assert rows["stash_box_scan"]["said"] == "Waiting for the stash-box."

    assert client.post("/api/jobs/pause", json={}).is_success
    paused = client.get("/api/jobs", params={"type": "backup_run"}).json()["jobs"]
    assert [(one["state"], one["later"]) for one in paused] == [("paused", None)]


def test_a_run_put_off_to_quiet_hours_says_when_they_begin_and_a_canceled_one_does_not(
    client: TestClient,
) -> None:
    """Run during quiet hours pressed on a backup: its row starts when they begin, as the message
    after the press said. Paused, or canceled, it has no start."""

    def at(hours: int) -> str:
        return time.strftime("%H:00", time.localtime(time.time() + hours * 3600))

    sign_in(client, "admin")
    hours = {"tasks.quiet_from": at(2), "tasks.quiet_until": at(3)}
    assert client.put("/api/settings", json={"values": hours}).is_success
    pressed = client.post("/api/tasks/backup/run", json={"at": "quiet"}).json()

    def row() -> dict[str, Any]:
        jobs = client.get("/api/jobs", params={"type": "backup_run"}).json()["jobs"]
        return next(one for one in jobs if one["id"] in pressed["job_ids"])

    starts = {"at": pressed["starts_at"], "why": "quiet_hours", "said": QUIET, "folders": []}
    assert (row()["state"], row()["later"]) == ("queued", starts)
    assert client.post("/api/jobs/pause", json={}).is_success
    assert (row()["state"], row()["later"]) == ("paused", None)
    assert client.post("/api/jobs/resume", json={}).is_success
    job_id = pressed["job_ids"][0]
    assert client.post(f"/api/jobs/{job_id}/cancel").is_success
    assert (row()["state"], row()["later"]) == ("canceled", None)


class _Queue:
    switchboard = Switchboard()

    async def last_finished_runs(self, types: list[str]) -> dict[str, object]:
        return {}


def _summary(outstanding: int, later: int, running: int = 0) -> WorkSummary:
    return WorkSummary(
        states={"dedup_scan": {"queued": outstanding + later - running, "running": running}},
        run={"dedup_scan": WorkKind(outstanding=outstanding, later=later)},
        since=0,
    )


async def _chore(summary: WorkSummary, held: Mapping[str, int] | None = None) -> Any:
    away = over_folders({"dedup_scan": [PutOff("", None, 900), PutOff("", None, 700)]}, {})
    queue: Any = _Queue()
    chores = await _housekeeping(queue, summary, None, None, held or {}, {}, True, away)
    return next(one for one in chores if one.job_type == "dedup_scan").record


async def test_a_chore_with_something_due_says_nothing_of_what_is_put_off() -> None:
    put_off = await _chore(_summary(0, 2))
    assert (put_off.later.said, put_off.later.at) == (SETTLING, 700), "the soonest of them"
    for due in (_summary(1, 2), _summary(1, 2, running=1)):
        row = await _chore(due)
        assert (row.later, row.waiting + row.running) == (None, 1)


async def test_a_chore_put_off_and_held_to_quiet_hours_says_the_quiet_hours() -> None:
    row = await _chore(_summary(0, 2), {"dedup_scan": 2})
    assert (row.held.by, row.later) == ("quiet_hours", None)


def test_a_check_its_schedule_spread_over_the_hour_is_scheduled() -> None:
    rows = {"face_subscription_check": [PutOff("", None, 5, True)]}
    ((one,),) = over_folders(rows, {}).values()
    assert one == Away("", None, 5, LaterFor.SCHEDULE)


def test_nothing_else_is_queued_for_a_moment_of_its_own() -> None:
    """A row with no words is its schedule's or a settle's (`later_for`): a feature that queues
    one for later by itself says so in its payload, or its row would say it waits for changes."""
    asks = []
    for path in sorted(SOURCE.rglob("*.py")):
        if "tests" in path.parts or path.is_relative_to(SOURCE / "kernel" / "jobs"):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and ast.unparse(node.func).endswith(".enqueue")
                and any(one.arg == "run_after" for one in node.keywords)
                and "'scheduled': True" not in ast.unparse(node)
            ):
                asks.append(path.relative_to(SOURCE).as_posix())
    assert asks == []


async def test_the_put_off_rows_carry_their_moment(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    queue = JobQueue(temp_db)
    later = int(time.time()) + 600
    await queue.enqueue("check", {"scheduled": True}, require_handler=False, run_after=later)
    assert await queue.put_off() == {"check": [PutOff("", None, later, True)]}
