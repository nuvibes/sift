# SPDX-License-Identifier: AGPL-3.0-or-later
# quirk: SQLite's own lower() folds A to Z only

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from typing import Any

import aiosqlite

from sift.kernel.media_shape import shown_apart


def fold_case(text: str) -> str:
    return text.casefold()


def _fold_case_sql(value: Any) -> str | None:
    return None if value is None else fold_case(str(value))


FUNCTIONS: tuple[tuple[str, int, Callable[..., Any]], ...] = (
    ("casefold", 1, _fold_case_sql),
    ("shown_apart", 3, shown_apart),
)


def register(connection: sqlite3.Connection) -> None:
    for name, arguments, function in FUNCTIONS:
        connection.create_function(name, arguments, function, deterministic=True)


async def register_on(connection: aiosqlite.Connection) -> None:
    for name, arguments, function in FUNCTIONS:
        await connection.create_function(name, arguments, function, deterministic=True)
