# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a run's report says to each reader: while Hidden is locked it counts no file in it, and
says nothing the whole count can be worked out from."""

from __future__ import annotations

import functools
import json
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.config import get_settings
from sift.kernel.db import Database
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.kernel.ids import new_id
from sift.kernel.jobs import ledger as ledger_module
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.ledger import CURRENT_FAMILY, Ledger, report_text
from sift.kernel.jobs.ledger_report import RunTold
from sift.kernel.jobs.run_records import RunRecord
from sift.kernel.jobs.worker_pool import WorkerPool
from sift.kernel.wiring import LEDGER, part_of_app
from sift.main import create_app
from sift.testing.auth import TEST_PIN, establish_session, give_pin
from sift.testing.library import seed_root

pytestmark = pytest.mark.integration

GONE = (
    "Sift couldn't find a file it needed. Someone may have moved or deleted "
    "it, or its drive isn't connected."
)
#: What only a reader of the whole run is told, whatever its files were.
COUNTED = ("Tasks:", "Pace:", "Per ", "Built", "Stages", "video", "image", "MB", "GB", "each")


@dataclass
class Sift:
    """The application over made-up files, read by one signed-in admin."""

    client: TestClient
    app: FastAPI
    admin: str = ""

    def on_its_loop(self, call: Any, *args: Any, **named: Any) -> Any:
        assert self.client.portal is not None
        return self.client.portal.call(functools.partial(call, *args, **named))

    @property
    def database(self) -> Database:
        found: Database = self.app.state.database
        return found

    def sign_in(self, role: str = "admin") -> None:
        user, token, csrf = establish_session(
            self.database.path, role=role, username=f"report-{role}", password="Report-Passw0rd!"
        )
        self.client.cookies.set(SESSION_COOKIE_NAME, token)
        self.client.headers.update({CSRF_HEADER_NAME: csrf})
        if role == "admin":
            self.admin = user

    def give_pin(self) -> None:
        give_pin(self.database.path, self.admin)

    def unlock(self) -> None:
        assert self.client.post("/api/vault/unlock", json={"pin": TEST_PIN}).status_code == 200

    def files(self, count: int, *, hidden: int = 0) -> list[str]:
        """This many files, the first `hidden` of them in the admin's Hidden."""
        ids = [new_id() for _at in range(count)]
        for at, one in enumerate(ids):
            name = f"clip-{one}.mp4"
            self.on_its_loop(
                self.database.execute,
                "INSERT INTO assets (id, identity, media_type, original_filename, added_at)"
                " VALUES (?, ?, 'video', ?, 0)",
                (one, f"digest-{one}", name),
            )
            self.on_its_loop(
                self.database.execute,
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
                " first_seen_at, last_seen_at) VALUES (?, ?, 'root', 'folder', ?, ?, 0, 0)",
                (new_id(), one, name, name),
            )
            if at < hidden:
                self.on_its_loop(
                    self.database.execute,
                    "INSERT INTO asset_user_state (user_id, asset_id, hidden, updated_at)"
                    " VALUES (?, ?, 1, 0)",
                    (self.admin, one),
                )
        return ids

    def scan(self, done: list[str | None], failed: tuple[str | None, ...] = ()) -> RunRecord:
        """A scan's run over these files, closed by the application's own ledger."""
        book: Ledger = part_of_app(self.app, LEDGER)

        async def run() -> RunRecord:
            book.started("probe")
            token = CURRENT_FAMILY.set(Family.SCAN)
            try:
                for _one in done:
                    book.stage("probe.fingerprint", 250.0)
                book.built("pictures", 500.0, files=len(done))
            finally:
                CURRENT_FAMILY.reset(token)
            for one in done:
                book.finished(
                    "probe",
                    duration_ms=1200,
                    ok=True,
                    media_type="video",
                    size_bytes=5_000_000,
                    asset_id=one,
                    arrived=1,
                )
            for one in failed:
                book.finished(
                    "probe",
                    duration_ms=10,
                    ok=False,
                    asset_id=one,
                    failed_with="FileNotFoundError: gone",
                )
            opened = book.open_run(Family.SCAN)
            assert opened is not None
            opened.started_at -= 120
            await book.settle({}, settings={"jobs together": 4})
            found = await book.get(opened.id)
            assert found is not None and found.finished_at is not None
            return found

        made: RunRecord = self.on_its_loop(run)
        return made

    def report(self, run: RunRecord) -> dict[str, Any]:
        answer = self.client.get(f"/api/performance/runs/{run.id}/report")
        assert answer.status_code == 200, answer.text
        read: dict[str, Any] = answer.json()
        return read


@pytest.fixture
def sift(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Sift]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(ledger_module, "RUN_GAP_SECONDS", 0)
    # The reports are read to the word, and a run's length is one of them: a stall adds nothing.
    now = time.time()
    stopped = SimpleNamespace(time=lambda: now, monotonic=time.monotonic)
    monkeypatch.setattr(ledger_module, "time", stopped)

    # The pool settles the ledger on a timer of its own, which would close a run before `scan` does.
    async def _no_workers(self: WorkerPool) -> None: ...

    monkeypatch.setattr(WorkerPool, "start", _no_workers)
    get_settings.cache_clear()
    clips = tmp_path / "clips"
    clips.mkdir()
    with TestClient(app := create_app()) as booted:
        opened = Sift(booted, app)
        seed_root(opened.database.path, "root", folder_id="folder", path=clips, name="clips")
        opened.sign_in()
        yield opened
    get_settings.cache_clear()


def lines_of(report: dict[str, Any]) -> list[str]:
    return str(report["text"]).splitlines()


def test_the_files_in_hidden_are_left_out_until_it_is_open(sift: Sift) -> None:
    sift.give_pin()
    *sealed, broken_sealed, beach, dune, broken = sift.files(7, hidden=4)
    run = sift.scan([*sealed, beach, dune], failed=(broken_sealed, broken))

    report = sift.report(run)
    assert report.get("hidden_left_out") is True
    head, machine, *rest = lines_of(report)
    assert head.endswith("took 2.0 min") and machine.startswith("Machine: ")
    # Beach, dune and the one of the two that failed, as the run's History line counts them.
    assert rest == ["Settings: jobs together 4", "Files: 3", f"Why 1 failed: {GONE}"]
    assert not [one for one in COUNTED if one in "\n".join(rest)]

    sift.unlock()
    report = sift.report(run)
    assert report == {"text": report_text(run), "hidden_left_out": False}
    text = report["text"]
    assert "Files: 5 videos (25 MB)" in text
    assert "Tasks: 5 done, 2 failed" in text and "Pace: 2.5 tasks/min" in text
    assert "probe.fingerprint: 1 s over 5, 0.25 s each" in text


def test_a_reader_with_no_pin_and_nothing_hidden_reads_the_whole_run(sift: Sift) -> None:
    run = sift.scan(list(sift.files(5)))
    assert sift.report(run) == {"text": report_text(run), "hidden_left_out": False}


def test_nothing_in_the_report_tells_that_a_run_had_hidden_files(sift: Sift) -> None:
    """A run with none is read in the same lines as a run with some."""
    sift.give_pin()
    beside, alone = sift.files(5, hidden=3), sift.files(2)
    some, none = sift.report(sift.scan(list(beside))), sift.report(sift.scan(list(alone)))
    assert lines_of(some)[1:] == lines_of(none)[1:]
    assert "Files: 2" in lines_of(none)
    assert some["hidden_left_out"] is none["hidden_left_out"] is True


@pytest.mark.parametrize("hidden", [0, 1])
def test_a_run_over_one_file_counts_it_only_where_it_is_shown(sift: Sift, hidden: int) -> None:
    sift.give_pin()
    run = sift.scan(list(sift.files(1, hidden=hidden)))
    said = [one for one in lines_of(sift.report(run)) if one.startswith("Files")]
    assert said == ([] if hidden else ["Files: 1"])


@pytest.mark.parametrize("was", ["unnamed", "all hidden", "old", "no line"])
def test_a_count_that_is_not_known_is_not_said(sift: Sift, was: str) -> None:
    sift.give_pin()
    files = sift.files(3, hidden=3 if was == "all hidden" else 0)
    # Work about no one file is told of: it's no file of the reader's.
    failed, why = ((None,), [f"Why 1 failed: {GONE}"]) if was == "unnamed" else ((), [])
    run = sift.scan(list(files), failed=failed)
    if was == "old":
        sift.on_its_loop(
            sift.database.execute,
            "UPDATE workbench_decisions SET payload = ? WHERE verb = 'ran'",
            (json.dumps({"files": 3, "new": 3, "jobs_failed": 2}),),
        )
    if was == "no line":
        sift.on_its_loop(
            sift.database.execute, "DELETE FROM workbench_decisions WHERE verb = 'ran'", ()
        )
    report = sift.report(run)
    assert report["hidden_left_out"] is True
    assert lines_of(report)[2:] == ["Settings: jobs together 4", *why]
    sift.unlock()
    assert sift.report(run) == {"text": report_text(run), "hidden_left_out": False}


def test_a_guest_is_refused_the_report(sift: Sift) -> None:
    run = sift.scan(list(sift.files(2)))
    sift.sign_in("guest")
    assert sift.client.get(f"/api/performance/runs/{run.id}/report").status_code == 403


def test_how_long_a_run_waited_is_said_to_every_reader() -> None:
    run = RunRecord(
        id="run",
        family="scan",
        started_at=0,
        finished_at=60,
        stopped=False,
        jobs_done=5,
        jobs_failed=0,
        worker_ms=0,
        files={},
        stages={},
        machine="a box",
        profile="",
        settings={},
        version="1",
        time_left={"right": 90, "stalled": 2},
    )
    said = report_text(run, RunTold(files=1_204)).splitlines()
    assert said[2:] == [
        "Files: 1,204",
        "The time left Sift showed was right in 90% of the run's minutes.",
        "The run waited for other work for 2 minutes.",
    ]
