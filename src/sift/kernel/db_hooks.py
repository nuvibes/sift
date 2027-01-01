# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Sequence
from contextvars import ContextVar
from typing import Any

import aiosqlite

from sift.kernel.db_base import IN_MARKER, DatabaseError
from sift.kernel.log import get_logger

log = get_logger(__name__)


IN_MARKS_MOST = 500

_AS_ONE_VALUE = "(SELECT value FROM json_each(?))"


def in_clause(sql: str, values: Sequence[Any]) -> tuple[str, list[Any]]:
    if sql.count(IN_MARKER) != 1:
        raise ValueError(f"the query needs exactly one {IN_MARKER} marker: {sql!r}")
    if not values:
        raise ValueError("in_clause needs at least one value")
    if len(values) > IN_MARKS_MOST and all(isinstance(one, str) for one in values):
        return sql.replace(IN_MARKER, _AS_ONE_VALUE), [json.dumps(list(values))]

    placeholders = "(" + ",".join("?" * len(values)) + ")"
    return sql.replace(IN_MARKER, placeholders), list(values)


_IN_WRITE: ContextVar[bool] = ContextVar("sift_db_in_write", default=False)
_IN_SWEEP: ContextVar[bool] = ContextVar("sift_db_in_sweep", default=False)

_AFTER_COMMIT: ContextVar[list[Callable[[], None]] | None] = ContextVar(
    "sift_db_after_commit", default=None
)


_BEFORE_COMMIT: list[Callable[[aiosqlite.Connection], Awaitable[None]]] = []


def before_commit(work: Callable[[aiosqlite.Connection], Awaitable[None]]) -> None:
    _BEFORE_COMMIT.append(work)


def after_commit(work: Callable[[], None]) -> None:
    pending = _AFTER_COMMIT.get()
    if pending is None:
        raise DatabaseError(
            "after_commit() was called outside a write(). Nothing is committing, so the work "
            "would run at a moment nobody chose. Open the write first, or do the work directly."
        )
    pending.append(work)
