# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.kernel.content import backlog
from sift.kernel.db import Connection, Database
from sift.slices.watermarks import schema as watermark_schema
from sift.slices.watermarks import signatures, weights
from sift.slices.watermarks.store import Read, Store

pytestmark = pytest.mark.regression

_EPOCH = 1_700_000_000_000
_ASSET = "01HX0000000000000000000800"
_UNSCANNED = "01HX0000000000000000000801"

_THEN = "pp-ocrv3-mobile-en"


async def _parents(connection: Connection) -> None:
    for statement in backlog.TABLES:
        await connection.execute(statement)
    await connection.execute(
        "CREATE TABLE assets (id TEXT PRIMARY KEY, identity TEXT NOT NULL UNIQUE, "
        "media_type TEXT NOT NULL, added_at INTEGER NOT NULL)"
    )
    await connection.execute("CREATE TABLE sites (id TEXT PRIMARY KEY, name TEXT NOT NULL)")
    for asset, identity in ((_ASSET, "one"), (_UNSCANNED, "two")):
        await connection.execute(
            "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'video', ?)",
            (asset, identity, _EPOCH),
        )


async def test_a_reading_written_now_carries_the_model_and_the_matcher(temp_db: Database) -> None:
    store = Store(temp_db)
    async with temp_db.write() as connection:
        await _parents(connection)
        await watermark_schema.initialize(connection, on_disk=0)

        await store.remember_on(
            connection, asset_id=_ASSET, revision=weights.REVISION, identity="one", found=1
        )
        await store.record_on(
            connection,
            asset_id=_ASSET,
            read=Read(
                text="onlyfans.com/wrenhalloway",
                kind=signatures.SITE,
                site="OnlyFans",
                username="wrenhalloway",
                confidence=0.9,
                frame_ms=1000,
            ),
        )

        row = await (
            await connection.execute(
                "SELECT revision, matcher_version FROM watermark_reads WHERE asset_id = ?",
                (_ASSET,),
            )
        ).fetchone()
        assert row is not None
        assert str(row["revision"]) == weights.REVISION
        assert int(row["matcher_version"]) == signatures.MATCHER_VERSION


async def test_the_marks_found_count_leaves_out_a_reading_nothing_stands_behind(
    temp_db: Database,
) -> None:
    store = Store(temp_db)
    async with temp_db.write() as connection:
        await _parents(connection)
        await watermark_schema.initialize(connection, on_disk=0)
        await connection.execute(
            "INSERT INTO watermark_reads (asset_id, text, kind, site, username, confidence, "
            "frame_ms, revision, matcher_version, read_at) "
            "VALUES (?, 'onlyfans.com', 'site', 'OnlyFans', NULL, 0.9, 1000, ?, ?, ?)",
            (_ASSET, _THEN, signatures.MATCHER_VERSION, _EPOCH),
        )
        await connection.execute(
            "INSERT INTO watermark_reads (asset_id, text, kind, site, username, confidence, "
            "frame_ms, revision, matcher_version, read_at) "
            "VALUES (?, 'fansly.com', 'site', 'Fansly', NULL, 0.9, 1000, ?, ?, ?)",
            (_UNSCANNED, weights.REVISION, signatures.MATCHER_VERSION - 1, _EPOCH),
        )

    assert await store.found_count() == 0

    async with temp_db.write() as connection:
        await connection.execute(
            "UPDATE watermark_reads SET revision = ?, matcher_version = ? WHERE asset_id = ?",
            (weights.REVISION, signatures.MATCHER_VERSION, _ASSET),
        )

    assert await store.found_count() == 1


async def test_forgetting_says_how_many_went_including_the_ones_nothing_stood_behind(
    temp_db: Database,
) -> None:
    store = Store(temp_db)
    async with temp_db.write() as connection:
        await _parents(connection)
        await watermark_schema.initialize(connection, on_disk=0)
        await connection.execute(
            "INSERT INTO watermark_reads (asset_id, text, kind, site, username, confidence, "
            "frame_ms, revision, matcher_version, read_at) "
            "VALUES (?, 'onlyfans.com', 'site', 'OnlyFans', NULL, 0.9, 1000, ?, ?, ?)",
            (_ASSET, _THEN, signatures.MATCHER_VERSION, _EPOCH),
        )

    assert await store.found_count() == 0
    assert await store.forget_everything() == 1
