# SPDX-License-Identifier: AGPL-3.0-or-later
# quirk: SQLite writes a WITH table in again at each use, up to a fixed size

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sift.kernel.db_base import Params
from sift.kernel.sql_splice import splice


@dataclass(frozen=True, slots=True)
class HeldRead:
    name: str
    table: tuple[str, ...]
    columns: tuple[str, ...]
    given: str
    select: str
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
        return (
            f"{self.given},\n{self.name}({', '.join(self.columns)}) AS MATERIALIZED ("
            f"{self.select}\n){self.read.removeprefix(self.given)}"
        )


def table_for(connection: sqlite3.Connection, held: HeldRead) -> None:
    known = "SELECT 1 FROM temp.sqlite_schema WHERE type = 'table' AND name = ?"
    if connection.execute(known, (held.name,)).fetchone():
        return
    connection.execute("PRAGMA temp.auto_vacuum=FULL")
    connection.execute(held.made)


def read_held(connection: sqlite3.Connection, held: HeldRead, params: Params) -> Sequence[Any]:
    table_for(connection, held)
    connection.execute("BEGIN")
    try:
        # nosemgrep: sift-no-string-built-sql
        connection.execute(held.fill, params)
        rows = connection.execute(held.read, params).fetchall()
        connection.execute(held.emptied)
        connection.execute("COMMIT")
    except BaseException:
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        raise
    return rows
