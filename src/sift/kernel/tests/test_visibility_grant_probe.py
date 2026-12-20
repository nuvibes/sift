# SPDX-License-Identifier: AGPL-3.0-or-later
"""The verdict probes the grants on each thing a file belongs to: its cost per pair does not grow
with how many grants the user holds, and the plan under real statistics seeks the grants by
thing."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from pathlib import Path

from sift.kernel.access import visibility_verdict
from sift.kernel.ids import new_id
from sift.kernel.sql_splice import splice
from sift.testing.fixture_library import FixtureLibrary, fixture_library

# The bits alone over every file for one user: the part of the verdict that reads the grants.
_BITS = splice(
    "SELECT SUM(COALESCE(({{BITS}}), 0)) FROM (SELECT ? AS user_id, a.id AS asset_id FROM assets a) p",
    BITS=visibility_verdict.LOGICAL_BITS,
)
_PLAN = splice("EXPLAIN QUERY PLAN {{BITS}}", BITS=_BITS)


def _steps(path: Path, user: str) -> int:
    connection = sqlite3.connect(path)
    steps = [0]

    def count() -> int:
        steps[0] += 1
        return 0

    connection.set_progress_handler(count, 1)
    try:
        connection.execute(_BITS, (user,)).fetchall()  # nosemgrep: sift-no-string-built-sql
    finally:
        connection.close()
    return steps[0]


def _grant_things(path: Path, user: str, how_many: int) -> None:
    """`how_many` tag shares for `user`, written past the triggers: only the grants are read, so
    tags no file carries cost what any grant costs."""
    connection = sqlite3.connect(path)
    try:
        connection.executemany(
            "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect,"
            " created_at) VALUES (?, 'tag', ?, ?, 'share', 0)",
            [(new_id(), new_id(), user) for _ in range(how_many)],
        )
        connection.execute("ANALYZE")
        connection.commit()
    finally:
        connection.close()


def _grants_unmeasured(path: Path) -> None:
    """The statistics as a library holds them when the grants table was too small to measure:
    no row for it, so the planner guesses that one user's grants are few."""
    connection = sqlite3.connect(path)
    try:
        connection.execute("DELETE FROM sqlite_stat1 WHERE tbl = 'acl_grants'")
        connection.commit()
    finally:
        connection.close()


async def _library(tmp_path: Path) -> FixtureLibrary:
    return await fixture_library(2_000, 3, tmp_path / "library.sqlite3")


async def test_a_pair_costs_the_same_however_many_grants_its_user_holds(tmp_path: Path) -> None:
    lib = await _library(tmp_path)
    few, many = lib.guests[0], lib.guests[-1]
    assert few != many
    connection = sqlite3.connect(lib.path)
    try:
        connection.execute("DELETE FROM acl_grants WHERE subject_user_id IN (?, ?)", (few, many))
        connection.commit()
    finally:
        connection.close()
    _grant_things(lib.path, few, 2)
    _grant_things(lib.path, many, 40)
    # Led by the user's grants, every membership of a file was walked once per grant: 40 grants
    # cost about twenty times 2. Led by the memberships, the grants add one seek per thing.
    assert _steps(lib.path, many) < 1.3 * _steps(lib.path, few)
    _grants_unmeasured(lib.path)
    assert _steps(lib.path, many) < 1.3 * _steps(lib.path, few)


async def test_the_verdict_seeks_the_grants_by_thing_under_real_statistics(
    tmp_path: Path,
) -> None:
    lib = await _library(tmp_path)
    guest = lib.guests[-1]
    _grant_things(lib.path, guest, 40)
    for measured in (True, False):
        if not measured:
            _grants_unmeasured(lib.path)
        connection = sqlite3.connect(lib.path)
        try:
            # nosemgrep: sift-no-string-built-sql
            plan = [str(row[3]) for row in connection.execute(_PLAN, (guest,))]
        finally:
            connection.close()
        probes = [line for line in plan if line.startswith("SEARCH g ")]
        assert probes, plan
        assert all("object_type=? AND object_id=?" in line for line in probes), probes
        # The probe comes after the memberships: a grant probe led by its user walks them again.
        assert plan.index(probes[0]) > max(
            i for i, line in enumerate(plan) if line.startswith("SCAN m")
        ), plan
