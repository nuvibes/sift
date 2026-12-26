# SPDX-License-Identifier: AGPL-3.0-or-later
"""The clause that leaves out a thing being deleted."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel

from sift.kernel.being_deleted import staying


def test_a_thing_being_deleted_is_left_out_and_one_being_merged_away_is_kept() -> None:
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE merging (kind TEXT, losing_id TEXT, keeping_id TEXT)")
    con.execute("CREATE TABLE people (id TEXT)")
    con.executemany("INSERT INTO people VALUES (?)", [("going",), ("merged",), ("other",)])
    con.executemany(
        "INSERT INTO merging VALUES (?, ?, ?)",
        [("person", "going", ""), ("person", "merged", "other"), ("site", "other", "")],
    )
    clause = staying("'person'", "p.id")
    # nosemgrep: sift-no-string-built-sql
    found = con.execute(f"SELECT p.id FROM people p WHERE {clause} ORDER BY p.id")  # noqa: S608
    assert [row[0] for row in found] == ["merged", "other"]
