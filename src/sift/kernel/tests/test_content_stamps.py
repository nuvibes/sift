# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import zlib
from pathlib import Path
from typing import Any

import pytest
from blake3 import blake3

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.changes import About
from sift.kernel.config import Settings
from sift.kernel.content import hashing, identity_probes
from sift.kernel.content import schema as content_schema
from sift.kernel.content.identity import (
    PROBE_VERSION,
    PROBE_VERSION_NOT_A_JPEG,
    RECIPE_VERSIONS,
    ContentStore,
    DerivativeKind,
    ProbeKeep,
    lacks_derivative,
    lacks_fingerprint,
)
from sift.kernel.content.identity_probes import _ASSETS_LACKING_PROBE_ROWS
from sift.kernel.content.perceptual import FINGERPRINT_VERSION
from sift.kernel.db import Connection, Database
from sift.kernel.ids import new_id
from sift.kernel.landing import registered_landings
from sift.testing.fixtures import LibraryRoot
from sift.testing.owed import wanting
from sift.testing.statement_plans import plan_of

pytestmark = pytest.mark.regression

_EPOCH = 1_700_000_000


async def _asset(connection: Connection, asset_id: str, **hashes: str | None) -> None:
    await connection.execute(
        "INSERT INTO assets (id, identity, media_type, added_at, probed_at,"
        " phash, videohash, oshash, video_phash)"
        " VALUES (?, ?, 'video', ?, ?, ?, ?, ?, ?)",
        (
            asset_id,
            f"digest-{asset_id}",
            _EPOCH,
            _EPOCH,
            hashes.get("phash"),
            hashes.get("videohash"),
            hashes.get("oshash"),
            hashes.get("video_phash"),
        ),
    )


@pytest.fixture
async def store(temp_db: Database, settings: Any) -> ContentStore:
    await temp_db.initialize_schema()
    return ContentStore(temp_db, settings)


async def _one_video(temp_db: Database) -> str:
    asset_id = new_id()
    async with temp_db.write() as connection:
        await connection.execute(
            "INSERT INTO assets (id, identity, media_type, added_at, probed_at)"
            " VALUES (?, ?, 'video', ?, ?)",
            (asset_id, f"digest-{asset_id}", _EPOCH, _EPOCH),
        )
    return asset_id


async def _set_fingerprint_version(temp_db: Database, asset_id: str, version: int | None) -> None:
    async with temp_db.write() as connection:
        await connection.execute(
            "UPDATE assets SET fingerprint_version = ? WHERE id = ?", (version, asset_id)
        )


async def test_writing_the_four_hashes_says_which_generation_took_them(
    store: ContentStore, temp_db: Database
) -> None:
    asset_id = await _one_video(temp_db)

    await store.record_fingerprints(
        asset_id, phash="aa", videohash="bb", oshash="cc", video_phash="dd", name="clip.mp4"
    )

    async with temp_db.write() as connection:
        (row,) = await connection.execute_fetchall(
            "SELECT fingerprint_version FROM assets WHERE id = ?", (asset_id,)
        )
    assert row["fingerprint_version"] == FINGERPRINT_VERSION


async def test_a_file_fingerprinted_by_an_older_generation_is_offered_again(
    store: ContentStore, temp_db: Database, library_root: LibraryRoot
) -> None:
    asset_id = await _one_video(temp_db)
    await store.add_location(asset_id=asset_id, root_id=library_root.id, rel_path="clip.mp4")
    await store.record_fingerprints(
        asset_id, phash="aa", videohash="bb", oshash="cc", video_phash="dd", name="clip.mp4"
    )

    assert await store.unfingerprinted(10) == []
    assert await store.unfingerprinted_among([asset_id]) == set()
    assert await store.unfingerprinted_count() == 0

    await _set_fingerprint_version(temp_db, asset_id, FINGERPRINT_VERSION - 1)

    assert await store.unfingerprinted(10) == [asset_id]
    assert await store.unfingerprinted_among([asset_id]) == {asset_id}
    assert await store.unfingerprinted_count() == 1


async def test_a_picture_built_to_an_older_recipe_is_not_a_picture_this_build_has(
    store: ContentStore, temp_db: Database
) -> None:
    asset_id = await _one_video(temp_db)
    await store.add_derivative(asset_id, DerivativeKind.THUMB, extension="jpg")

    assert await store.lacking_derivative(DerivativeKind.THUMB, [asset_id]) == set()

    async with temp_db.write() as connection:
        await connection.execute("UPDATE derivatives SET recipe_version = recipe_version - 1")

    assert await store.lacking_derivative(DerivativeKind.THUMB, [asset_id]) == {asset_id}


async def test_a_picture_is_stamped_with_the_recipe_that_built_it(
    store: ContentStore, temp_db: Database
) -> None:
    asset_id = await _one_video(temp_db)

    await store.add_derivative(asset_id, DerivativeKind.SPRITE, extension="jpg")

    async with temp_db.write() as connection:
        (row,) = await connection.execute_fetchall(
            "SELECT recipe_version FROM derivatives WHERE kind = 'sprite'"
        )
    assert row["recipe_version"] == RECIPE_VERSIONS[DerivativeKind.SPRITE]


async def test_a_rebuilt_picture_is_stamped_with_the_recipe_that_rebuilt_it(
    store: ContentStore, temp_db: Database
) -> None:
    asset_id = await _one_video(temp_db)
    await store.add_derivative(asset_id, DerivativeKind.THUMB, extension="jpg")
    async with temp_db.write() as connection:
        await connection.execute("UPDATE derivatives SET recipe_version = 0")

    await store.add_derivative(asset_id, DerivativeKind.THUMB, extension="jpg")

    async with temp_db.write() as connection:
        rows = list(await connection.execute_fetchall("SELECT recipe_version FROM derivatives"))
    assert [row["recipe_version"] for row in rows] == [RECIPE_VERSIONS[DerivativeKind.THUMB]]


async def test_what_the_tool_said_is_kept_beside_the_fields_read_out_of_it(
    store: ContentStore, temp_db: Database
) -> None:
    asset_id = await _one_video(temp_db)

    await store.record_probe(
        asset_id,
        width=1920,
        height=1080,
        audio_channels=2,
        audio_sample_rate=48_000,
        keep=ProbeKeep(body=b"compressed", tool="ffprobe version 7.1.5"),
    )

    async with temp_db.write() as connection:
        (row,) = await connection.execute_fetchall(
            "SELECT probe_version, tool, body FROM asset_probes WHERE asset_id = ?", (asset_id,)
        )
        (asset,) = await connection.execute_fetchall(
            "SELECT audio_channels, audio_sample_rate FROM assets WHERE id = ?", (asset_id,)
        )
    assert row["tool"] == "ffprobe version 7.1.5"
    assert row["body"] == b"compressed"
    assert row["probe_version"] == PROBE_VERSION
    assert asset["audio_channels"] == 2
    assert asset["audio_sample_rate"] == 48_000


async def test_a_kept_answer_is_handed_back_whole_and_a_file_never_kept_has_none(
    store: ContentStore, temp_db: Database
) -> None:
    kept = await _one_video(temp_db)
    never = await _one_video(temp_db)
    await store.record_probe(kept, keep=ProbeKeep(body=b"compressed", tool="ffprobe"))

    assert await store.kept_probe(kept) == b"compressed"
    assert await store.kept_probe(never) is None


async def test_only_the_files_never_read_are_unread_among_those_asked_about(
    store: ContentStore, temp_db: Database
) -> None:
    read = await _one_video(temp_db)
    unread = new_id()
    async with temp_db.write() as connection:
        await connection.execute(
            "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'video', ?)",
            (unread, f"digest-{unread}", _EPOCH),
        )

    assert await store.unread_among([read, unread, new_id()]) == {unread}


async def test_a_kept_answer_goes_when_the_file_does(
    store: ContentStore, temp_db: Database
) -> None:
    asset_id = await _one_video(temp_db)
    await store.record_probe(asset_id, keep=ProbeKeep(body=b"x", tool="ffprobe"))

    async with temp_db.write() as connection:
        await connection.execute("DELETE FROM assets WHERE id = ?", (asset_id,))
        rows = list(await connection.execute_fetchall("SELECT asset_id FROM asset_probes"))
    assert rows == []


async def test_the_catch_up_offers_only_files_whose_reading_was_never_kept(
    store: ContentStore, temp_db: Database
) -> None:
    kept = await _one_video(temp_db)
    await store.record_probe(kept, keep=ProbeKeep(body=b"x", tool="ffprobe"))
    waiting = await _one_video(temp_db)
    async with temp_db.write() as connection:
        await connection.execute(
            "INSERT INTO assets (id, identity, media_type, added_at) VALUES"
            " (?, 'digest-unread', 'video', ?)",
            (new_id(), _EPOCH),
        )

    assert await store.assets_lacking_probe_rows(10) == [waiting]
    assert await store.assets_lacking_probe_rows_count() == 1


async def test_the_catch_up_offers_the_oldest_first_and_reads_the_files_as_they_lie(
    store: ContentStore, temp_db: Database
) -> None:
    newest, oldest, middle = [await _one_video(temp_db) for _ in range(3)]
    for asset_id, at in ((newest, 30), (oldest, 10), (middle, 20)):
        await temp_db.execute(
            "UPDATE assets SET probed_at = 1, added_at = ? WHERE id = ?", (at, asset_id)
        )

    assert await store.assets_lacking_probe_rows(2) == [oldest, middle]
    plan = plan_of(
        Path(temp_db.path),
        _ASSETS_LACKING_PROBE_ROWS,
        (PROBE_VERSION_NOT_A_JPEG, PROBE_VERSION, 2),
    )
    assert not any("ix_assets_added_id" in step for step in plan)


async def test_the_catch_up_writes_the_answer_and_the_sound_together(
    store: ContentStore, temp_db: Database
) -> None:
    asset_id = await _one_video(temp_db)
    async with temp_db.write() as connection:
        await connection.execute("UPDATE assets SET width = 1920 WHERE id = ?", (asset_id,))

    await store.keep_probe(
        asset_id,
        ProbeKeep(body=b"y", tool="ffprobe"),
        audio_channels=6,
        audio_sample_rate=44_100,
    )

    async with temp_db.write() as connection:
        (row,) = await connection.execute_fetchall(
            "SELECT width, audio_channels, audio_sample_rate FROM assets WHERE id = ?", (asset_id,)
        )
        (kept,) = await connection.execute_fetchall("SELECT body FROM asset_probes")
    assert row["width"] == 1920, "the catch-up blanked a field it was never given"
    assert row["audio_channels"] == 6
    assert row["audio_sample_rate"] == 44_100
    assert kept["body"] == b"y"


async def test_the_set_wise_count_asks_the_same_question_as_the_pass(
    store: ContentStore, temp_db: Database, library_root: LibraryRoot
) -> None:
    asset_id = await _one_video(temp_db)
    await store.add_location(asset_id=asset_id, root_id=library_root.id, rel_path="clip.mp4")
    await store.record_fingerprints(
        asset_id, phash="aa", videohash="bb", oshash="cc", video_phash="dd", name="clip.mp4"
    )
    await store.add_derivative(asset_id, DerivativeKind.THUMB, extension="jpg")

    thumbnails = lacks_derivative([DerivativeKind.THUMB])
    assert thumbnails is not None, "a kind that was asked for is a term"
    terms = [lacks_fingerprint(), thumbnails]
    settled = await store.count_lacking(terms)
    assert settled.each == (0, 0)
    assert settled.files == 0

    await _set_fingerprint_version(temp_db, asset_id, FINGERPRINT_VERSION - 1)
    async with temp_db.write() as connection:
        await connection.execute("UPDATE derivatives SET recipe_version = recipe_version - 1")

    behind = await store.count_lacking(terms)
    assert behind.each == (1, 1)
    assert behind.files == 1, "one file lacking two things is one file"


async def _landed_library(connection: Connection) -> None:
    await content_schema.initialize_library(connection, on_disk=0)
    await content_schema.initialize_content(connection, on_disk=0)
    await _asset(connection, "a-fresh")


async def test_a_file_that_lands_has_every_byte_of_it_digested(
    temp_db: Database, tmp_path: Path, settings: Settings
) -> None:
    async with temp_db.write() as connection:
        await _landed_library(connection)

    staged = tmp_path / "arrived.mp4"
    staged.write_bytes(b"the bytes that arrived" * 500)
    await hashing.WholeDigestLanding(temp_db).landed(staged, "digest-a-fresh", settings)

    row = await temp_db.fetch_one("SELECT whole_digest FROM assets WHERE id = 'a-fresh'")
    assert row is not None
    assert row["whole_digest"] == blake3(staged.read_bytes()).hexdigest()


async def test_a_row_that_already_carries_a_digest_is_never_argued_with(
    temp_db: Database, tmp_path: Path, settings: Settings
) -> None:
    async with temp_db.write() as connection:
        await _landed_library(connection)
        await connection.execute("UPDATE assets SET whole_digest = 'already' WHERE id = 'a-fresh'")

    staged = tmp_path / "arrived.mp4"
    staged.write_bytes(b"different bytes entirely")
    await hashing.WholeDigestLanding(temp_db).landed(staged, "digest-a-fresh", settings)

    row = await temp_db.fetch_one("SELECT whole_digest FROM assets WHERE id = 'a-fresh'")
    assert row is not None
    assert row["whole_digest"] == "already"


async def test_bytes_no_asset_row_claims_write_nothing_and_do_not_fail(
    temp_db: Database, tmp_path: Path, settings: Settings
) -> None:
    async with temp_db.write() as connection:
        await _landed_library(connection)

    staged = tmp_path / "arrived.mp4"
    staged.write_bytes(b"nobody's bytes")
    await hashing.WholeDigestLanding(temp_db).landed(staged, "digest-nothing-here", settings)

    rows = await temp_db.fetch_all("SELECT whole_digest FROM assets WHERE whole_digest IS NOT NULL")
    assert list(rows) == []


def test_the_landing_is_registered_so_a_file_arriving_reaches_it() -> None:
    assert hashing.WholeDigestLanding.name in registered_landings()


async def test_the_files_with_sound_are_counted_apart_from_the_library(
    store: ContentStore, temp_db: Database, library_root: LibraryRoot
) -> None:
    async with temp_db.write() as connection:
        await _asset(connection, "01HX00000000000000000000A1")
        await _asset(connection, "01HX00000000000000000000A2")
        await connection.execute(
            "UPDATE assets SET acodec = 'aac' WHERE id = ?", ("01HX00000000000000000000A1",)
        )
    for asset_id in ("01HX00000000000000000000A1", "01HX00000000000000000000A2"):
        await store.add_location(asset_id=asset_id, root_id=library_root.id, rel_path=asset_id)
    assert await wanting(store, "music") == 1
    assert await store.asset_count() == 2


def _reading(ratio: str) -> ProbeKeep:
    video = {"codec_type": "video", "width": 720, "height": 576, "sample_aspect_ratio": ratio}
    said = json.dumps({"format": {}, "streams": [video]}, separators=(",", ":"))
    return ProbeKeep(body=zlib.compress(said.encode()), tool="ffprobe")


async def _drawn_squeezed(store: ContentStore, temp_db: Database) -> str:
    asset_id = await _one_video(temp_db)
    await temp_db.execute("UPDATE assets SET width = 720, height = 576 WHERE id = ?", (asset_id,))
    for params in ({}, {"at_ms": 400}):
        await store.add_derivative(
            asset_id, DerivativeKind.THUMB, extension="jpg", params=params, size_bytes=1
        )
    return asset_id


async def _size_and_recipes(temp_db: Database, asset_id: str) -> tuple[int, int, set[int]]:
    row = await temp_db.fetch_one("SELECT width, height FROM assets WHERE id = ?", (asset_id,))
    assert row is not None
    made = await temp_db.fetch_all(
        "SELECT recipe_version FROM derivatives WHERE asset_id = ?", (asset_id,)
    )
    return row["width"], row["height"], {one["recipe_version"] for one in made}


_CURRENT = RECIPE_VERSIONS[DerivativeKind.THUMB]


async def test_the_catch_up_owes_every_picture_of_a_video_drawn_squeezed(
    store: ContentStore, temp_db: Database
) -> None:
    wide = await _drawn_squeezed(store, temp_db)
    square = await _drawn_squeezed(store, temp_db)

    await store.keep_probe(wide, _reading("64:45"), width=1024, height=576)
    await store.keep_probe(square, _reading("1:1"), width=720, height=576)

    assert await _size_and_recipes(temp_db, wide) == (1024, 576, {0})
    assert await store.stills_owed_again(wide) == [400]
    assert await _size_and_recipes(temp_db, square) == (720, 576, {_CURRENT})
    assert await store.stills_owed_again(square) == []


async def test_a_new_reading_owes_the_pictures_made_at_another_size(
    store: ContentStore, temp_db: Database
) -> None:
    asset_id = await _drawn_squeezed(store, temp_db)

    await store.record_probe(asset_id, width=1024, height=576, keep=_reading("64:45"))
    assert await _size_and_recipes(temp_db, asset_id) == (1024, 576, {0})

    await temp_db.execute("UPDATE derivatives SET recipe_version = ?", (_CURRENT,))
    await store.record_probe(asset_id, width=1024, height=576, keep=_reading("64:45"))
    assert await _size_and_recipes(temp_db, asset_id) == (1024, 576, {_CURRENT})


async def test_a_size_stored_squeezed_is_put_right_once_from_the_kept_reading(
    store: ContentStore, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    asset_id = await _drawn_squeezed(store, temp_db)
    kept = _reading("64:45")
    await temp_db.execute(
        "INSERT INTO asset_probes (asset_id, probe_version, probed_at, tool, body)"
        " VALUES (?, 1, 1, ?, ?)",
        (asset_id, kept.tool, kept.body),
    )
    told: list[object] = []
    monkeypatch.setattr(identity_probes, "announce", lambda _to, about: told.append(about))
    monkeypatch.setattr(identity_probes, "announce_picture", lambda _to: told.append("picture"))

    assert await store.take_shown_size(asset_id) is True
    assert await _size_and_recipes(temp_db, asset_id) == (1024, 576, {0})
    assert told == ["picture", About.LIBRARY], "open screens draw it again"

    assert await store.take_shown_size(asset_id) is False
    assert len(told) == 2
