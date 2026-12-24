# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rows held once for a read of many parts, in a temporary table of its own read connection.

SQLite writes a WITH table in again at each use, up to a fixed size: a read that names one
filter's rows twice or more holds them, and a gate refuses any other.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sift.kernel.db_base import Params
from sift.kernel.sql_splice import splice


@dataclass(frozen=True, slots=True)
class HeldRead:
    #: Every column any read of that name holds.
    name: str
    table: tuple[str, ...]
    columns: tuple[str, ...]
    given: str
    select: str
    #: Opens with `given` where it names more tables beside.
    read: str

    @property
    def made(self) -> str:
        columns = ", ".join(self.table)
        return splice("CREATE TEMP TABLE {{NAME}} ({{COLUMNS}})", NAME=self.name, COLUMNS=columns)

    @property
    def emptied(self) -> str:
        return splice("DELETE FROM temp.{{NAME}}", NAME=self.name)

    @property
    def fill(self) -> str:
        return f"INSERT INTO temp.{self.name} ({', '.join(self.columns)}) {self.given}{self.select}"

    @property
    def sql(self) -> str:
        """As one statement, its name in the log."""
        return (
            f"{self.given},\n{self.name}({', '.join(self.columns)}) AS MATERIALIZED ("
            f"{self.select}\n){self.read.removeprefix(self.given)}"
        )


def table_for(connection: sqlite3.Connection, held: HeldRead) -> None:
    """The table of these rows, made once per connection; its file shrinks as they go."""
    known = "SELECT 1 FROM temp.sqlite_schema WHERE type = 'table' AND name = ?"
    if connection.execute(known, (held.name,)).fetchone():
        return
    connection.execute("PRAGMA temp.auto_vacuum=FULL")
    connection.execute(held.made)


def read_held(connection: sqlite3.Connection, held: HeldRead, params: Params) -> Sequence[Any]:
    """One transaction, so no row is left for the next borrower."""
    table_for(connection, held)
    connection.execute("BEGIN")
    try:
        # nosemgrep: sift-no-string-built-sql (a table's own names and the caller's statement)
        connection.execute(held.fill, params)
        rows = connection.execute(held.read, params).fetchall()
        connection.execute(held.emptied)
        connection.execute("COMMIT")
    except BaseException:
        # A full disk ends the transaction itself.
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        raise
    return rows
