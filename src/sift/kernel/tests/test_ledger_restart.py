# SPDX-License-Identifier: AGPL-3.0-or-later
"""A run that was open when Sift stopped: ended if its work had, interrupted if not, and canceled
only where somebody canceled it."""

from __future__ import annotations

import json
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
import time
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# The `ran` event lands in the workbench's table, which the workbench slice registers.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.config import get_settings
from sift.kernel.db import Database
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.ledger import Ledger, report_text
from sift.main import create_app

pytestmark = pytest.mark.integration

FAMILIES = {"scan": Family.SCAN, "thumbnail": Family.GENERATE, "backup_run": Family.OTHER}
ENDED_AT = 1_700_000_056


def _book(database: Database) -> Ledger:
    return Ledger(database, families_of=FAMILIES)


async def _user(database: Database) -> None:
    await database.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at)"
        " VALUES ('user-1', 'user-1', 'x', 'admin', 1)"
    )


async def _ran(database: Database) -> list[dict[str, object]]:
    rows = await database.fetch_all(
        "SELECT actor_kind, payload FROM workbench_decisions WHERE verb = 'ran'"
    )
    return [{"by": row["actor_kind"], **json.loads(str(row["payload"]))} for row in rows]


@pytest.fixture
async def database(temp_db: Database) -> Database:
    await temp_db.initialize_schema()
    await _user(temp_db)
    return temp_db


async def test_a_run_whose_work_was_done_when_sift_was_ended_is_not_canceled(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its batch's gap had not passed, so its row was open. It ended when its work did."""
    book = _book(database)
    book.started("scan", requested_by="user-1")
    book.finished("scan", duration_ms=10, ok=True, units=4, media_type="video")
    await book.settle({"scan": 1}, settings={})
    monkeypatch.setattr(time, "time", lambda: float(ENDED_AT))
    await book.settle({}, settings={})
    assert (await book.recent())[0].finished_at is None

    monkeypatch.undo()
    again = _book(database)
    await again.start({"thumbnail": 3})

    last = await again.last_run(Family.SCAN)
    assert last is not None and not last.stopped and last.finished_at == ENDED_AT
    (line,) = await _ran(database)
    assert line["by"] == "user" and line["stopped"] is False and line["files"] == 4
    assert "new" not in line, "only the process that ran it knew how many were new"


@pytest.mark.parametrize("due", [{"thumbnail": 5}, {"scan": 1}])
async def test_a_run_with_work_left_when_sift_stopped_was_not_canceled_and_is_not_the_last_run(
    database: Database, due: dict[str, int]
) -> None:
    """The queue kept its work, or the read that feeds it had more to hand it."""
    book = _book(database)
    book.started("thumbnail", products=["pictures"])
    book.finished("thumbnail", duration_ms=10, ok=True)
    await book.settle(due, settings={})
    await book.close(due)

    again = _book(database)
    await again.start(due)

    (row,) = await again.recent()
    assert row.finished_at is not None and row.interrupted and not row.stopped
    assert await again.last_run(Family.GENERATE) is None
    assert await again.last_run_for(["pictures"], Family.GENERATE) is None
    assert await again.last_runs_for([(["pictures"], Family.GENERATE)]) == [None]
    (line,) = await _ran(database)
    assert line["interrupted"] is True and line["stopped"] is False
    assert line["jobs_done"] == 1
    assert "(Sift stopped before it was done)" in report_text(row)


async def test_a_run_cut_short_before_it_did_anything_leaves_no_line(database: Database) -> None:
    book = _book(database)
    await book._write(book.started("thumbnail"), ENDED_AT)

    await _book(database).start({"thumbnail": 3})

    assert await _ran(database) == []


async def test_a_run_somebody_canceled_before_sift_was_ended_still_says_so(
    database: Database,
) -> None:
    book = _book(database)
    run = book.started("thumbnail")
    book.stopped_by_hand(["thumbnail"])
    await book._write(run, ENDED_AT)

    again = _book(database)
    await again.start({"thumbnail": 1})

    last = await again.last_run(Family.GENERATE)
    assert last is not None and last.stopped
    (line,) = await _ran(database)
    assert line["stopped"] is True


async def test_a_stop_ends_the_runs_whose_work_is_done_with_all_they_know(
    database: Database,
) -> None:
    book = _book(database)
    book.started("scan", requested_by="user-1")
    book.finished("scan", duration_ms=10, ok=True, units=4, arrived=2)
    book.finished("thumbnail", duration_ms=10, ok=True)
    book.finished("backup_run", duration_ms=10, ok=True)
    await book.close({"thumbnail": 5})

    assert book.open_run(Family.SCAN) is None and book.open_run(Family.OTHER) is None
    (line,) = await _ran(database)
    assert line["family"] == "scan" and line["new"] == 2 and line["stopped"] is False
    open_still = [one.family for one in await book.recent() if one.finished_at is None]
    assert open_still == ["generate"]


async def test_the_app_ends_the_runs_a_kill_left_as_it_starts_and_its_own_as_it_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    path = tmp_path / "data" / "sift.sqlite3"
    path.parent.mkdir()
    database = Database(path)
    await database.connect()
    await database.initialize_schema()
    killed = _book(database)
    await killed._write(killed.started("scan"), ENDED_AT)
    await database.close()

    def ended() -> dict[str, tuple[int | None, int]]:
        with closing(sqlite3.connect(path)) as raw:
            rows = raw.execute("SELECT family, finished_at, stopped FROM work_runs").fetchall()
        return {str(family): (at, stopped) for family, at, stopped in rows}

    app = create_app()
    with TestClient(app):
        assert ended() == {"scan": (ENDED_AT, 0)}
        app.state.ledger.finished("preview", duration_ms=10, ok=True)
    at, stopped = ended()["generate"]
    assert at is not None and stopped == 0
    get_settings.cache_clear()
