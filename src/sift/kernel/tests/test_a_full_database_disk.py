# SPDX-License-Identifier: AGPL-3.0-or-later
"""The database's disk full: the write leaves nothing half done, the task waits the longest wait
before its next try, and its row says the disk ran out of room."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel

import pytest

from sift.kernel.db import Database
from sift.kernel.jobs import retrying
from sift.kernel.jobs.failure_words import in_plain_words, kind_of

#: As the worker pool stores a failure it will try again (`worker_pool._settle_row`).
STORED = "OperationalError: database or disk is full"


def test_a_full_database_disk_is_said_as_a_full_disk() -> None:
    found = kind_of(STORED)
    assert found is not None and found.name == "disk-full"
    assert in_plain_words(STORED) == "The disk ran out of room. Free some space, then run it again."


def test_a_full_database_disk_waits_the_longest_wait() -> None:
    full = sqlite3.OperationalError("database or disk is full")
    assert retrying.backoff("any", 1, full) == retrying.LONGEST_WAIT


async def test_a_write_the_full_disk_refuses_leaves_nothing_half_written(
    temp_db: Database,
) -> None:
    async with temp_db.write() as connection:
        await connection.execute("CREATE TABLE IF NOT EXISTS halves (n INTEGER)")

    with pytest.raises(sqlite3.OperationalError, match="database or disk is full"):
        async with temp_db.write() as connection:
            await connection.execute("INSERT INTO halves (n) VALUES (1)")
            raise sqlite3.OperationalError("database or disk is full")

    rows = await temp_db.fetch_all("SELECT n FROM halves")
    assert rows == []
