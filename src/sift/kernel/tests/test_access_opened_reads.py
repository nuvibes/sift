# SPDX-License-Identifier: AGPL-3.0-or-later
"""Recently viewed (`opened`) answers what the viewed rows and the part-way rows answer together,
and reads a file's own row only for a state row not viewed, the one the part-way rule needs its
length for: a viewer's views cost one read of their state rows, not a seek into the library each."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from pathlib import Path

import pytest

from sift.kernel.access import AssetFilter, Where
from sift.kernel.access.constraints import _RESUMING_HERE
from sift.kernel.db import Database

pytestmark = pytest.mark.anyio

# The rule as one join of every state row to its file, the form this one replaces.
_JOINED = (
    "SELECT a.id FROM assets a WHERE a.id IN (SELECT s.asset_id FROM asset_user_state s"  # noqa: S608
    " JOIN assets sa ON sa.id = s.asset_id WHERE s.user_id = :viewer"
    " AND (s.last_viewed_at IS NOT NULL OR " + _RESUMING_HERE + ")) ORDER BY a.id"
)
_ADD = (
    "INSERT INTO assets (id, identity, identity_version, media_type, added_at, duration_ms)"
    " VALUES (?, ?, 1, 'video', ?, ?)"
)
_STATE = (
    "INSERT INTO asset_user_state (asset_id, user_id, last_viewed_at, resume_ms, updated_at)"
    " VALUES (?, 'u', ?, ?, 0)"
)


def _sql() -> tuple[str, dict[str, object]]:
    where, bound = AssetFilter(where=Where("opened"), resume_min_ms=60_000).predicate()
    return "SELECT a.id FROM assets a WHERE " + where + " ORDER BY a.id", {**bound, "viewer": "u"}  # noqa: S608


def _steps(path: Path, sql: str, bound: dict[str, object]) -> int:
    connection = sqlite3.connect(path)
    try:
        taken = [0]

        def count() -> int:
            taken[0] += 1
            return 0

        connection.set_progress_handler(count, 10)
        connection.execute(sql, bound).fetchall()
        return taken[0]
    finally:
        connection.close()


async def test_opened_is_the_joined_answer_and_seeks_no_viewed_file(
    access: object, temp_db: Database, tmp_path: Path
) -> None:
    sql, bound = _sql()
    async with temp_db.write() as connection:
        await connection.execute(
            "INSERT INTO users (id, username, password_hash, role, created_at, disabled)"
            " VALUES ('u', 'u', 'x', 'admin', 0, 0)"
        )
        # Part-way, finished, barely begun, no length, viewed: every arm of the rule.
        hour = 3_600_000
        cases = [
            ("p1", None, hour // 2, hour),
            ("p2", None, hour - 1_000, hour),
            ("p3", None, 1_000, hour),
            ("p4", None, 5_000, None),
            ("p5", 7, 5_000, None),
            ("p6", None, None, hour),
        ]
        for n, (asset, viewed, resume, length) in enumerate(cases):
            await connection.execute(_ADD, (asset, asset, n, length))
            await connection.execute(_STATE, (asset, viewed, resume))
        await connection.commit()
        # nosemgrep: sift-no-string-built-sql
        rows = await connection.execute_fetchall(_JOINED, bound)
        assert (
            [str(row[0]) for row in await connection.execute_fetchall(sql, bound)]
            == [str(row[0]) for row in rows]
            == ["p1", "p5"]
        )
        taken: list[tuple[int, int]] = []
        for size in (2_000, 8_000):
            await connection.execute("DELETE FROM assets WHERE id LIKE 'v%'")
            await connection.executemany(
                _ADD, [(f"v{n:05}", f"v{n}", n, hour) for n in range(size)]
            )
            await connection.executemany(_STATE, [(f"v{n:05}", n + 1, None) for n in range(size)])
            await connection.commit()
            # nosemgrep: sift-no-string-built-sql
            rows = await connection.execute_fetchall(_JOINED, bound)
            assert [str(row[0]) for row in await connection.execute_fetchall(sql, bound)] == [
                str(row[0]) for row in rows
            ]
            path = tmp_path / "test.sqlite3"
            taken.append((_steps(path, sql, bound), _steps(path, _JOINED, bound)))
    # Both read every state row; the joined form seeks each viewed file as well, and costs more
    # by about that seek per row at either size (some fifteen in a hundred steps here).
    for kept, joined in taken:
        assert kept * 8 < joined * 7, taken
