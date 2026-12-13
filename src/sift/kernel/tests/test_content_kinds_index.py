# SPDX-License-Identifier: AGPL-3.0-or-later
"""The kinds index: built new, added by the version 34 step, read by a count or a column under a
kind, and kept off a page, whose order's own index stops at the page."""

from __future__ import annotations

from typing import Any, cast

import pytest

from sift.kernel.access import AnyOf, AssetFilter, Repository, Where
from sift.kernel.access.repository.asset_facets import FACETS
from sift.kernel.access.repository.assets import assets_query, facet_query, shuffle_binds
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.content import schema as content_schema
from sift.kernel.db import Connection, Database
from sift.kernel.ids import new_id
from sift.kernel.tests.test_columns_of_kinds import _file, _Heard, library
from sift.testing.fixtures import Actors, World

pytestmark = pytest.mark.anyio

_INDEXES = "SELECT name FROM sqlite_master WHERE type = 'index'"


async def _indexes(connection: Connection) -> set[str]:
    return {str(row[0]) for row in await connection.execute_fetchall(_INDEXES)}


async def _library(connection: Connection) -> None:
    await content_schema.initialize_library(connection, on_disk=0)
    await content_schema.initialize_content(connection, on_disk=0)


async def test_a_new_library_has_it(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await _library(connection)
        assert "ix_assets_media" in await _indexes(connection)


async def test_a_library_at_version_33_gets_it(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await _library(connection)
        await connection.execute("DROP INDEX ix_assets_media")
        await content_schema.initialize_content(connection, on_disk=33)
        assert "ix_assets_media" in await _indexes(connection)


async def test_a_library_at_version_34_is_left_alone(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await _library(connection)
        await connection.execute("DROP INDEX ix_assets_media")
        await content_schema.initialize_content(connection, on_disk=34)
        assert "ix_assets_media" not in await _indexes(connection)


#: A library's own shape: most files stills, a few in a hundred videos, a handful of GIFs.
_SKEW = (("image", 40000), ("video", 3000), ("gif", 60))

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
    **shuffle_binds(None, None),
}


async def _plan(access: object, temp_db: Database, sql: str, bound: dict[str, object]) -> str:
    async with temp_db.write() as connection:
        # nosemgrep: sift-no-string-built-sql
        rows = await connection.execute_fetchall("EXPLAIN QUERY PLAN " + sql, _BINDS | bound)
    return " | ".join(str(row[3]) for row in rows)


@pytest.fixture
async def skewed(access: object, temp_db: Database) -> None:
    """The skew, analysed the way the library analyses itself."""
    rows = [
        (f"{kind}-{n}", f"skew-{kind}-{n}", kind, n) for kind, count in _SKEW for n in range(count)
    ]
    async with temp_db.write() as connection:
        await connection.executemany(
            "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
            " VALUES (?, ?, 1, ?, ?)",
            rows,
        )
        await connection.execute("PRAGMA analysis_limit=400")
        await connection.execute("ANALYZE assets")


_THEATER = AssetFilter(
    where=AnyOf((Where("media_type", ("video",)), Where("media_type", ("gif",))))
)


async def test_a_column_under_kinds_reads_the_kinds_index(
    access: object, temp_db: Database, skewed: None
) -> None:
    where, bound = _THEATER.predicate(whole=True)
    joins, value = FACETS["people"]
    plan = await _plan(access, temp_db, facet_query(where, joins=joins, value=value), bound)
    assert "ix_assets_media" in plan, plan


async def test_a_page_under_a_kind_walks_its_order_and_not_the_kind(
    access: object, temp_db: Database, skewed: None
) -> None:
    where, bound = AssetFilter(where=Where("media_type", ("video",))).predicate()
    sql = assets_query("newest", where, arranged=False, counted=False, narrowed=True)
    plan = await _plan(access, temp_db, sql, bound)
    assert "ix_assets_media" not in plan, plan
    assert "ix_assets_added_id" in plan, plan


async def test_a_page_walks_the_order_only_under_a_kind_of_many_files(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """A kind of most of the library is read off the order's own index, which stops at the page;
    a kind of a few files off those files, which the order's index would pass over looking for."""
    await library(temp_db, access, world, actors)
    for _ in range(40):
        await _file(temp_db, "image", (world.root_two, None, f"m{new_id()}.jpg"))
    for kind, walked in (("image", True), ("gif", False)):
        heard = _Heard(temp_db.path)
        try:
            page = await FileReads(cast(Any, heard), cast(Any, None)).visible_assets(
                actors.admin, asset_filter=AssetFilter(where=Where("media_type", (kind,)))
            )
        finally:
            heard.connection.close()
        assert page.items, kind
        ordered = [sql for sql in heard.sent if "INDEXED BY ix_assets_added_id" in sql]
        assert bool(ordered) == walked, (kind, heard.sent)
