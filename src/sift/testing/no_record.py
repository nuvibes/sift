# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.db import Database

_NAMING_IT = (
    "SELECT name FROM sqlite_master WHERE type = 'trigger' AND instr(sql, 'workbench_') > 0"
)


async def without_the_record(database: Database) -> None:
    # quirk: SQLite checks every trigger that names a table as that table is dropped
    async with database.write() as connection:
        for row in await connection.execute_fetchall(_NAMING_IT):
            # nosemgrep: sift-no-string-built-sql
            await connection.execute(f'DROP TRIGGER "{row["name"]}"')
        await connection.execute("DROP TABLE IF EXISTS workbench_decision_subjects")
        await connection.execute("DROP TABLE IF EXISTS workbench_decisions")
