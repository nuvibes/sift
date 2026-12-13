# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every page statement keeps its plan whatever the planner was told: under statistics fresh for
both tables a page joins, and under a count of `assets` fresher than that of `viewer_assets`, none
builds a Bloom filter over the viewer's verdicts, which is a pass over the library per page."""

from __future__ import annotations

import pytest

from sift.kernel.access import AssetFilter, Where
from sift.kernel.access.repository.asset_orders import _ORDER_TAILS
from sift.kernel.access.repository.asset_positions import shuffled_query
from sift.kernel.access.repository.assets import (
    DRIVE_LIBRARY,
    DRIVE_VERDICT,
    assets_query,
    shuffle_binds,
)
from sift.kernel.db import Database

pytestmark = pytest.mark.anyio

_BINDS = {
    "viewer": "u",
    "is_admin": 1,
    "asset_id": None,
    "reveal": 0,
    "reveal_named": 0,
    "limit": 60,
    "offset": 0,
    "hidden_only": 0,
    "pinned_first": 0,
    "tag_id": None,
    "collection_id": None,
    "photo_set_id": None,
    "folder_ids_groups": None,
    "folder_depth_direct": 0,
    "text_rank": None,
    "semantic_rank": None,
    "after_key": None,
    "after_id": None,
    **shuffle_binds(3, 4000),
}

# Each table's own row and every index's first figure, scaled: the library as the planner is told.
_TOLD = (
    "UPDATE sqlite_stat1 SET stat = CASE WHEN instr(stat, ' ') = 0 THEN ?"
    " ELSE ? || substr(stat, instr(stat, ' ')) END WHERE tbl = ?"
)


async def _told(temp_db: Database, assets: int, verdicts: int) -> None:
    async with temp_db.write() as connection:
        for table, rows in (("assets", assets), ("viewer_assets", verdicts)):
            await connection.execute(_TOLD, (str(rows), str(rows), table))
        await connection.execute("ANALYZE sqlite_schema")


@pytest.fixture
async def library(access: object, temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await connection.executemany(
            "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
            " VALUES (?, ?, 1, 'image', ?)",
            [(f"f{n:05}", f"plan-{n}", n) for n in range(4000)],
        )
        await connection.execute(
            "INSERT INTO users (id, username, password_hash, role, created_at, disabled)"
            " VALUES ('u', 'plans', 'x', 'admin', 0, 0)"
        )
        await connection.executemany(
            "INSERT OR IGNORE INTO viewer_assets (user_id, asset_id, concealed) VALUES ('u', ?, 0)",
            [(f"f{n:05}",) for n in range(4000)],
        )
        await connection.execute("ANALYZE")


def _statements() -> list[tuple[str, str, dict[str, object]]]:
    plain, bound = AssetFilter().predicate()
    kind, kind_bound = AssetFilter(where=Where("media_type", ("image",))).predicate()
    found: list[tuple[str, str, dict[str, object]]] = []
    for sort in _ORDER_TAILS:
        for drive in (DRIVE_LIBRARY, DRIVE_VERDICT):
            for where, binds, narrowed, members in (
                (plain, bound, False, False),
                (kind, kind_bound, True, False),
                (kind, kind_bound, True, True),
            ):
                sql = assets_query(
                    sort,
                    where,
                    arranged=False,
                    counted=False,
                    drive=drive,
                    narrowed=narrowed,
                    members=members,
                )
                found.append((f"{sort} {drive} narrowed={narrowed} members={members}", sql, binds))
    found.append(("random walked", shuffled_query(plain), bound))
    found.append(("random walked under a kind", shuffled_query(kind), kind_bound))
    return found


@pytest.mark.parametrize(("assets", "verdicts"), [(4000, 4000), (4_000_000, 4000)])
async def test_no_page_builds_a_filter_over_the_verdicts(
    temp_db: Database, library: None, assets: int, verdicts: int
) -> None:
    await _told(temp_db, assets, verdicts)
    async with temp_db.write() as connection:
        for name, sql, bound in _statements():
            # nosemgrep: sift-no-string-built-sql
            rows = await connection.execute_fetchall("EXPLAIN QUERY PLAN " + sql, _BINDS | bound)
            steps = [str(row[3]) for row in rows]
            assert not [step for step in steps if step.startswith("BLOOM FILTER ON v")], (
                name,
                steps,
            )
