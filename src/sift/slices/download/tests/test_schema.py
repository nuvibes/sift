# SPDX-License-Identifier: AGPL-3.0-or-later
"""The slice's schema: what a new library gets, and that a library at this version is left alone.

The kernel records the declared version once an initializer returns, whatever it did, so a step
that runs when it should not is a table rebuilt under a running install.
"""

from __future__ import annotations

from pathlib import Path
from typing import get_args

import pytest

from sift.kernel.db import Connection, Database
from sift.slices.download.schema import (
    _BY_ID,
    _CREATE_DOWNLOADS,
    _DOWNLOAD_SITES,
    DOWNLOAD_VERSION,
    initialize_download,
)
from sift.slices.download.service import UsernameFrom
from sift.slices.download.tests.schema_support import DOWNLOADS_AT_30, ITEMS_AT_30

pytestmark = pytest.mark.anyio


async def _named_by_id(connection: Connection) -> None:
    """The two columns the step to 34 added, which every library past it holds, and the tables
    they name."""
    await connection.execute("CREATE TABLE sites (id TEXT PRIMARY KEY)")
    await connection.execute("CREATE TABLE people (id TEXT PRIMARY KEY)")
    for statement in _BY_ID:
        await connection.execute(statement)


_TABLES = "SELECT name FROM sqlite_master WHERE type = 'table'"


async def _bare(tmp_path: Path, name: str) -> Database:
    """A database with nothing in it: the shared fixture has already run every initializer."""
    database = Database(tmp_path / f"{name}.sqlite3")
    await database.connect()
    return database


async def _table_names(database: Database) -> set[str]:
    return {str(row["name"]) for row in await database.fetch_all(_TABLES)}


async def test_a_new_database_gets_every_table(tmp_path: Path) -> None:
    database = await _bare(tmp_path, "new")
    try:
        async with database.write() as connection:
            await initialize_download(connection, 0)
        # `secrets` is not here: it is the kernel's, since more than one slice needs sealed values.
        # Nor are the tunnels and their routes, which are the kernel component `tunnels`'s.
        tables = await _table_names(database)
        assert {
            "downloads",
            "site_connections",
            "download_items",
            "site_options",
            "site_art",
        } <= tables
        assert not {"tunnels", "tunnel_routes", "secrets"} & tables
    finally:
        await database.close()


async def test_a_database_already_at_this_version_is_left_alone(tmp_path: Path) -> None:
    """Nothing runs at all. That the tables are absent afterwards is what proves the step is
    guarded rather than merely idempotent."""
    database = await _bare(tmp_path, "current")
    try:
        async with database.write() as connection:
            await initialize_download(connection, DOWNLOAD_VERSION)
        assert await _table_names(database) == set()
    finally:
        await database.close()


def test_username_from_agrees_with_its_column() -> None:
    """The list is written twice, the service's type and the column's CHECK, and this keeps it one
    list: a source added to one and not the other is a write the database refuses."""
    spelled = "CHECK(username_from IN ({}))".format(
        ",".join(f"'{value}'" for value in get_args(UsernameFrom))
    )
    assert spelled in _CREATE_DOWNLOADS


async def test_the_step_to_33_adds_who_asked_and_leaves_older_rows_unasked(
    tmp_path: Path,
) -> None:
    """v33 writes who asked for a download. A row from before names nobody, and the column's
    key is the users table's, so a removed user's rows keep their downloads."""
    from sift.slices.download.schema import _LEFT_OUT, _NAMED_FROM

    database = await _bare(tmp_path, "at32")
    try:
        async with database.write() as connection:
            # The tables its keys name, which the kernel's components own.
            for owner in (
                "CREATE TABLE folders (id TEXT PRIMARY KEY)",
                "CREATE TABLE assets (id TEXT PRIMARY KEY)",
                "CREATE TABLE jobs (id TEXT PRIMARY KEY)",
                "CREATE TABLE users (id TEXT PRIMARY KEY)",
            ):
                await connection.execute(owner)
            await connection.execute(DOWNLOADS_AT_30)
            await connection.execute(ITEMS_AT_30)
            for statement in (*_NAMED_FROM, *_LEFT_OUT):
                await connection.execute(statement)
            await connection.execute(
                "INSERT INTO downloads (id, url, url_hash, created_at) VALUES ('d1', 'u', 'h', 0)"
            )
            await initialize_download(connection, 32)
            keys = list(await connection.execute_fetchall("PRAGMA foreign_key_list(downloads)"))
        row = await database.fetch_one("SELECT requested_by FROM downloads WHERE id = 'd1'")
        assert row is not None and row["requested_by"] is None
        assert ("users", "requested_by", "SET NULL") in {
            (str(one["table"]), str(one["from"]), str(one["on_delete"])) for one in keys
        }
    finally:
        await database.close()


#: A creator's picture as version 34 kept it: under the site's key and the name, as words.
_ART_AT_34 = (
    "CREATE TABLE site_art (scope TEXT PRIMARY KEY, path TEXT NOT NULL, stored_at INTEGER NOT NULL)"
)
_USERNAMES = "CREATE TABLE usernames (id TEXT PRIMARY KEY, site_id TEXT, name TEXT)"


@pytest.mark.parametrize(("usernames_kept", "linked"), [(True, "u1"), (False, None)])
async def test_the_step_to_35_links_a_creators_picture_to_its_username(
    tmp_path: Path, usernames_kept: bool, linked: str | None
) -> None:
    """The picture of a creator gets the id of the username its scope names, a site's own picture
    gets none, and a database with no usernames table still gets the column."""
    database = await _bare(tmp_path, "at34")
    try:
        async with database.write() as connection:
            for owner in (
                "CREATE TABLE folders (id TEXT PRIMARY KEY)",
                "CREATE TABLE assets (id TEXT PRIMARY KEY)",
                "CREATE TABLE jobs (id TEXT PRIMARY KEY)",
                *((_USERNAMES,) if usernames_kept else ()),
                _ART_AT_34,
                *_DOWNLOAD_SITES,
            ):
                await connection.execute(owner)
            await connection.execute(DOWNLOADS_AT_30)
            await connection.execute(ITEMS_AT_30)
            await _named_by_id(connection)
            await connection.execute("INSERT INTO sites (id) VALUES ('s1')")
            await connection.execute(
                "INSERT INTO download_sites (key, site_id, filed_at) VALUES ('tiktok', 's1', 0)"
            )
            if usernames_kept:
                await connection.execute(
                    "INSERT INTO usernames (id, site_id, name) VALUES ('u1', 's1', 'Riverbend')"
                )
            for scope in ("tiktok:riverbend", "tiktok"):
                await connection.execute(
                    "INSERT INTO site_art (scope, path, stored_at) VALUES (?, 'a.jpg', 0)", (scope,)
                )
            await initialize_download(connection, 34)
        rows = await database.fetch_all("SELECT scope, username_id FROM site_art ORDER BY scope")
        assert [tuple(row) for row in rows] == [("tiktok", None), ("tiktok:riverbend", linked)]
    finally:
        await database.close()


async def test_the_step_to_38_adds_the_refused_reads_and_leaves_older_rows_without(
    tmp_path: Path,
) -> None:
    database = await _bare(tmp_path, "at37")
    try:
        async with database.write() as connection:
            for owner in (
                "CREATE TABLE folders (id TEXT PRIMARY KEY)",
                "CREATE TABLE assets (id TEXT PRIMARY KEY)",
                "CREATE TABLE jobs (id TEXT PRIMARY KEY)",
            ):
                await connection.execute(owner)
            await connection.execute(DOWNLOADS_AT_30)
            await connection.execute(ITEMS_AT_30)
            await _named_by_id(connection)
            await connection.execute(
                "INSERT INTO downloads (id, url, url_hash, created_at) VALUES ('d1', 'u', 'h', 0)"
            )
            await initialize_download(connection, 37)
        row = await database.fetch_one("SELECT reads_refused FROM downloads WHERE id = 'd1'")
        assert row is not None and row["reads_refused"] is None
    finally:
        await database.close()


async def test_the_step_to_39_adds_why_a_download_waits_and_leaves_older_rows_without(
    tmp_path: Path,
) -> None:
    database = await _bare(tmp_path, "at38")
    try:
        async with database.write() as connection:
            for owner in (
                "CREATE TABLE folders (id TEXT PRIMARY KEY)",
                "CREATE TABLE assets (id TEXT PRIMARY KEY)",
                "CREATE TABLE jobs (id TEXT PRIMARY KEY)",
            ):
                await connection.execute(owner)
            await connection.execute(DOWNLOADS_AT_30)
            await connection.execute(ITEMS_AT_30)
            await _named_by_id(connection)
            await connection.execute("ALTER TABLE downloads ADD COLUMN reads_refused TEXT")
            await connection.execute(
                "INSERT INTO downloads (id, url, url_hash, created_at) VALUES ('d1', 'u', 'h', 0)"
            )
            await initialize_download(connection, 38)
        row = await database.fetch_one("SELECT waiting FROM downloads WHERE id = 'd1'")
        assert row is not None and row["waiting"] is None
    finally:
        await database.close()


async def test_the_step_to_41_adds_which_files_were_left_out_and_leaves_older_rows_without(
    tmp_path: Path,
) -> None:
    database = await _bare(tmp_path, "at40")
    try:
        async with database.write() as connection:
            for owner in (
                "CREATE TABLE folders (id TEXT PRIMARY KEY)",
                "CREATE TABLE assets (id TEXT PRIMARY KEY)",
                "CREATE TABLE jobs (id TEXT PRIMARY KEY)",
            ):
                await connection.execute(owner)
            await connection.execute(DOWNLOADS_AT_30)
            await connection.execute(ITEMS_AT_30)
            await _named_by_id(connection)
            await connection.execute(
                "INSERT INTO downloads (id, url, url_hash, created_at) VALUES ('d1', 'u', 'h', 0)"
            )
            await initialize_download(connection, 40)
            await initialize_download(connection, 40)
        row = await database.fetch_one("SELECT left_out_files FROM downloads WHERE id = 'd1'")
        assert row is not None and row["left_out_files"] is None
    finally:
        await database.close()


async def test_the_step_to_42_finds_a_files_downloads_and_when_they_ended_by_an_index(
    tmp_path: Path,
) -> None:
    """A delete reads the items by their file, as their reference to it is kept true."""
    database = await _bare(tmp_path, "at41")
    try:
        async with database.write() as connection:
            await connection.execute("CREATE TABLE folders (id TEXT PRIMARY KEY)")
            await connection.execute("CREATE TABLE assets (id TEXT PRIMARY KEY)")
            await connection.execute("CREATE TABLE jobs (id TEXT PRIMARY KEY)")
            await connection.execute(DOWNLOADS_AT_30)
            await connection.execute(ITEMS_AT_30)
            await initialize_download(connection, 41)
            await initialize_download(connection, 41)
        items = await database.fetch_all(
            "EXPLAIN QUERY PLAN SELECT 1 FROM download_items WHERE asset_id = 'a'"
        )
        assert "ix_download_items_asset" in items[0]["detail"]
        ended = await database.fetch_all(
            "EXPLAIN QUERY PLAN SELECT 1 FROM downloads WHERE finished_at > 5"
        )
        assert "ix_downloads_finished" in ended[0]["detail"]
    finally:
        await database.close()
