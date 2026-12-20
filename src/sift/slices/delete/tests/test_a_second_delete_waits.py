# SPDX-License-Identifier: AGPL-3.0-or-later
"""A second large delete pressed while one runs waits its turn behind it, then runs."""

from __future__ import annotations

import pytest

from sift.kernel.access import Repository, Role, Viewer
from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue
from sift.slices.delete import task
from sift.slices.delete.service import Deleter
from sift.testing.fixtures import create_user


@pytest.fixture
async def admin(temp_db: Database) -> Viewer:
    return await create_user(temp_db, role=Role.ADMIN)


async def test_a_second_delete_joins_the_line_behind_the_first(
    deleter: Deleter, access: Repository, job_queue: JobQueue, admin: Viewer, clean_handlers: None
) -> None:
    task.register(deleter=deleter, access=access)
    first = await task.start(job_queue, ["a"], mode="disk", actor=admin)
    second = await task.start(job_queue, ["b"], mode="disk", actor=admin)

    claimed = await job_queue.claim("worker")
    assert claimed is not None and claimed.id == first
    assert await job_queue.claim("other") is None, "two deletes ran side by side"

    assert await job_queue.complete(first, "worker")
    after = await job_queue.claim("other")
    assert after is not None and after.id == second
