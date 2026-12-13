# SPDX-License-Identifier: AGPL-3.0-or-later
"""The count of videos waiting for a fingerprint reads the indexes of the files waiting, under the
statistics a large library leaves, where the planner left alone takes the index of every video."""

from __future__ import annotations

import pytest

from sift.kernel.content.duplicates import _AWAITING_FINGERPRINT as _AWAITING
from sift.kernel.db import Database

pytestmark = pytest.mark.anyio

#: `sqlite_stat1` as a library of 309,205 files left it.
_STATISTICS = (
    ("assets", "ix_assets_media", "309205 201"),
    ("assets", "ix_assets_print_version", "309205 201"),
    ("assets", "ix_assets_video_unhashed", "0 0"),
    ("assets", "sqlite_autoindex_assets_1", "309205 1"),
    ("file_verdicts", "sqlite_autoindex_file_verdicts_1", "14 2 1"),
)


async def test_the_awaiting_count_reads_the_files_waiting_under_a_large_librarys_statistics(
    temp_db: Database,
) -> None:
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await connection.execute("ANALYZE sqlite_schema")
        await connection.execute("DELETE FROM sqlite_stat1")
        await connection.executemany(
            "INSERT INTO sqlite_stat1 (tbl, idx, stat) VALUES (?, ?, ?)", _STATISTICS
        )
        await connection.execute("ANALYZE sqlite_schema")
        plan = await connection.execute_fetchall(
            "EXPLAIN QUERY PLAN " + _AWAITING,  # nosemgrep: sift-no-string-built-sql
            (1, "fingerprints"),
        )
    details = [str(row[3]) for row in plan]
    assert any("ix_assets_video_unhashed" in one for one in details), details
    assert any("ix_assets_print_version" in one for one in details), details
    assert not any("ix_assets_media" in one for one in details), details
