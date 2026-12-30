# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every statement named, timed and judged against its own usual cost, writes included."""

from __future__ import annotations

import hashlib
import re
import sqlite3
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from typing import Any, cast

import aiosqlite
from aiosqlite.context import contextmanager as _a_result

from sift.kernel import foreground
from sift.kernel.db_base import Params
from sift.kernel.db_readers import (
    _SQL_COMMENT,
    _TABLE_AFTER,
    NAMES_KEPT,
    PointRead,
    StatementBudget,
    StatementRun,
)
from sift.kernel.db_two_texts import what_ran, with_it_empty
from sift.kernel.log import Timing, timing_hook

#: A run of bound values: `IN (?,?,?)` and `IN (?,?)` are one statement.
_PLACEHOLDER_RUN = re.compile(r"\?(?:\s*,\s*\?)+")

#: The table a write writes, so `insert:assets` names the write and not the table it selects from.
_WRITTEN_TABLE = re.compile(
    r"\b(?:INTO|UPDATE)\s+(?:OR\s+\w+\s+)?(?:[A-Za-z_][A-Za-z0-9_]*\.)?([A-Za-z_][A-Za-z0-9_]*)",
    re.IGNORECASE,
)

#: What may appear in the readable half of a name; the rest is dropped, since logs stay ASCII.
_NAME_SAFE = re.compile(r"[^a-z0-9_]")

#: Every name already worked out, by statement: naming costs about a point read. Cleared when full.
_NAMES: dict[str, str] = {}


def _readable(word: str) -> str:
    """One identifier, lowercased and cut to a length a log line can carry."""
    return _NAME_SAFE.sub("", word.lower())[:32] or "-"


def statement_name(statement: str | PointRead) -> str:
    """A short, stable name for a statement, carrying none of its text: a declared statement's own
    name, or the verb, the first table and four bytes of digest (`select:asset_people#1f3c9a2b`),
    over the text with comments, whitespace and placeholder runs folded so a reformat keeps it."""
    if isinstance(statement, PointRead):
        return statement.name
    known = _NAMES.get(statement)
    if known is not None:
        return known
    flat = " ".join(_SQL_COMMENT.sub(" ", with_it_empty(statement)).split())
    shape = _PLACEHOLDER_RUN.sub("?", flat)
    digest = hashlib.blake2s(shape.encode("utf-8", "replace"), digest_size=4).hexdigest()
    head = shape.lstrip("(").split(None, 1)
    verb = _readable(head[0]) if head else "sql"
    tables = _WRITTEN_TABLE.findall(shape) or _TABLE_AFTER.findall(shape)
    name = f"{verb}:{_readable(tables[0]) if tables else '-'}#{digest}"
    if len(_NAMES) >= NAMES_KEPT:
        _NAMES.clear()
    _NAMES[statement] = name
    return name


#: The running cost of every statement this process has run. One per process, like the log itself.
_BUDGET = StatementBudget()


def statement_budget() -> StatementBudget:
    """The process's statement budget. Tests reach for it; nothing else should have to."""
    return _BUDGET


# SQLite's own work count (one per virtual machine instruction, triggers included), the same on
# any machine and under any load. Test-only: a connection counts only when it was opened while the
# budget hears (`StatementBudget.heard`), and production never sets that.

#: How many instructions each call of the counter stands for: a call per instruction costs a
#: statement several times over, and a count within sixteen is all the ledger needs.
STEP_EVERY = 16

#: Each counting connection's steps so far, by the connection's id.
_STEP_CELLS: dict[int, list[int]] = {}

#: Where a judged statement's count started, by its timing's id: the connection's id and the count.
_STEPS_FROM: dict[int, tuple[int, int]] = {}

#: The steps of a statement that ended while its timing runs on (`_ran_out`), by its timing's id.
_STEPS_ENDED: dict[int, int] = {}


#: The connection each judged statement runs on, by its timing's id.
_RAN_ON: dict[int, object] = {}


def _step_counter(cell: list[int]) -> Callable[[], int]:
    def count() -> int:
        cell[0] += STEP_EVERY
        return 0

    return count


def _counting_cell(connection: object) -> list[int] | None:
    """A new count for this connection, or None when nothing hears it (production)."""
    if _BUDGET.heard is None:
        return None
    cell = _STEP_CELLS[id(connection)] = [0]
    return cell


def _ran_on(timing: Timing, connection: object) -> None:
    """Say which connection a judged statement runs on, so its steps can be counted and which of
    two texts it ran is known."""
    _RAN_ON[id(timing)] = connection
    cell = _STEP_CELLS.get(id(connection))
    if cell is not None:
        _STEPS_FROM[id(timing)] = (id(connection), cell[0])


def _ran_out(timing: Timing) -> None:
    """The statement is over and its timing is not: the checks every write runs before its commit,
    and the commit, are none of its steps."""
    steps = _steps_taken(timing)
    if steps is not None:
        _STEPS_ENDED[id(timing)] = steps


def _steps_taken(timing: Timing) -> int | None:
    started = _STEPS_FROM.pop(id(timing), None)
    if started is None:
        return _STEPS_ENDED.pop(id(timing), None)
    connection, before = started
    cell = _STEP_CELLS.get(connection)
    if cell is None:
        return None
    steps = cell[0] - before
    timing.measured(steps=steps)
    return steps


#: Set while the database keeps its own log: those statements are nobody's press, so the ledger
#: never hears them and the log names their stage.
_MAINTENANCE: ContextVar[bool] = ContextVar("db_maintenance", default=False)


@contextmanager
def _judged(
    stage: str, statement: str | PointRead, sql: str, params: Params = ()
) -> Iterator[Timing]:
    """Time one statement, judge it against its own usual cost, and remember what it cost: the
    record is told the NAME, and a statement that FAILED is not a reading at all."""
    maintenance = _MAINTENANCE.get()
    if maintenance:
        stage = "db.maintenance"
    name = statement_name(statement)
    steps: int | None = None
    with (
        foreground.a_requests_statement(),
        timing_hook(
            stage,
            sql=with_it_empty(sql),
            statement=name,
            level="debug",
            slow_ms=_BUDGET.threshold_ms(name),
        ) as timing,
    ):
        try:
            yield timing
        finally:
            steps = _steps_taken(timing)
            ran, ending = what_ran(_RAN_ON.pop(id(timing), None), sql)
            name += ending
    _BUDGET.observed(
        name,
        timing.ran_ms,
        None if steps is None or maintenance else StatementRun(stage, name, steps, ran, params),
    )


#: aiosqlite's own default: rows handed across per hop when a cursor is iterated.
_ITER_CHUNK = 64


class _JudgedWriter(aiosqlite.Connection):
    """The write connection: every statement inside a write is named and timed like a read, so a
    press's own writes are in the log beside its reads. It counts the statements of the write
    block it is in, so a block that holds the writer too long can say what it was running, and
    which of its statements held it longest (`costliest`)."""

    statements = 0
    #: What the block's ended statements took together, each as the loop saw it.
    statements_ms = 0.0
    #: When the block's commit began, while it runs, and what its commit and rollback took.
    committing: float | None = None
    commit_ms = 0.0
    rollback_ms = 0.0
    last_statement: str | None = None
    # Not `_running`: aiosqlite's connection keeps its own flag under that name.
    _block_longest: tuple[str | None, float] = (None, 0.0)
    _block_on: tuple[str, float] | None = None

    def began_block(self) -> None:
        self.statements = 0
        self.statements_ms = self.commit_ms = self.rollback_ms = 0.0
        self.committing = None
        self.last_statement = None
        self._block_longest = (None, 0.0)
        self._block_on = None

    def _on_statement(self, sql: str) -> None:
        self.statements += 1
        self.last_statement = statement_name(sql)
        self._block_on = (self.last_statement, time.monotonic())

    def _count_running(self) -> None:
        """The statement running, added to the block's sum and held against its longest."""
        on = self._block_on
        if on is None:
            return
        ms = (time.monotonic() - on[1]) * 1000
        self.statements_ms += ms
        if ms > self._block_longest[1]:
            self._block_longest = (on[0], ms)

    def _ended(self) -> None:
        self._count_running()
        self._block_on = None

    def costliest(self) -> tuple[str | None, float]:
        """The block's longest statement so far and its milliseconds, the one still running
        counted at its time so far."""
        if self._block_on is not None:
            name, began = self._block_on
            ms = (time.monotonic() - began) * 1000
            if ms > self._block_longest[1]:
                return name, ms
        return self._block_longest

    async def commit(self) -> None:
        self.committing = began = time.monotonic()
        try:
            await super().commit()
        finally:
            self.committing = None
            self.commit_ms += (time.monotonic() - began) * 1000

    async def rollback(self) -> None:
        began = time.monotonic()
        try:
            await super().rollback()
        finally:
            self.rollback_ms += (time.monotonic() - began) * 1000

    @_a_result
    async def execute(self, sql: str, parameters: Iterable[Any] | None = None) -> aiosqlite.Cursor:
        self._on_statement(sql)
        try:
            with _judged("db.write", sql, sql, _bound(parameters)) as timing:
                _ran_on(timing, self)
                return await super().execute(sql, parameters)
        finally:
            self._ended()

    @_a_result
    async def executemany(self, sql: str, parameters: Iterable[Iterable[Any]]) -> aiosqlite.Cursor:
        self._on_statement(sql)
        try:
            with _judged("db.write", sql, sql) as timing:
                _ran_on(timing, self)
                return await super().executemany(sql, parameters)
        finally:
            self._ended()

    @_a_result
    async def execute_fetchall(
        self, sql: str, parameters: Iterable[Any] | None = None
    ) -> Iterable[sqlite3.Row]:
        self._on_statement(sql)
        try:
            with _judged("db.write", sql, sql, _bound(parameters)) as timing:
                _ran_on(timing, self)
                return await super().execute_fetchall(sql, parameters)
        finally:
            self._ended()

    def run_here(self, sql: str, parameters: Params = ()) -> list[sqlite3.Row]:
        """One statement of `in_one_trip`, on the writer's own thread, its rows read to the end."""
        # The one before ends as this begins: never None between, as the loop may be reading it.
        self._count_running()
        self._on_statement(sql)
        with _judged("db.write", sql, sql, parameters) as timing:
            _ran_on(timing, self)
            return self._conn.execute(sql, parameters).fetchall()


#: Runs one statement on the writer's own thread and answers its rows.
Run = Callable[[str, Params], list[sqlite3.Row]]


async def in_one_trip[T](connection: aiosqlite.Connection, work: Callable[[Run], T]) -> T:
    """`work` run whole on the writer's own thread, inside the caller's write: each statement it
    hands to `run` is named and timed as any other. Awaited one by one, each statement waits for a
    turn of the event loop with the writer held, and on a busy machine that is most of the hold.
    `work` touches rows and nothing else: the loop may be reading whatever it shares."""
    writer = cast(_JudgedWriter, connection)
    context = copy_context()
    # A request's statements are counted here, on the loop: the trip is one.
    context.run(foreground._SERVING.set, False)
    with foreground.a_requests_statement():
        try:
            return cast(T, await writer._execute(context.run, work, writer.run_here))  # type: ignore[no-untyped-call]
        finally:
            writer._ended()


def _bound(parameters: Iterable[Any] | None) -> Params:
    """What a statement bound, as the ledger keeps it: a mapping or a sequence, never a stream."""
    if parameters is None:
        return ()
    if isinstance(parameters, (Sequence, Mapping)):
        return parameters
    return ()
