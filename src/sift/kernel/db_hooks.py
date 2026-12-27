# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pieces around a write: the IN clause writer and the commit hooks."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Sequence
from contextvars import ContextVar
from typing import Any

import aiosqlite

from sift.kernel.db_base import IN_MARKER, DatabaseError
from sift.kernel.log import get_logger

log = get_logger(__name__)


#: The most values written out as one mark each: a statement binds only so many.
IN_MARKS_MOST = 500

_AS_ONE_VALUE = "(SELECT value FROM json_each(?))"


def _all_of(values: Sequence[Any], kind: type) -> bool:
    return all(isinstance(one, kind) and not isinstance(one, bool) for one in values)


def in_clause(sql: str, values: Sequence[Any]) -> tuple[str, list[Any]]:
    """Expand `IN (?*)` to `IN (?, ?, ?)`: only `?` and `,` are ever added, never a name.

    A long list of one kind is bound as one value: it compares by its own kind, not the column's.
    """
    if sql.count(IN_MARKER) != 1:
        raise ValueError(f"the query needs exactly one {IN_MARKER} marker: {sql!r}")
    if not values:
        # `IN ()` is a syntax error, and "match nothing" is the caller's decision to make.
        raise ValueError("in_clause needs at least one value")
    if len(values) > IN_MARKS_MOST and (_all_of(values, str) or _all_of(values, int)):
        return sql.replace(IN_MARKER, _AS_ONE_VALUE), [json.dumps(list(values))]

    placeholders = "(" + ",".join("?" * len(values)) + ")"
    return sql.replace(IN_MARKER, placeholders), list(values)


_IN_WRITE: ContextVar[bool] = ContextVar("sift_db_in_write", default=False)
_IN_SWEEP: ContextVar[bool] = ContextVar("sift_db_in_sweep", default=False)

# What runs once this task's write has landed; dropped unrun when the write fails.
_AFTER_COMMIT: ContextVar[list[Callable[[], None]] | None] = ContextVar(
    "sift_db_after_commit", default=None
)


#: What every write does last, inside its transaction (`visibility` registers its fold here).
_BEFORE_COMMIT: list[Callable[[aiosqlite.Connection], Awaitable[None]]] = []


def before_commit(work: Callable[[aiosqlite.Connection], Awaitable[None]]) -> None:
    """Run this at the end of every write, before it commits and in the same transaction."""
    _BEFORE_COMMIT.append(work)


def after_commit(work: Callable[[], None]) -> None:
    """Run once the write in progress has committed; dropped when it rolls back."""
    pending = _AFTER_COMMIT.get()
    if pending is None:
        raise DatabaseError(
            "after_commit() was called outside a write(). Nothing is committing, so the work "
            "would run at a moment nobody chose. Open the write first, or do the work directly."
        )
    pending.append(work)
