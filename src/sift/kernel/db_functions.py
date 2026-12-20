# SPDX-License-Identifier: AGPL-3.0-or-later
"""The SQL functions every connection is opened with.

SQLite's own `lower()` folds A to Z only. A search that folds typed words in Python must fold the
stored words the same way, so both sides call `fold_case`.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from typing import Any

import aiosqlite


def fold_case(text: str) -> str:
    """Text with case removed in every alphabet, as a search compares it."""
    return text.casefold()


def _fold_case_sql(value: Any) -> str | None:
    return None if value is None else fold_case(str(value))


#: (name, arguments, function): each registered deterministic, so the planner may reuse a result.
FUNCTIONS: tuple[tuple[str, int, Callable[..., Any]], ...] = (("casefold", 1, _fold_case_sql),)


def register(connection: sqlite3.Connection) -> None:
    """Every function on one connection, on the thread that owns it."""
    for name, arguments, function in FUNCTIONS:
        connection.create_function(name, arguments, function, deterministic=True)


async def register_on(connection: aiosqlite.Connection) -> None:
    """`register`, through a connection that runs its statements on a thread of its own."""
    for name, arguments, function in FUNCTIONS:
        await connection.create_function(name, arguments, function, deterministic=True)
