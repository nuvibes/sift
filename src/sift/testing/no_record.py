# SPDX-License-Identifier: AGPL-3.0-or-later
"""A database with no record of decisions, as a process that never imported the workbench has it."""

from __future__ import annotations

from sift.kernel.db import Database

_NAMING_IT = (
    "SELECT name FROM sqlite_master WHERE type = 'trigger' AND instr(sql, 'workbench_') > 0"
)


async def without_the_record(database: Database) -> None:
    """The record's two tables gone, and first every trigger that names one: such a process never
    made those either, and SQLite checks them as a table goes."""
    async with database.write() as connection:
        for row in await connection.execute_fetchall(_NAMING_IT):
            # nosemgrep: sift-no-string-built-sql (a trigger's own name, off the schema)
            await connection.execute(f'DROP TRIGGER "{row["name"]}"')
        await connection.execute("DROP TABLE IF EXISTS workbench_decision_subjects")
        await connection.execute("DROP TABLE IF EXISTS workbench_decisions")
