# SPDX-License-Identifier: AGPL-3.0-or-later
"""The statement ledger's rules: a rise, a new statement, a library walk and growth are caught."""

from __future__ import annotations

import asyncio
import re
import sqlite3
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.access import Repository, visibility_refill
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore
from sift.kernel.content.backlog import BUILD_TASK
from sift.kernel.db import Database, StatementRun, statement_budget
from sift.kernel.db_judged import statement_name
from sift.kernel.db_writer import PagePacer
from sift.kernel.jobs import queue_switchboard
from sift.kernel.jobs.queue_settle import _ADD_TO_WEIGHT
from sift.slices.auth.service import _TOUCH_SESSION
from sift.slices.tasks import service as tasks_service
from sift.testing import (
    statement_asks,
    statement_passes,
    statement_plans,
    statement_selection,
    statement_steps,
)
from sift.testing import statement_ledger as ledger
from sift.testing.fixture_library import fixture_library, questions

SMALL, LARGE = ledger.SIZES


def _seen(steps: int, *, stage: str = "db.read", scans: list[str] | None = None) -> ledger.Seen:
    return ledger.Seen(
        stage=stage, steps=steps, count=1, requests={"admin GET /x"}, scans=scans or []
    )


def _walks(
    small: int, large: int, *, stage: str = "db.read", scans: list[str] | None = None
) -> dict[int, dict[str, ledger.Seen]]:
    return {
        SMALL: {"select:a#1": _seen(small, stage=stage, scans=scans)},
        LARGE: {"select:a#1": _seen(large, stage=stage, scans=scans)},
    }


def _recorded(small: int, large: int, **more: object) -> dict[str, object]:
    return {
        "select:a#1": {
            "stage": "db.read",
            "steps": {str(SMALL): small, str(LARGE): large},
            **more,
        }
    }


def test_a_statement_costlier_than_its_record_is_caught() -> None:
    assert ledger.rises(_recorded(1000, 1000), _walks(1000, 1301)) != []
    # The noise allowance: a tenth and two hundred steps.
    assert ledger.rises(_recorded(1000, 1000), _walks(1000, 1300)) == []


def test_a_statement_the_record_never_saw_is_caught() -> None:
    assert ledger.unrecorded({}, _walks(10, 10)) != []
    assert ledger.unrecorded(_recorded(10, 10), _walks(10, 10)) == []


def test_a_statement_growing_with_the_library_is_caught_unless_priced() -> None:
    assert ledger.growth({}, _walks(1000, 4000)) != []
    assert ledger.growth(_recorded(1000, 4000, per="person"), _walks(1000, 4000)) == []
    assert ledger.growth({}, _walks(1000, 1600)) == []
    assert ledger.growth({}, _walks(1000, 9000, stage=ledger.SWEEP)) == []
    # A priced statement may grow as its record does, and no faster.
    assert ledger.growth(_recorded(1000, 16000, per="file"), _walks(1000, 16000)) == []
    assert ledger.growth(_recorded(1000, 4000, per="file"), _walks(1000, 16000)) != []


def test_a_statement_priced_by_the_viewers_rows_is_held_to_them() -> None:
    """Grown on the larger library as much as on the smaller one given as many of the viewer's
    rows: those rows. Grown further: the library, refused."""
    priced = _recorded(1000, 4000, per="viewer")
    rowed = {"select:a#1": _seen(3900)}
    assert ledger.viewer_priced(priced, _walks(1000, 4000), rowed) == []
    assert ledger.viewer_priced(priced, _walks(1000, 4000), {"select:a#1": _seen(1100)}) != []
    # Not run by the third walk: nothing proves it.
    assert ledger.viewer_priced(priced, _walks(1000, 4000), {}) != []
    # Any other pricing is not this check's.
    assert ledger.viewer_priced(_recorded(1000, 4000, per="library"), _walks(1000, 4000), {}) == []


def test_a_new_library_walk_is_caught_and_a_recorded_one_is_not() -> None:
    walked = _walks(10, 10, scans=["assets"])
    assert ledger.scans(_recorded(10, 10), walked) != []
    assert ledger.scans(_recorded(10, 10, scans=["assets"]), walked) == []


def _scanned(path: Path, sql: str, params: tuple[object, ...]) -> list[str]:
    asked = (path, sql, params)
    return statement_plans.scanned(
        statement_plans.plan_of(*asked), sql, statement_plans.rewound(*asked)
    )


def test_a_plan_names_the_library_tables_it_walks(tmp_path: Path) -> None:
    path = tmp_path / "plan.sqlite3"
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE assets (id TEXT PRIMARY KEY, size INTEGER)")
    connection.execute("CREATE TABLE notes (id TEXT PRIMARY KEY, size INTEGER)")
    connection.close()
    walking = "SELECT a.id FROM assets a WHERE a.size > ?"
    assert _scanned(path, walking, (1,)) == ["assets"]
    seeking = "SELECT id FROM assets WHERE id = ?"
    assert _scanned(path, seeking, ("x",)) == []
    small = "SELECT id FROM notes WHERE size > ?"
    assert _scanned(path, small, (1,)) == []
    assert statement_plans.plan_of(path, "SELECT nothing FROM nowhere", ()) == []


def test_an_alias_is_read_from_the_clause_that_names_it(tmp_path: Path) -> None:
    """One alias for a table-valued function in one scope and a library table in another: the
    function's walk is not the table's, and the table's own walk is still caught."""
    path = tmp_path / "plan.sqlite3"
    connection = sqlite3.connect(path)
    connection.execute(
        "CREATE TABLE viewer_assets (user_id TEXT, asset_id TEXT, seen INTEGER,"
        " PRIMARY KEY (user_id, asset_id)) WITHOUT ROWID"
    )
    connection.close()
    beside = (
        "SELECT v.value FROM json_each(?) AS v WHERE EXISTS"
        " (SELECT 1 FROM viewer_assets v WHERE v.user_id = 'u' AND v.asset_id = 'a')"
    )
    assert _scanned(path, beside, ("[1]",)) == []
    walked = (
        "SELECT v.value FROM json_each(?) v WHERE EXISTS"
        " (SELECT 1 FROM viewer_assets v WHERE v.seen > 1)"
    )
    assert _scanned(path, walked, ("[1]",)) == ["viewer_assets"]
    # The newest of a table is read from its end with no walk; the walk is the function's.
    newest = "SELECT v.value, (SELECT MAX(v.user_id) FROM viewer_assets v) FROM json_each(?) AS v"
    assert _scanned(path, newest, ("[1]",)) == []
    comma = "SELECT g.key, v.value FROM json_each(?) g, json_each(g.value) v"
    assert _scanned(path, comma, ("[[1]]",)) == []
    # One alias for two tables: either may be the one walked.
    both = "SELECT 1 FROM viewer_assets x UNION ALL SELECT 1 FROM folders x"
    either = {"folders", "viewer_assets"}
    assert statement_plans.scanned(["SCAN x"], both, either) == sorted(either)


def test_a_list_the_statement_built_is_not_the_table_sharing_its_alias(tmp_path: Path) -> None:
    """A walk of a kept list under an alias a library table has elsewhere is the list's; the
    table's own walk is caught beside it, and so is a walk that builds an automatic index."""
    path = tmp_path / "plan.sqlite3"
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE assets (id TEXT PRIMARY KEY, size INTEGER)")
    connection.execute("CREATE TABLE notes (size INTEGER)")
    connection.close()
    listed = (
        "WITH kept(id) AS MATERIALIZED (SELECT value FROM json_each(?))"
        " SELECT a.id FROM kept a WHERE EXISTS (SELECT 1 FROM assets a WHERE a.id = {})"
    )
    sought = listed.format("'x'")
    assert any(
        step.startswith("SCAN a") for step in statement_plans.plan_of(path, sought, ("[1]",))
    )
    assert _scanned(path, sought, ("[1]",)) == []
    assert _scanned(path, listed.format("'x' OR a.size > 1"), ("[1]",)) == ["assets"]
    indexed = "SELECT 1 FROM notes n CROSS JOIN assets a ON a.size = n.size"
    assert any("AUTOMATIC" in step for step in statement_plans.plan_of(path, indexed, ()))
    assert _scanned(path, indexed, ()) == ["assets"]
    # A small table too, where a walk planned it: it may hold a row for every file by then.
    other = "SELECT 1 FROM assets a CROSS JOIN notes n ON n.size = a.size"
    assert _scanned(path, other, ()) == ["assets"]
    assert statement_plans.walked_by(path, [(other, ())]) == [["assets", "notes"]]


def test_a_walks_statements_are_planned_on_one_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each connection parses the whole schema, which cost a walk more than its requests did."""
    path = tmp_path / "plan.sqlite3"
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE assets (id TEXT PRIMARY KEY, size INTEGER)")
    connection.close()
    opened: list[object] = []
    opening = sqlite3.connect

    def counted(*args: Any, **kwargs: Any) -> Any:
        opened.append(args)
        return opening(*args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", counted)
    asked = [
        ("SELECT id FROM assets WHERE size > ?", (1,)),
        ("SELECT size FROM assets WHERE id = ?", ("x",)),
    ]
    assert statement_plans.walked_by(path, asked) == [["assets"], []]
    assert len(opened) == 1


def test_a_statement_with_no_plan_is_refused_and_not_read_as_walking_nothing(
    tmp_path: Path,
) -> None:
    """Heard with no values (run over many rows), with Sift's own functions, or over the
    connection's own table, a statement is planned like any other."""
    path = tmp_path / "plan.sqlite3"
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE assets (id TEXT PRIMARY KEY, size INTEGER)")
    connection.close()
    asked = [
        ("CREATE TEMP TABLE IF NOT EXISTS batch (id TEXT)", ()),
        ("UPDATE assets SET size = ? WHERE size > ?", ()),
        ("SELECT casefold(id) FROM assets", ()),
        ("DELETE FROM assets WHERE id IN (SELECT id FROM temp.batch)", ()),
    ]
    assert statement_plans.walked_by(path, asked) == [[], ["assets"], ["assets"], []]
    with pytest.raises(AssertionError, match="nowhere"):
        statement_plans.walked_by(path, [("SELECT nothing FROM nowhere", ())])


def test_a_delete_is_planned_with_the_tables_that_point_at_its_rows(tmp_path: Path) -> None:
    """The application's connections keep foreign keys, so a delete reads a table that points at
    its rows, whole where no index leads by it; and a pragma the walk ran changes no other plan."""
    path = tmp_path / "plan.sqlite3"
    connection = sqlite3.connect(path)
    connection.executescript(
        "CREATE TABLE assets (id TEXT PRIMARY KEY);"
        "CREATE TABLE song_files (id TEXT, origin TEXT REFERENCES assets(id) ON DELETE SET NULL);"
    )
    connection.close()
    gone = ("DELETE FROM assets WHERE id = ?", ("x",))
    asked = [gone, ("PRAGMA foreign_keys=OFF", ()), gone]
    assert statement_plans.walked_by(path, asked) == [["song_files"], [], ["song_files"]]


@pytest.fixture(scope="module")
def temp(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Where the walk makes its folder, as the ledger's script has it make one."""
    return tmp_path_factory.mktemp("temp")


@pytest.fixture(scope="module")
def walked(temp: Path) -> ledger.Walk:
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(tempfile, "tempdir", str(temp))
        # By day, and asked at every claim: the walk may not depend on the hour it is run at.
        patch.setattr(tasks_service, "is_open", lambda start, end, at: False)
        patch.setattr(queue_switchboard, "READINESS_FRESH_FOR_SECONDS", 0)
        return ledger.walk(300)


def test_a_walk_leaves_no_folder_behind(walked: ledger.Walk, temp: Path) -> None:
    """A file still open keeps its folder on Windows, and nothing says so."""
    assert walked.seen and not walked.library.path.exists()
    assert list(temp.iterdir()) == []


def _left_running(during: str | None) -> asyncio.Task[None]:
    async def work() -> None:
        await asyncio.sleep(0.05)

    token = ledger._DURING.set(during)
    try:
        # As a request starts it: with no name.
        return asyncio.create_task(work())
    finally:
        ledger._DURING.reset(token)


async def test_the_walk_waits_for_whatever_a_request_left_running() -> None:
    """Named or not, by the request it was started for; what the start began runs on for good."""
    by_a_request, by_the_start = _left_running("admin GET /x"), _left_running(ledger.BOOT)
    joined = _left_running(None)
    assert not ledger._is_behind(joined)
    joined.set_name(BUILD_TASK)
    assert [ledger._is_behind(one) for one in (by_a_request, by_the_start, joined)] == [
        True,
        False,
        True,
    ]
    await ledger._behind_done()
    assert by_a_request.done() and joined.done()
    await by_the_start


async def test_work_that_never_ends_behind_an_answer_fails_the_walk_by_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ledger, "BEHIND_SECONDS", 0.0)
    left = _left_running("admin GET /x")
    with pytest.raises(AssertionError, match=f"{left.get_name()} .*work"):
        await ledger._behind_done()
    await left


def test_a_running_steps_own_writes_are_priced(walked: ledger.Walk) -> None:
    """The pool never runs in the walk, so a step's weight write is priced by the walk's own."""
    weighed = walked.seen.get(statement_name(_ADD_TO_WEIGHT))
    assert weighed is not None and weighed.requests == {statement_steps.STEP} and weighed.steps > 0


def test_what_no_request_asks_is_priced(walked: ledger.Walk) -> None:
    asked = {request for one in walked.seen.values() for request in one.requests}
    assert {statement_steps.LEFT_TO_ANOTHER, statement_steps.LET_GO, statement_steps.NAMED} <= asked


def test_the_last_seen_stamp_is_priced_however_fast_the_walk_is(walked: ledger.Walk) -> None:
    """Written once an interval, so by each user's first request and not by the clock."""
    stamped = walked.seen.get(statement_name(_TOUCH_SESSION))
    first = {
        next(label for label in walked.statuses if label.startswith(who))
        for who in ("admin", "guest")
    }
    assert stamped is not None and stamped.requests == first and stamped.count == 1


def test_the_record_only_falls_on_its_own() -> None:
    kept = _recorded(1000, 1000)
    fell, refused = ledger.updated(kept, _walks(500, 500), {})
    assert refused == [] and fell["select:a#1"]["steps"] == {str(SMALL): 500, str(LARGE): 500}
    _same, refused = ledger.updated(kept, _walks(1000, 2000), {})
    assert refused != []
    rose, refused = ledger.updated(
        kept, _walks(1000, 2000), {"select:a#1": ledger.Raise("why", "file")}
    )
    assert refused == [] and rose["select:a#1"]["steps"][str(LARGE)] == 2000
    assert rose["select:a#1"]["why"] == "why" and rose["select:a#1"]["per"] == "file"
    _new, refused = ledger.updated({}, _walks(10, 10), {})
    assert refused != []
    new, refused = ledger.updated({}, _walks(10, 10), {"select:a#1": ledger.Raise("new")})
    assert refused == [] and "select:a#1" in new
    gone, refused = ledger.updated(
        {**kept, "select:b#2": kept["select:a#1"]}, _walks(1000, 1000), {}
    )
    assert refused == [] and "select:b#2" not in gone
    _scan, refused = ledger.updated(kept, _walks(1000, 1000, scans=["assets"]), {})
    assert refused != []
    _unseen, refused = ledger.updated(kept, _walks(1000, 1000), {"select:z#9": ledger.Raise("x")})
    assert refused != []


def test_the_record_keeps_nothing_a_slower_machine_would_change() -> None:
    """The same walk seen twice, its paced work run in more pages the second time: one record."""
    quick, slow = _walks(1000, 1000), _walks(1000, 1000)
    for seen in slow.values():
        seen["select:a#1"].count = 43
    assert ledger.first_block(quick) == ledger.first_block(slow)
    kept = ledger.first_block(quick)
    assert ledger.updated(kept, slow, {}) == (kept, [])
    assert ledger.updated(kept, slow, {"select:a#1": ledger.Raise("why")})[0]["select:a#1"] == {
        **kept["select:a#1"],
        "why": "why",
    }


def test_a_walk_before_ready_is_caught_unless_its_reason_is_recorded() -> None:
    walked = _walks(10, 10, scans=["folders"])
    walked[SMALL]["select:a#1"].requests.add(ledger.BOOT)
    assert ledger.boot_scans(_recorded(10, 10), walked) != []
    exempt, refused = ledger.updated(
        _recorded(10, 10, scans=["folders"]), walked, {"select:a#1": ledger.Raise("why", boot=True)}
    )
    assert refused == [] and exempt["select:a#1"]["boot_why"] == "why"
    assert ledger.boot_scans(exempt, walked) == []
    assert ledger.boot_scans(_recorded(10, 10), _walks(10, 10, scans=["folders"])) == []
    # The boot's own housekeeping is judged by its walks alone.
    booting = _walks(10, 9000)
    for seen in booting.values():
        seen["select:a#1"].requests = {ledger.BOOT}
    assert ledger.unrecorded({}, booting) == []
    assert ledger.growth({}, booting) == []
    assert ledger.rises(_recorded(1, 1), booting) == []
    added, refused = ledger.updated({}, booting, {})
    assert refused == [] and "select:a#1" in added


def test_the_first_record_marks_what_already_grows_or_walks() -> None:
    block = ledger.first_block(_walks(1000, 4000, scans=["assets"]))
    assert block["select:a#1"]["per"] == "library"
    assert block["select:a#1"]["scans"] == ["assets"]
    assert block["select:a#1"]["why"] == ledger.STARTING_WHY


async def test_a_dropped_index_shows_as_a_rise(tmp_path: Path) -> None:
    """The ledger end to end on a small library: the same question, priced before and after the
    index it seeks by is dropped, is a rise the gate refuses."""
    lib = await fixture_library(2_000, 3, tmp_path / "small.sqlite3")
    heard: list[StatementRun] = []
    statement_budget().heard = heard
    try:
        before = await _newest_page(tmp_path, lib)
        connection = sqlite3.connect(lib.path)
        # Both indexes the newest page can seek a file's copies by: either alone stands in.
        connection.execute("DROP INDEX ix_loc_present")
        connection.execute("DROP INDEX ix_loc_asset")
        connection.close()
        after = await _newest_page(tmp_path, lib)
    finally:
        statement_budget().heard = None
    name = before.name
    assert after.name == name
    recorded = {name: {"stage": before.stage, "steps": {str(SMALL): before.steps}}}
    walked = {SMALL: {name: ledger.Seen(stage=after.stage, steps=after.steps, requests={"probe"})}}
    assert ledger.rises(recorded, walked) != []


async def _newest_page(tmp_path: Path, lib: object) -> StatementRun:
    database = Database(lib.path, readers=1)  # type: ignore[attr-defined]
    await database.connect()
    heard = statement_budget().heard
    assert heard is not None
    try:
        settings = Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")
        access = Repository(database, ContentStore(database, settings))
        asked = await questions(database, access, lib)  # type: ignore[arg-type]
        heard.clear()
        await asked["admin page, newest"]()
        return heard[-1]
    finally:
        await database.close()


def test_a_walk_runs_every_pass_whole_and_prices_it_apart(walked: ledger.Walk) -> None:
    """A job nobody ran is a job nobody priced; `run` refuses one that does not end done."""
    ran = {during for one in walked.seen.values() for during in one.requests}
    kinds = {kind for kind, _ in statement_passes.passes(walked.library, "")}
    assert {f"pass {kind}" for kind in kinds} <= ran
    for name, one in walked.seen.items():
        assert {during.startswith("pass ") for during in one.requests} == {
            name.endswith(ledger.IN_A_PASS)
        }


def test_a_kept_selection_is_made_acted_on_and_let_go(walked: ledger.Walk) -> None:
    asked = {request for one in walked.seen.values() for request in one.requests}
    asks = {
        f"admin {one}"
        for one in (
            statement_selection.SELECT,
            statement_selection.READ,
            statement_selection.TAG,
            statement_selection.CLEAR,
        )
    }
    tasks = {f"pass {kind}" for kind in statement_selection.TASKS}
    assert asks | tasks | {f"guest {statement_selection.SELECT}"} <= asked


def test_a_pass_does_not_raise_what_a_screen_may_cost() -> None:
    def ran(steps: int) -> StatementRun:
        return StatementRun("db.read", "select:t#1", steps, "SELECT 1", ())

    seen = ledger._tallied([("admin GET /api/t", ran(16)), ("pass scan", ran(9_000))])
    assert {name: one.steps for name, one in seen.items()} == {
        "select:t#1": 16,
        "select:t#1@pass": 9_000,
    }


def test_the_walks_pages_do_not_follow_the_machines_speed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(PagePacer, "held", ledger.as_if_quick)

    def sizes(held_ms: float) -> list[int]:
        pacer, found = PagePacer(100, most=5_000, least=10), []
        for _ in range(8):
            found.append(pacer.size)
            pacer.held(held_ms)
        return found

    assert sizes(1.0) == sizes(900.0)
    assert sizes(900.0)[-1] == 5_000


def test_every_run_of_pages_is_sized_by_the_one_setting() -> None:
    """The walk sets `visibility_refill.PACED`; a run that makes its own sizes follows the clock."""
    source = Path(visibility_refill.__file__).parents[2]
    own = [
        path.relative_to(source).as_posix()
        for path in source.rglob("*.py")
        if "tests" not in path.parts and re.search(r"\bPaced\(\)", path.read_text(encoding="utf-8"))
    ]
    assert own == []


def test_every_read_of_an_area_is_answered(walked: ledger.Walk) -> None:
    """A refusal runs no statement worth a price, so a route that turns its ask away says so."""
    names: defaultdict[str, str] = defaultdict(lambda: "typed")
    asked = statement_asks.reads(walked.library, names) + statement_asks.faces(
        walked.library, names
    )
    assert len(asked) > 100
    answered = {(who, label): walked.statuses[f"{who} {label}"] for who, label, _ in asked}
    assert {ask: status for ask, status in answered.items() if status != 200} == {}


def test_a_read_that_is_owed_is_one_an_area_would_ask(
    walked: ledger.Walk, monkeypatch: pytest.MonkeyPatch
) -> None:
    owed = set(statement_asks.OWED)
    monkeypatch.setattr(statement_asks, "OWED", {})
    names: defaultdict[str, str] = defaultdict(lambda: "typed")
    every = statement_asks.reads(walked.library, names) + statement_asks.faces(
        walked.library, names
    )
    assert owed <= {f"{who} {label}" for who, label, _ in every}
    assert not owed & set(walked.statuses)
