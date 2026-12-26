# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files a run's own History line keeps as it ends: those it gave up on, and its only one."""

from __future__ import annotations

import json
from typing import Any

import pytest

# Registers `workbench_decisions`, the table a line is written to.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.jobs import ledger as ledger_module
from sift.kernel.jobs import run_failures
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.jobs.run_failures import FilesDone, OnlyFile, RunFailures

pytestmark = pytest.mark.integration

UNREADABLE = "Invalid data found when processing input"
READ = "A file couldn't be read. It may be damaged or only partly downloaded."


async def _file(database: Database, name: str) -> str:
    asset_id = new_id()
    await database.execute(
        "INSERT INTO assets (id, identity, media_type, original_filename, added_at)"
        " VALUES (?, ?, 'video', ?, 0)",
        (asset_id, f"digest-{asset_id}", name),
    )
    return asset_id


async def test_a_run_keeps_the_files_it_gave_up_on_and_why(
    temp_db: Database, content_store: ContentStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await temp_db.initialize_schema()
    ledger = Ledger(temp_db, families_of={"probe": Family.SCAN})
    beach, dune = await _file(temp_db, "beach.mp4"), await _file(temp_db, "dune.mp4")
    # A try that is tried again is counted as a try and is no file's failure.
    ledger.finished("probe", duration_ms=1, ok=False, asset_id=beach)
    for one in (beach, dune, dune):
        ledger.finished("probe", duration_ms=1, ok=False, failed_with=UNREADABLE, asset_id=one)
    ledger.finished("probe", duration_ms=1, ok=False, failed_with="The folder went away.")
    monkeypatch.setattr(ledger_module, "RUN_GAP_SECONDS", 0)
    await ledger.settle({}, settings={})

    (row,) = await temp_db.fetch_all("SELECT payload FROM workbench_decisions WHERE verb = 'ran'")
    kept: dict[str, Any] = json.loads(row["payload"])["failed"]
    assert kept == {
        "total": 3,
        "files": [
            {"why": READ, "n": 2, "files": [[dune, "dune.mp4", []], [beach, "beach.mp4", []]]}
        ],
        "others": [{"why": "The folder went away.", "n": 1}],
    }


async def test_a_run_that_failed_on_very_many_keeps_the_newest_and_counts_them_all(
    temp_db: Database, content_store: ContentStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run_failures, "FAILED_KEPT", 2)
    failures = RunFailures()
    for name in ("a", "b", "c"):
        failures.add(name, READ)
    async with temp_db.write() as connection:
        kept = await failures.kept(connection)
    assert kept["total"] == 3
    assert kept["files"] == [{"why": READ, "n": 3, "files": [["c", None, []], ["b", None, []]]}]


async def _run_of(
    database: Database, monkeypatch: pytest.MonkeyPatch, jobs: list[tuple[str | None, int]]
) -> dict[str, Any]:
    """The payload of a run whose jobs finished this many files each, about this file."""
    ledger = Ledger(database, families_of={"probe": Family.SCAN})
    for asset_id, units in jobs:
        ledger.finished("probe", duration_ms=1, ok=True, asset_id=asset_id, units=units)
    monkeypatch.setattr(ledger_module, "RUN_GAP_SECONDS", 0)
    await ledger.settle({}, settings={})
    (row,) = await database.fetch_all("SELECT payload FROM workbench_decisions WHERE verb = 'ran'")
    held: dict[str, Any] = json.loads(row["payload"])
    return held


async def test_a_run_over_one_file_keeps_which(
    temp_db: Database, content_store: ContentStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await temp_db.initialize_schema()
    beach = await _file(temp_db, "beach.mp4")
    # The walk that found it finished no file.
    kept = await _run_of(temp_db, monkeypatch, [(None, 0), (beach, 1)])
    assert (kept["files"], kept["only"]) == (1, [beach, "beach.mp4", []])


async def test_a_kept_file_says_whose_hidden_it_is_in(
    temp_db: Database, content_store: ContentStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file deleted later has no row left to ask, so the line keeps it."""
    await temp_db.initialize_schema()
    beach = await _file(temp_db, "beach.mp4")
    for user in ("u1", "u2"):
        await temp_db.execute(
            "INSERT INTO users (id, username, password_hash, role, created_at)"
            " VALUES (?, ?, 'x', 'admin', 0)",
            (user, user),
        )
    await temp_db.execute(
        "INSERT INTO viewer_assets (user_id, asset_id, concealed) VALUES ('u1', ?, 1), ('u2', ?, 0)",
        (beach, beach),
    )
    kept = await _run_of(temp_db, monkeypatch, [(beach, 1)])
    assert kept["only"] == [beach, "beach.mp4", ["u1"]]


async def test_files_named_in_a_receipt_each_say_whose_hidden_they_are_in(
    temp_db: Database, content_store: ContentStore
) -> None:
    """A receipt is shown by these: a hidden file named without its user would be named to others."""
    await temp_db.initialize_schema()
    beach, dune = await _file(temp_db, "beach.mp4"), await _file(temp_db, "dune.mp4")
    await temp_db.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at)"
        " VALUES ('u1', 'u1', 'x', 'admin', 0)"
    )
    await temp_db.execute(
        "INSERT INTO viewer_assets (user_id, asset_id, concealed) VALUES ('u1', ?, 1)", (dune,)
    )
    async with temp_db.write() as connection:
        kept = await run_failures.files_as_kept(connection, [dune, "gone", beach])
        assert await run_failures.files_as_kept(connection, []) == []
    assert kept == [[dune, "dune.mp4", ["u1"]], ["gone", None, []], [beach, "beach.mp4", []]]


async def test_a_run_over_several_files_keeps_none(
    temp_db: Database, content_store: ContentStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await temp_db.initialize_schema()
    beach, dune = await _file(temp_db, "beach.mp4"), await _file(temp_db, "dune.mp4")
    assert "only" not in await _run_of(temp_db, monkeypatch, [(beach, 1), (dune, 1), (dune, 1)])


@pytest.mark.parametrize("other", [(None, 1), ("a", 2)])
async def test_work_that_may_have_been_about_another_file_names_none(
    temp_db: Database, other: tuple[str | None, int]
) -> None:
    only = OnlyFile()
    only.add("a", 1)
    only.add(*other)
    async with temp_db.write() as connection:
        assert await only.kept(connection) == {}


async def test_a_run_keeps_which_files_it_finished_and_which_were_new(
    temp_db: Database, content_store: ContentStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """By id alone, the newest first, each once: a second job about a new file leaves it new."""
    await temp_db.initialize_schema()
    ledger = Ledger(temp_db, families_of={"probe": Family.SCAN, "capture": Family.SCAN})
    beach, dune, cove = [await _file(temp_db, f"{one}.mp4") for one in ("beach", "dune", "cove")]
    ledger.finished("probe", duration_ms=1, ok=True, units=0)
    ledger.finished("probe", duration_ms=1, ok=True, asset_id=dune)
    for one in (beach, cove):
        ledger.finished("probe", duration_ms=1, ok=True, asset_id=one, arrived=1)
    ledger.finished("capture", duration_ms=1, ok=True, asset_id=beach)
    monkeypatch.setattr(ledger_module, "RUN_GAP_SECONDS", 0)
    await ledger.settle({}, settings={})

    (row,) = await temp_db.fetch_all("SELECT payload FROM workbench_decisions WHERE verb = 'ran'")
    held = json.loads(row["payload"])
    assert held["each"] == {
        "new": {"ids": [beach, cove], "more": False},
        "files": {"ids": [dune], "more": False},
    }
    assert ".mp4" not in row["payload"]


async def _shown_to(database: Database, user: str, role: str, files: dict[str, int]) -> None:
    """A User and their verdict on each file: 1 in their Hidden, 0 shown."""
    await database.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at) VALUES (?, ?, 'x', ?, 0)",
        (user, user, role),
    )
    for asset_id, concealed in files.items():
        await database.execute(
            "INSERT OR REPLACE INTO viewer_assets (user_id, asset_id, concealed) VALUES (?, ?, ?)",
            (user, asset_id, concealed),
        )


async def test_a_run_keeps_by_admin_how_many_of_its_files_they_were_not_shown(
    temp_db: Database, content_store: ContentStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Past the list by number, on it by place. A guest is refused the record, so none is kept."""
    await temp_db.initialize_schema()
    monkeypatch.setattr(run_failures, "DONE_KEPT", 2)
    a, b, c, d, e = [await _file(temp_db, f"{one}.mp4") for one in "abcde"]
    await _shown_to(temp_db, "all", "admin", dict.fromkeys((a, b, c, d, e), 0))
    await _shown_to(temp_db, "some", "admin", {a: 1, b: 1, c: 0, d: 0, e: 1})
    await _shown_to(temp_db, "guest", "guest", {a: 1})
    ledger = Ledger(temp_db, families_of={"probe": Family.SCAN})
    for one, new in ((a, 1), (a, 0), (b, 0), (c, 0), (d, 0), (e, 1)):
        ledger.finished("probe", duration_ms=1, ok=True, asset_id=one, arrived=new)
        await ledger.settle({"probe": 1}, settings={})
        # Asked about on the timer, so a long run holds one tick's files.
        assert ledger._open[Family.SCAN].done.let_go == []
    ledger.finished("probe", duration_ms=1, ok=True, units=2)
    monkeypatch.setattr(ledger_module, "RUN_GAP_SECONDS", 0)
    await ledger.settle({}, settings={})

    (row,) = await temp_db.fetch_all("SELECT payload FROM workbench_decisions WHERE verb = 'ran'")
    held = json.loads(row["payload"])
    assert held["each"] == {
        "new": {"ids": [e, a], "more": False},
        "files": {"ids": [], "more": True},
    }
    assert held["hidden"] == {
        "unnamed": 2,
        "again": {a: [2, 1]},
        "users": {"some": [1, 0, [0, 1]]},
    }


async def test_a_file_gone_before_it_was_asked_about_is_kept_as_not_shown(
    temp_db: Database, content_store: ContentStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await temp_db.initialize_schema()
    beach = await _file(temp_db, "beach.mp4")
    await _shown_to(temp_db, "admin", "admin", {beach: 0})
    kept = await _run_of(temp_db, monkeypatch, [(beach, 1), ("gone", 1)])
    assert kept["hidden"]["users"] == {"admin": [0, 0, [0]]}


async def test_the_files_let_go_are_asked_about_as_the_run_goes(monkeypatch: Any) -> None:
    """In statements of a bounded length; what is let go during one is asked about next."""
    monkeypatch.setattr(run_failures, "DONE_KEPT", 1)
    monkeypatch.setattr(run_failures, "ASKED_TOGETHER", 2)
    done, asked = FilesDone(), []

    async def read(sql: str, params: Any) -> Any:
        if "FROM users" in sql:
            return [{"id": "u"}]
        ids = json.loads(params["ids"])
        asked.append(sorted(ids))
        if len(asked) == 1:
            for one in ("e", "f"):
                done.add(one, 1, new=False)
        return [{"asset_id": one} for one in ids]

    for one in "abcd":
        done.add(one, 1, new=True)
    await done.ask(read)
    assert (
        sorted(one for ids in asked for one in ids) == ["a", "b", "c"] and max(map(len, asked)) == 2
    )
    assert (done.past, done.let_go) == ({"u": (3, 3)}, [("e", (1, 0))])
    done.add("g", 1, new=False)
    assert [one for one, _counted in done.let_go] == ["e", "f"]
    await done.ended(read)
    # `e` and `f` were let go, and `g` had no room beside the one new file.
    assert done.hidden == {"unnamed": 0, "again": {}, "users": {"u": [6, 3, [0]]}}
    before = done.hidden
    await done.ended(read)
    assert done.hidden == before


async def test_a_run_outside_the_long_passes_holds_no_files(temp_db: Database) -> None:
    """It writes no line, so what it let go would only pile up."""
    ledger = Ledger(temp_db, families_of={})
    ledger.finished("transcode", duration_ms=1, ok=True, asset_id="a")
    assert ledger._open[Family.OTHER].done == FilesDone()


async def test_failures_past_those_kept_by_name_say_whose_hidden_they_were_in(
    temp_db: Database, content_store: ContentStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await temp_db.initialize_schema()
    monkeypatch.setattr(run_failures, "FAILED_KEPT", 1)
    a, b, c = [await _file(temp_db, f"{one}.mp4") for one in "abc"]
    await _shown_to(temp_db, "admin", "admin", {a: 1, b: 0, c: 1})
    failures = RunFailures()
    for one in (a, b, c):
        failures.add(one, READ)
    await failures.ended(temp_db.fetch_all)
    async with temp_db.write() as connection:
        assert (await failures.kept(connection))["past"] == {"admin": {READ: 1}}


async def test_a_run_over_one_file_keeps_no_list_beside_it(
    temp_db: Database, content_store: ContentStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await temp_db.initialize_schema()
    beach = await _file(temp_db, "beach.mp4")
    assert "each" not in await _run_of(temp_db, monkeypatch, [(beach, 1), (beach, 1)])


def test_a_long_run_keeps_the_newest_files_with_the_new_ones_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(run_failures, "DONE_KEPT", 3)
    done = FilesDone()
    done.add("n1", 1, new=True)
    for one in ("a", "b", "c", "d"):
        done.add(one, 1, new=False)
    assert done.kept() == {
        "each": {"new": {"ids": ["n1"], "more": False}, "files": {"ids": ["d", "c"], "more": True}}
    }
    for one in ("n2", "n3", "n4"):
        done.add(one, 1, new=True)
    assert done.kept() == {
        "each": {
            "new": {"ids": ["n4", "n3", "n2"], "more": True},
            "files": {"ids": [], "more": True},
        }
    }


def test_a_run_holds_no_more_than_it_keeps_however_many_files_it_finishes() -> None:
    done = FilesDone()
    for at in range(1_000):
        done.add(f"n{at}", 1, new=True)
        done.add(f"f{at}", 1, new=False)
    assert len(done.new) == len(done.files) == run_failures.DONE_KEPT == 100
    each = done.kept()["each"]
    assert isinstance(each, dict)
    assert sum(len(one["ids"]) for one in each.values()) == run_failures.DONE_KEPT


def test_others_cut_short_at_the_end_are_said_to_be_part(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_failures, "DONE_KEPT", 3)
    done = FilesDone()
    for one in ("n1", "n2"):
        done.add(one, 1, new=True)
    for one in ("a", "b"):
        done.add(one, 1, new=False)
    assert done.kept() == {
        "each": {
            "new": {"ids": ["n2", "n1"], "more": False},
            "files": {"ids": ["b"], "more": True},
        }
    }


def test_a_file_found_new_by_a_later_job_moves_to_the_new_ones() -> None:
    done = FilesDone()
    done.add("a", 1, new=False)
    done.add("a", 1, new=True)
    assert done.kept() == {
        "each": {"new": {"ids": ["a"], "more": False}, "files": {"ids": [], "more": False}}
    }


@pytest.mark.parametrize("unnamed", [(None, 1), ("b", 2)])
def test_work_about_files_it_does_not_name_leaves_the_list_saying_it_is_part(
    unnamed: tuple[str | None, int],
) -> None:
    done = FilesDone()
    done.add(*unnamed, new=False)
    assert done.kept() == {}
    done.add("a", 1, new=False)
    done.add("a-walk", 0, new=False)
    assert done.kept() == {
        "each": {"new": {"ids": [], "more": False}, "files": {"ids": ["a"], "more": True}}
    }
