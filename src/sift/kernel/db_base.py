# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import sqlite3
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any

import aiosqlite

Params = Sequence[Any] | Mapping[str, Any]

# quirk: SQLite keeps foreign_keys per connection, and one without it ignores every ON DELETE CASCADE
PRAGMAS = (
    "PRAGMA journal_mode=WAL",
    "PRAGMA foreign_keys=ON",
    "PRAGMA synchronous=NORMAL",
    "PRAGMA busy_timeout=5000",
    "PRAGMA trusted_schema=OFF",
    "PRAGMA cache_size=-8192",
)

DATABASE_FILENAME = "sift.sqlite3"

IN_MARKER = "(?*)"

Connection = aiosqlite.Connection
Row = aiosqlite.Row

IntegrityError = sqlite3.IntegrityError
OperationalError = sqlite3.OperationalError

Initializer = Callable[[Connection, int], Awaitable[None]]


def sole_row(row: Row | None) -> Row:
    if row is None:
        raise LookupError("a statement that always answers one row answered none")
    return row


class DatabaseError(RuntimeError):
    pass
