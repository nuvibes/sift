# SPDX-License-Identifier: AGPL-3.0-or-later
"""The newest file a viewer may see under each username: one seek per username, the same answer
as ranking every file filed under them."""

from __future__ import annotations

import json
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from pathlib import Path

import pytest

from sift.kernel.access import AssetFilter
from sift.kernel.access.constraints import Where
from sift.kernel.access.repository import assets
from sift.testing.fixture_library import fixture_library

pytestmark = pytest.mark.integration


def _ranked(where: str) -> str:
    """Every file under the usernames ranked, the newest of each kept."""
    return (
        assets._CTES  # noqa: S608 (module constants and named values only)
        + "\nSELECT username_id, asset_id FROM ("
        + "\nSELECT filed.username_id AS username_id, a.id AS asset_id,"
        + "\n       ROW_NUMBER() OVER (PARTITION BY filed.username_id"
        + "\n                          ORDER BY filed.decided_at DESC, a.id DESC) AS nth"
        + assets._FROM_AT
        + assets._COUNTED_JOINS
        + "\n  JOIN asset_usernames filed ON filed.asset_id = a.id"
        + "\n   AND filed.username_id IN (SELECT value FROM json_each(:newest_of))"
        + assets._WHERE_AT
        + assets._WHERE_OPEN
        + where
        + assets._CONDITIONS
        + "\n) WHERE nth = 1"
    )


def _values(
    viewer: str, names: list[str], reveal: int, bound: dict[str, object]
) -> dict[str, object]:
    return bound | {
        "viewer": viewer,
        "asset_id": None,
        "tag_id": None,
        "collection_id": None,
        "reveal": reveal,
        "hidden_only": 0,
        "newest_of": json.dumps(names),
    }


async def test_one_seek_per_username_answers_as_the_ranking_did(tmp_path: Path) -> None:
    lib = await fixture_library(2_000, 7, tmp_path / "library.sqlite3")
    connection = sqlite3.connect(lib.path)
    try:
        names = [
            str(row[0])
            for row in connection.execute(
                "SELECT username_id FROM asset_usernames GROUP BY username_id"
                " ORDER BY COUNT(*) DESC LIMIT 25"
            )
        ]
        names.append("no-such-username")
        old_where, old_bound = AssetFilter(where=Where("usernames", tuple(names))).predicate()
        new_where, new_bound = AssetFilter().predicate()
        ranked, seek = _ranked(old_where), assets.newest_filed_query(new_where)
        compared = 0
        for viewer in (lib.admin, *lib.guests):
            for reveal in (0, 1):
                old = sorted(connection.execute(ranked, _values(viewer, names, reveal, old_bound)))
                new = sorted(connection.execute(seek, _values(viewer, names, reveal, new_bound)))
                assert new == old, (viewer, reveal)
                compared += len(old)
        assert compared
        plan = [
            str(row[3])
            for row in connection.execute(
                # nosemgrep: sift-no-string-built-sql
                "EXPLAIN QUERY PLAN " + seek,
                _values(lib.admin, names, 1, new_bound),
            )
        ]
        # Driven from the usernames asked about, each sought by its key: no file walked.
        assert plan[0].startswith("SCAN n VIRTUAL TABLE"), plan
        assert not [one for one in plan[1:] if one.startswith("SCAN")], plan
        searched = [one.split()[1] for one in plan if one.startswith("SEARCH")]
        assert searched.index("filed") < searched.index("a") < searched.index("v"), plan
    finally:
        connection.close()


async def _steps(tmp_path: Path, files: int) -> int:
    """The steps the seek takes for the ten most-filed usernames of a library of `files`."""
    lib = await fixture_library(files, 7, tmp_path / f"library-{files}.sqlite3")
    connection = sqlite3.connect(lib.path)
    try:
        names = [
            str(row[0])
            for row in connection.execute(
                "SELECT username_id FROM asset_usernames GROUP BY username_id"
                " ORDER BY COUNT(*) DESC LIMIT 10"
            )
        ]
        where, bound = AssetFilter().predicate()
        counted = [0]

        def step() -> int:
            counted[0] += 1
            return 0

        connection.set_progress_handler(step, 1)
        found = connection.execute(
            assets.newest_filed_query(where), _values(lib.admin, names, 1, bound)
        ).fetchall()
        connection.set_progress_handler(None, 1)
        assert len(found) == len(names)
        return counted[0]
    finally:
        connection.close()


async def test_the_seek_costs_the_same_at_four_times_the_library(tmp_path: Path) -> None:
    """Each username's filings are read newest first by their index, so the seek stops at the
    first file the viewer may see however many are filed there."""
    small = await _steps(tmp_path, 2_000)
    large = await _steps(tmp_path, 8_000)
    assert large <= small * 1.1, (small, large)
