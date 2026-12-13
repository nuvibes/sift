# SPDX-License-Identifier: AGPL-3.0-or-later
"""The rating column reads the files this user rated, which are few, not every file a filter
keeps; its index on (user, rating) is made new and by the version 7 step of the user state."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.access import AssetFilter, Repository, Where
from sift.kernel.content import schema as content_schema
from sift.kernel.db import Database
from sift.testing.fixtures import Actors

pytestmark = pytest.mark.anyio

_ADD = (
    "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
    " VALUES (?, ?, 1, ?, ?)"
)
_PLACE = (
    "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
    " first_seen_at, last_seen_at) VALUES (?, ?, 'root', NULL, ?, ?, 0, 0)"
)
_RATED_INDEX = "SELECT 1 FROM sqlite_schema WHERE type = 'index' AND name = 'ix_aus_rated'"


def _steps(path: Path, sql: str, bound: Any) -> int:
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


async def test_the_rating_column_reads_the_rated_files_alone(
    access: Repository,
    actors: Actors,
    temp_db: Database,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def add(names: list[str], kind: str = "video") -> None:
        async with temp_db.write() as connection:
            await connection.executemany(
                _ADD, [(name, name, kind, n) for n, name in enumerate(names)]
            )
            await connection.executemany(_PLACE, [(name, name, name, name) for name in names])

    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES ('root', 'r', '/r', 0)"
    )
    await add(["r0", "r1", "r2"])
    for n, rating in enumerate((3, 3, 8)):
        await temp_db.execute(
            "INSERT INTO asset_user_state (asset_id, user_id, rating, updated_at)"
            " VALUES (?, ?, ?, 0)",
            (f"r{n}", actors.admin.id, rating),
        )
    statements: list[tuple[str, Any]] = []
    fetch_all = temp_db.fetch_all

    async def kept(sql: Any, *args: Any, **kwargs: Any) -> Any:
        statements.append((str(getattr(sql, "sql", sql)), args[0] if args else None))
        return await fetch_all(sql, *args, **kwargs)

    monkeypatch.setattr(temp_db, "fetch_all", kept)
    videos = AssetFilter(where=Where("media_type", ("video",)))
    taken: list[int] = []
    for size in (2_000, 8_000):
        # The library grows by photos; the videos the filter keeps are the three rated.
        await add([f"f{n:05}" for n in range(len(taken) * 2_000, size)], "image")
        statements.clear()
        column = await access.facet_counts(actors.admin, "rating", asset_filter=videos)
        assert [(one.value, one.count) for one in column] == [("3", 2), ("8", 1)]
        sql, bound = next(one for one in statements if "facet_value" in one[0])
        taken.append(_steps(tmp_path / "test.sqlite3", sql, bound))
    # Four times the library, the same three rated videos: the steps barely move.
    assert taken[1] < taken[0] * 3 // 2, taken


async def test_the_rated_index_is_made_new_and_by_the_step(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await content_schema.initialize_library(connection, on_disk=0)
        await content_schema.initialize_user_state(connection, on_disk=0)
        assert list(await connection.execute_fetchall(_RATED_INDEX))
        await connection.execute("DROP INDEX ix_aus_rated")
        await content_schema.initialize_user_state(connection, on_disk=7)
        assert not list(await connection.execute_fetchall(_RATED_INDEX))
        await content_schema.initialize_user_state(connection, on_disk=6)
        assert list(await connection.execute_fetchall(_RATED_INDEX))
