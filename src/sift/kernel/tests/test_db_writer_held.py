# SPDX-License-Identifier: AGPL-3.0-or-later
"""A write block that holds the writer is said while it holds it and when it lets go.

Every write in the application queues behind the one writer, and a block that runs for minutes
stalls the jobs, the polls and the screens together, so the log goes silent at the moment it is
needed. The writer itself keeps talking: a line every few seconds while a block is held past
`WRITER_HELD_SECONDS`, naming the statement it is on, and one line at the end for a block over
`WRITE_HELD_BUDGET_MS`.
"""

from __future__ import annotations

import ast
import asyncio
from pathlib import Path
from typing import Any, cast

import pytest

import sift
from sift.kernel import db as db_module
from sift.kernel import db_writer
from sift.kernel.access.merge_pages import paced
from sift.kernel.db import Database
from sift.kernel.db_base import Connection
from sift.kernel.db_judged import Run, _JudgedWriter, in_one_trip
from sift.kernel.db_writer import PagePacer
from sift.testing.eventually import until

pytestmark = pytest.mark.integration


@pytest.fixture
def lines(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    said: list[tuple[str, dict[str, Any]]] = []
    from sift.kernel import db_writer

    for spoken in (db_module.log, db_writer.log):
        monkeypatch.setattr(spoken, "debug", lambda event, **fields: said.append((event, fields)))
    return said


def _held(lines: list[tuple[str, dict[str, Any]]]) -> list[dict[str, Any]]:
    return [fields for event, fields in lines if event == "db.writer_held"]


async def test_a_block_holding_the_writer_is_said_while_held_and_when_it_lets_go(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lines: list[tuple[str, dict[str, Any]]]
) -> None:
    monkeypatch.setattr(db_module, "WRITER_HELD_SECONDS", 0.05)
    monkeypatch.setattr(db_module, "WRITE_HELD_BUDGET_MS", 100)
    database = Database(tmp_path / "held.sqlite3")
    await database.connect()
    try:
        async with database.write() as connection:
            await connection.execute("CREATE TABLE held (n INTEGER)")
            await connection.execute("INSERT INTO held VALUES (1)")
            await until(
                lambda: [one for one in _held(lines) if one["statements"] >= 2][1:],
                "two lines said while the block is held",
            )
            await asyncio.sleep(0.2)
    finally:
        await database.close()

    held = _held(lines)
    # The block's own two statements, then whatever the before-commit hooks ran.
    assert all(f["statement"] is not None for f in held)
    assert held[-1]["statements"] >= 2
    ended = [fields for event, fields in lines if event == "db.write_held"]
    assert len(ended) == 1 and ended[0]["statements"] >= 2 and ended[0]["blocks"] == 1
    assert ended[0]["held_ms"] >= 150


#: About a second of SQLite's own work on any machine, one statement.
_SLOW = (
    "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n WHERE x < 3000000)"
    " SELECT COUNT(*) FROM n"
)


async def test_a_held_block_names_its_longest_statement_not_its_last(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lines: list[tuple[str, dict[str, Any]]]
) -> None:
    """A block's last statement is often a quick one after the slow one; the line names the slow
    one, with its own time and the block's count."""
    monkeypatch.setattr(db_module, "WRITER_HELD_SECONDS", 0.05)
    monkeypatch.setattr(db_module, "WRITE_HELD_BUDGET_MS", 0)
    database = Database(tmp_path / "longest.sqlite3")
    await database.connect()
    try:
        # The table is made in a block of its own: on a slow machine making it can outlast the
        # slow statement's first moments, and a line said then rightly names it. Every block is
        # said, so the one below is not held back for having followed this one.
        monkeypatch.setattr(db_module, "WRITE_HELD_SAY_SECONDS", 0.0)
        async with database.write() as connection:
            await connection.execute("CREATE TABLE quick (n INTEGER)")
        lines.clear()
        async with database.write() as connection:
            await connection.execute_fetchall(_SLOW)
            for n in range(3):
                await connection.execute("INSERT INTO quick VALUES (?)", (n,))
            assert cast(Any, connection).last_statement.startswith("insert:quick")
    finally:
        await database.close()

    ended = [fields for event, fields in lines if event == "db.write_held"]
    assert len(ended) == 1
    assert ended[0]["statement"].startswith("with:")
    assert ended[0]["statements"] >= 4
    assert 0 < ended[0]["statement_ms"] <= ended[0]["held_ms"]
    # While the slow statement ran, the line named it at its time so far.
    held = [fields for event, fields in lines if event == "db.writer_held"]
    assert held and all(one["statement"].startswith("with:") for one in held)


def _ended(lines: list[tuple[str, dict[str, Any]]]) -> list[dict[str, Any]]:
    return [fields for event, fields in lines if event == "db.write_held"]


def _adds_up(one: dict[str, Any]) -> bool:
    """The parts make the hold, to the rounding of each."""
    parts = one["statements_ms"] + one["commit_ms"] + one["rollback_ms"] + one["other_ms"]
    return bool(abs(parts - one["held_ms"]) <= 3)


def _slowed(real: Any) -> Any:
    """The driver's own commit or rollback, a third of a second later."""

    async def slow(connection: Any) -> None:
        await asyncio.sleep(0.3)
        await real(connection)

    return slow


async def test_a_hold_that_is_all_commit_is_told_as_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lines: list[tuple[str, dict[str, Any]]]
) -> None:
    """Fast statements and a block held for seconds read the same as a slow statement did, until
    the line said which part held it."""
    monkeypatch.setattr(db_module, "WRITE_HELD_BUDGET_MS", 0)
    monkeypatch.setattr(db_module, "WRITE_HELD_SAY_SECONDS", 0.0)
    monkeypatch.setattr(db_module, "WRITER_HELD_SECONDS", 0.05)
    database = Database(tmp_path / "commit.sqlite3")
    await database.connect()
    try:
        async with database.write() as connection:
            await connection.execute("CREATE TABLE slow (n INTEGER)")
        lines.clear()
        monkeypatch.setattr(Connection, "commit", _slowed(Connection.commit))
        async with database.write() as connection:
            await connection.execute("INSERT INTO slow VALUES (1)")
    finally:
        await database.close()

    (one,) = _ended(lines)
    assert one["commit_ms"] >= 280 and one["rollback_ms"] == 0
    assert one["statements_ms"] + 280 <= one["held_ms"], "the commit's time is no statement's"
    assert _adds_up(one)
    # While the commit ran, the line said so.
    assert [held for held in _held(lines) if held["commit_ms"] > 0]


async def test_a_hold_that_is_all_rollback_is_told_as_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lines: list[tuple[str, dict[str, Any]]]
) -> None:
    monkeypatch.setattr(db_module, "WRITE_HELD_BUDGET_MS", 0)
    monkeypatch.setattr(db_module, "WRITE_HELD_SAY_SECONDS", 0.0)
    database = Database(tmp_path / "rollback.sqlite3")
    await database.connect()
    try:
        async with database.write() as connection:
            await connection.execute("CREATE TABLE undone (n INTEGER)")
        lines.clear()
        monkeypatch.setattr(Connection, "rollback", _slowed(Connection.rollback))
        with pytest.raises(ZeroDivisionError):
            async with database.write() as connection:
                await connection.execute("INSERT INTO undone VALUES (1)")
                raise ZeroDivisionError
    finally:
        await database.close()

    (one,) = _ended(lines)
    assert one["rollback_ms"] >= 280 and one["commit_ms"] == 0
    assert _adds_up(one)


async def test_a_block_s_own_work_between_statements_is_told_apart_from_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lines: list[tuple[str, dict[str, Any]]]
) -> None:
    monkeypatch.setattr(db_module, "WRITE_HELD_BUDGET_MS", 0)
    monkeypatch.setattr(db_module, "WRITE_HELD_SAY_SECONDS", 0.0)
    database = Database(tmp_path / "between.sqlite3")
    await database.connect()
    try:
        async with database.write() as connection:
            await connection.execute("CREATE TABLE apart (n INTEGER)")
        lines.clear()
        async with database.write() as connection:
            await connection.execute("INSERT INTO apart VALUES (1)")
            await asyncio.sleep(0.3)
            await connection.execute("INSERT INTO apart VALUES (2)")
    finally:
        await database.close()

    (one,) = _ended(lines)
    assert one["other_ms"] >= 280
    assert _adds_up(one)


async def test_the_statements_of_a_held_block_are_summed_one_trip_or_many(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lines: list[tuple[str, dict[str, Any]]]
) -> None:
    monkeypatch.setattr(db_module, "WRITE_HELD_BUDGET_MS", 0)
    monkeypatch.setattr(db_module, "WRITE_HELD_SAY_SECONDS", 0.0)
    database = Database(tmp_path / "summed.sqlite3")
    await database.connect()

    def trip(run: Run) -> None:
        run(_SLOW, ())
        run("SELECT 1", ())

    try:
        async with database.write() as connection:
            await connection.execute_fetchall(_SLOW)
            await connection.execute_fetchall("SELECT 1")
        async with database.write() as connection:
            await in_one_trip(connection, trip)
    finally:
        await database.close()

    for one in _ended(lines):
        # The block's own two, then whatever the before-commit hooks ran.
        assert one["statements"] >= 2 and one["statement"].startswith("with:")
        assert one["statements_ms"] >= one["statement_ms"] > 0
        assert _adds_up(one)


async def test_the_wait_for_the_writer_is_on_the_held_line_and_not_in_the_hold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lines: list[tuple[str, dict[str, Any]]]
) -> None:
    monkeypatch.setattr(db_module, "WRITE_HELD_BUDGET_MS", 0)
    monkeypatch.setattr(db_module, "WRITE_HELD_SAY_SECONDS", 0.0)
    database = Database(tmp_path / "behind.sqlite3")
    await database.connect()
    holding = asyncio.Event()

    async def hold() -> None:
        async with database.write() as connection:
            await connection.execute("CREATE TABLE behind (n INTEGER)")
            holding.set()
            await asyncio.sleep(0.3)

    try:
        holder = asyncio.create_task(hold())
        await holding.wait()
        async with database.write() as connection:
            await connection.execute("INSERT INTO behind VALUES (1)")
        await holder
    finally:
        await database.close()

    first, behind = _ended(lines)
    assert first["waited_ms"] < 200, "the first block waited for nobody"
    assert behind["waited_ms"] >= 250
    assert _adds_up(behind), "the wait is before the hold, never one of its parts"


async def test_the_next_block_forgets_the_last_one_s_longest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lines: list[tuple[str, dict[str, Any]]]
) -> None:
    monkeypatch.setattr(db_module, "WRITE_HELD_BUDGET_MS", 0)
    monkeypatch.setattr(db_module, "WRITE_HELD_SAY_SECONDS", 0.0)
    database = Database(tmp_path / "afresh.sqlite3")
    await database.connect()
    try:
        async with database.write() as connection:
            await connection.execute_fetchall(_SLOW)
        async with database.write() as connection:
            await connection.execute("CREATE TABLE after (n INTEGER)")
    finally:
        await database.close()

    ended = [fields for event, fields in lines if event == "db.write_held"]
    assert ended[0]["statement"].startswith("with:")
    assert not ended[-1]["statement"].startswith("with:")


async def test_a_quick_statement_still_running_does_not_hide_the_longest_before_it(
    tmp_path: Path,
) -> None:
    database = Database(tmp_path / "quick.sqlite3")
    await database.connect()
    said: list[tuple[str | None, float]] = []
    try:
        async with database.write() as connection:
            judged = cast(_JudgedWriter, connection)
            # Asked from inside the second statement, so that one is certainly still running.
            await connection.create_function("ask", 0, lambda: said.append(judged.costliest()))
            await connection.execute_fetchall(_SLOW)
            await connection.execute_fetchall("SELECT ask()")
    finally:
        await database.close()

    ((statement, ms),) = said
    assert statement is not None and statement.startswith("with:")
    assert ms > 0


async def test_the_held_lines_stop_when_the_block_lets_go(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lines: list[tuple[str, dict[str, Any]]]
) -> None:
    """Every line after the first is a timer of its own: the block's end cancels the next one."""
    monkeypatch.setattr(db_module, "WRITER_HELD_SECONDS", 0.02)
    database = Database(tmp_path / "held.sqlite3")
    await database.connect()
    try:
        async with database.write() as connection:
            await connection.execute("CREATE TABLE held (n INTEGER)")
            await until(lambda: _held(lines)[1:], "a second line, so a timer after the first")
        said = len(_held(lines))
        await asyncio.sleep(0.2)
    finally:
        await database.close()
    assert len(_held(lines)) == said


async def test_a_short_write_is_not_said_and_the_next_block_counts_afresh(
    tmp_path: Path, lines: list[tuple[str, dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    # A loaded runner takes seconds over a CREATE TABLE; the claim is about a short write.
    monkeypatch.setattr(db_writer, "WRITE_HELD_BUDGET_MS", 60_000)
    monkeypatch.setattr(db_module, "WRITE_HELD_BUDGET_MS", 60_000, raising=False)
    database = Database(tmp_path / "quick.sqlite3")
    await database.connect()
    try:
        async with database.write() as connection:
            await connection.execute("CREATE TABLE quick (n INTEGER)")
            await connection.execute("INSERT INTO quick VALUES (1)")
        async with database.write() as connection:
            await connection.execute("INSERT INTO quick VALUES (2)")
            assert cast(Any, connection).statements == 1
    finally:
        await database.close()

    assert not [event for event, _ in lines if event.startswith("db.write")]


async def test_the_writer_keeps_its_temporary_tables_in_memory_and_a_reader_on_disk(
    tmp_path: Path,
) -> None:
    database = Database(tmp_path / "temp.sqlite3")
    await database.connect()
    try:
        async with database.write() as writer:
            (on_writer,) = await writer.execute_fetchall("PRAGMA temp_store")
        async with database.read() as reader:
            (on_reader,) = await reader.execute_fetchall("PRAGMA temp_store")
    finally:
        await database.close()

    assert int(on_writer[0]) == 2, "memory"
    assert int(on_reader[0]) == 0, "the default, a file"


async def test_under_load_the_held_line_comes_once_a_while_and_counts_the_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lines: list[tuple[str, dict[str, Any]]]
) -> None:
    monkeypatch.setattr(db_module, "WRITE_HELD_BUDGET_MS", 0)
    monkeypatch.setattr(db_module, "WRITE_HELD_SAY_SECONDS", 60.0)
    database = Database(tmp_path / "busy.sqlite3")
    await database.connect()
    try:
        for sql in (
            "CREATE TABLE busy0 (n INTEGER)",
            "CREATE TABLE busy1 (n INTEGER)",
            "CREATE TABLE busy2 (n INTEGER)",
            "CREATE TABLE busy3 (n INTEGER)",
        ):
            async with database.write() as connection:
                await connection.execute(sql)
    finally:
        await database.close()

    said = [fields for event, fields in lines if event == "db.write_held"]
    assert [one["blocks"] for one in said] == [1], "the first is said; the next three are counted"


async def test_every_block_held_over_the_budget_is_counted_with_the_longest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lines: list[tuple[str, dict[str, Any]]]
) -> None:
    monkeypatch.setattr(db_module, "WRITE_HELD_BUDGET_MS", 0)
    database = Database(tmp_path / "counted.sqlite3")
    monkeypatch.setattr(database, "_holds_minute", db_writer._HoldsMinute(every=0.05))

    def said() -> list[dict[str, Any]]:
        return [fields for event, fields in lines if event == "db.write_holds"]

    await database.connect()
    try:
        async with database.write() as connection:
            await connection.execute("CREATE TABLE counted (n INTEGER)")
        await until(said, "the line, with no further write to bring it")
        first = len(said())
        await asyncio.sleep(0.15)
        assert len(said()) == first, "no hold, no line"
        monkeypatch.setattr(database, "_holds_minute", db_writer._HoldsMinute())
        async with database.write() as connection:
            await connection.execute_fetchall(_SLOW)
        async with database.write() as connection:
            await connection.execute("INSERT INTO counted VALUES (1)")
        monkeypatch.setattr(db_module, "WRITE_HELD_BUDGET_MS", 60_000)
        assert len(said()) == first
    finally:
        await database.close()

    # Counted and not yet said: the close says it.
    (one,) = said()[first:]
    assert one["blocks"] == 2
    assert one["statement"].startswith("with:")
    assert one["total_ms"] >= one["longest_ms"] > 0


async def test_a_write_block_files_its_wait_for_the_writer_to_the_job_it_ran_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No statement's record can see the wait for the lock, which is most of a job's time when
    another block holds the writer; the block itself files it, and says it when it runs long."""
    from sift.kernel import db_writer
    from sift.kernel.log import JobCost, costing

    said: list[dict[str, Any]] = []
    monkeypatch.setattr(db_writer.log, "info", lambda event, **fields: said.append(fields))
    monkeypatch.setattr(db_writer, "WRITE_HELD_BUDGET_MS", 100)
    database = Database(tmp_path / "waited.sqlite3")
    await database.connect()
    holding, asking = asyncio.Event(), asyncio.Event()

    async def hold() -> None:
        async with database.write() as connection:
            await connection.execute("CREATE TABLE waited (n INTEGER)")
            holding.set()
            await asking.wait()
            await asyncio.sleep(0.3)

    cost = JobCost()
    try:
        holder = asyncio.create_task(hold())
        await holding.wait()
        with costing(cost):
            asking.set()
            async with database.write() as connection:
                await connection.execute("INSERT INTO waited VALUES (1)")
            # Behind nobody: under the budget, so not said again.
            async with database.write() as connection:
                await connection.execute("INSERT INTO waited VALUES (2)")
        await holder
    finally:
        await database.close()

    filed = cost.summary()
    assert filed["writes"] == 2
    assert filed["writer_wait_ms"] >= 200
    assert len(said) == 1 and said[0]["waited_ms"] >= 200 and said[0]["blocks"] == 1


def test_a_page_over_its_hold_is_cut_in_proportion_and_one_under_grows_at_most_twofold() -> None:
    pacer = db_writer.PagePacer(100, most=1_000, target_ms=25.0)
    pacer.held(100.0)
    assert (pacer.size, pacer.pause) == (25, 0.025)
    pacer.held(1.0)
    assert pacer.size == 50, "twofold, not the 625 the hold alone would allow"
    pacer.held(0.0)
    assert pacer.size == 100, "a page too quick to time is grown, never divided by nothing"


def test_a_paced_page_stays_between_its_least_and_its_most() -> None:
    pacer = db_writer.PagePacer(800, most=1_000)
    pacer.held(1.0)
    assert pacer.size == 1_000
    pacer = db_writer.PagePacer(5_000, most=1_000)
    assert pacer.size == 1_000
    pacer = db_writer.PagePacer(2, most=10, least=1)
    pacer.held(10_000.0)
    assert pacer.size == 1
    assert pacer.pause == 10_000.0 * db_writer.PAGE_PAUSE_SHARE / 1000


def test_a_page_that_found_less_than_it_asked_for_is_measured_by_what_it_carried() -> None:
    pacer = db_writer.PagePacer(50, most=1_000, target_ms=100.0)
    pacer.held(200.0, carried=20)
    assert pacer.size == 10, "20 cost 200 ms, so 10 fit; by the 50 asked for it would be 25"
    pacer.held(1.0, carried=1)
    assert pacer.size == 10, "one light item says nothing of a larger page"
    pacer.held(0.0, carried=0)
    assert (pacer.size, pacer.pause) == (10, 0.0)
    pacer.held(1.0, carried=10)
    assert pacer.size == 20, "a full page grows as ever"


def test_waits_over_budget_are_said_once_a_window_with_the_count_and_the_worst(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sift.kernel import db_writer

    said: list[dict[str, Any]] = []
    monkeypatch.setattr(db_writer.log, "info", lambda event, **fields: said.append(fields))
    clock = [1000.0]
    waits = db_writer._WaitsSaid(lambda: clock[0])
    waits.waited(900)
    waits.waited(50)  # under the budget: not a wait worth a word
    waits.waited(400)
    waits.waited(1200)
    clock[0] += db_writer.WRITE_HELD_SAY_SECONDS
    waits.waited(300)

    assert [(s["waited_ms"], s["worst_ms"], s["blocks"]) for s in said] == [
        (900, 900, 1),
        (300, 1200, 3),
    ]


def _steady(pacer: db_writer.PagePacer, apart_ms: float, each_ms: float, pages: int) -> list[int]:
    sizes = []
    for _page in range(pages):
        sizes.append(pacer.size)
        pacer.held(apart_ms + each_ms * pacer.size)
    return sizes


def test_a_page_whose_cost_does_not_fall_with_it_grows_to_its_most() -> None:
    """34 ms a page whatever it holds: the fewest pages are the least held."""
    plain = _steady(db_writer.PagePacer(100, most=1_000), 34.0, 0.0, 40)
    assert plain[-1] == 1, "without `apart`, down to one item a page"
    for first in (1, 100):
        told = _steady(db_writer.PagePacer(first, most=1_000, apart=True), 34.0, 0.0, 40)
        assert told[-1] == 1_000


def test_a_page_with_a_cost_apart_is_sized_by_what_its_items_add() -> None:
    for first in (1, 100):
        sizes = _steady(db_writer.PagePacer(first, most=1_000, apart=True), 30.0, 0.5, 40)
        assert sizes[-1] == 50, "50 items add the 25 ms aimed at"


def test_a_page_at_its_least_is_tried_larger_again_after_a_try_that_stalled() -> None:
    pacer = db_writer.PagePacer(1, most=1_000, apart=True)
    pacer.held(34.0)
    assert pacer.size == 2
    pacer.held(5_000.0)
    assert pacer.size == 1, "by that try its items are what it costs"
    sizes = _steady(pacer, 34.0, 0.0, 2 * db_writer.TRY_LARGER_EVERY)
    assert sizes[: db_writer.TRY_LARGER_EVERY - 1] == [1] * (db_writer.TRY_LARGER_EVERY - 1)
    assert sizes[-1] == 1_000


def test_a_page_whose_every_item_is_over_the_target_is_seldom_tried_larger() -> None:
    pages = 10 * db_writer.TRY_LARGER_EVERY
    sizes = _steady(db_writer.PagePacer(1, most=1_000, apart=True), 0.0, 40.0, pages)
    assert max(sizes) == 2 and sizes.count(2) <= 10


def test_a_page_whose_cost_falls_with_it_is_sized_the_same_either_way() -> None:
    for apart_ms, each_ms in ((0.0, 1.0), (5.0, 0.1), (20.0, 0.7)):
        plain = _steady(db_writer.PagePacer(50, most=1_000), apart_ms, each_ms, 30)
        told = _steady(db_writer.PagePacer(50, most=1_000, apart=True), apart_ms, each_ms, 30)
        assert told == plain


async def test_a_page_that_waited_for_the_writer_is_sized_by_its_hold_alone(
    tmp_path: Path,
) -> None:
    """Behind another write, a paced move's page is timed from winning the writer."""
    database = Database(tmp_path / "paced.sqlite3")
    await database.connect()
    sizes: list[int] = []
    holding, waited = asyncio.Event(), asyncio.Event()

    async def another() -> None:
        async with database.write():
            holding.set()
            await waited.wait()

    async def page(size: int) -> int:
        sizes.append(size)
        if len(sizes) == 2:
            return 0
        other = asyncio.create_task(another())
        await holding.wait()
        asyncio.get_running_loop().call_later(1.0, waited.set)
        async with database.write() as connection:
            await connection.execute("SELECT 1")
        await other
        return size

    async def nothing(_took: int) -> None:
        return None

    try:
        await paced(PagePacer(100, most=1000, target_ms=200), page, nothing)
    finally:
        await database.close()

    assert sizes[1] >= 100, "the wait behind the other write shrank the next page"


#: Where a page's clock starts before its write is asked for: every `began` a pacer is told of is
#: read inside the write it times, or the writes time themselves (`timed_writes`).
_SOURCES = Path(sift.__file__).parent


def _clocks_outside_a_write(tree: ast.AST) -> list[int]:
    """The lines telling a pacer of a `began` that no write block opens before."""
    wrong: list[int] = []
    for function in ast.walk(tree):
        if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        told = [
            node
            for node in ast.walk(function)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "held"
            and any(isinstance(one, ast.Name) and one.id == "began" for one in ast.walk(node))
        ]
        inside = {
            id(one)
            for block in ast.walk(function)
            if isinstance(block, ast.AsyncWith)
            for one in ast.walk(block)
        }
        begun = [
            node
            for node in ast.walk(function)
            if isinstance(node, ast.Assign)
            and any(isinstance(one, ast.Name) and one.id == "began" for one in ast.walk(node))
            and "monotonic" in ast.dump(node.value)
        ]
        if told and begun and any(id(node) not in inside for node in begun):
            wrong.extend(node.lineno for node in told)
    return wrong


def test_every_pacer_is_told_of_a_hold_and_never_of_a_wait() -> None:
    wrong = [
        f"{path.relative_to(_SOURCES).as_posix()}:{line}"
        for path in sorted(_SOURCES.rglob("*.py"))
        if "tests" not in path.parts and "PagePacer" in (text := path.read_text(encoding="utf-8"))
        for line in _clocks_outside_a_write(ast.parse(text))
    ]
    assert wrong == []
