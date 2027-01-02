# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from pathlib import Path

from sift.kernel.db import Database
from sift.kernel.jobs import registry
from sift.kernel.jobs.worker_pool import Handler

_INSERT_JOB = """
INSERT INTO jobs (id, parent_id, type, state, payload, error, waits_for, created_at, updated_at, root_id)
VALUES (?, ?, ?, ?, ?, ?, ?, unixepoch(), unixepoch(),
        COALESCE((SELECT COALESCE(parent.root_id, parent.id) FROM jobs parent WHERE parent.id = ?), ?))
"""

_SET_ROLE = "UPDATE users SET role = ? WHERE id = ?"
_SET_DISABLED = "UPDATE users SET disabled = ? WHERE id = ?"


def handled_by(job_type: str, handler: Handler) -> None:
    known = registry._TYPES.get(job_type) or registry.JobType(handler, name=job_type)
    registry._TYPES[job_type] = replace(known, handler=handler)


def _write(db_path: Path, sql: str, params: tuple[object, ...]) -> None:
    async def run() -> None:
        database = Database(db_path, readers=1)
        await database.connect()
        try:
            async with database.write() as connection:
                await connection.execute(sql, params)
        finally:
            await database.close()

    asyncio.run(run())


def seed_job(
    db_path: Path,
    job_id: str,
    *,
    state: str = "failed",
    job_type: str = "probe",
    error: str | None = None,
    payload: dict[str, object] | None = None,
    parent_id: str | None = None,
    waits_for: str | None = None,
) -> None:
    body = json.dumps(payload if payload is not None else {})
    _write(
        db_path,
        _INSERT_JOB,
        (job_id, parent_id, job_type, state, body, error, waits_for, parent_id, job_id),
    )


_INSERT_RUN = """
INSERT INTO work_runs (id, family, started_at, updated_at, finished_at, jobs_done)
VALUES (?, 'scan', 1, 2, 2, 1)
"""


def seed_run(db_path: Path, run_id: str) -> None:
    _write(db_path, _INSERT_RUN, (run_id,))


def set_role(db_path: Path, user_id: str, role: str) -> None:
    _write(db_path, _SET_ROLE, (role, user_id))


def set_disabled(db_path: Path, user_id: str, *, disabled: bool = True) -> None:
    _write(db_path, _SET_DISABLED, (int(disabled), user_id))


def pressed_by(db_path: Path, job_type: str) -> list[str | None]:

    async def run() -> list[str | None]:
        database = Database(db_path, readers=1)
        await database.connect()
        try:
            rows = await database.fetch_all(
                "SELECT requested_by FROM jobs WHERE type = ? ORDER BY id", (job_type,)
            )
        finally:
            await database.close()
        return [None if row[0] is None else str(row[0]) for row in rows]

    return asyncio.run(run())
