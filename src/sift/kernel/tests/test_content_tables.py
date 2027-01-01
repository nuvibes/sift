# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import struct
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel import changes
from sift.kernel.changes import ChangeBus
from sift.kernel.content import hashing, identity, schema
from sift.kernel.content.hashing import (
    hash_file,
)
from sift.kernel.content.identity import (
    ContentStore,
    DerivativeKind,
    Lack,
    Lacking,
    LocationStatus,
    VerdictProduct,
    lacks_derivative,
    lacks_fingerprint,
)
from sift.kernel.content.identity_counts import wanted_by_both, wanted_inside
from sift.kernel.content.schema import CONTENT_COMPONENT, LIBRARY_COMPONENT
from sift.kernel.db import Connection, Database, registered_components
from sift.kernel.ids import new_id
from sift.kernel.ingress import (
    ALLOWED_MEDIA,
    Kind,
    MediaType,
)
from sift.kernel.tests.content_helpers import (
    GOLDEN_IDENTITY,
    _make_legacy,
    checked,
    corpus_survives,  # noqa: F401
    place,
)
from sift.kernel.vocabulary import FINGERPRINTS_EMPTY
from sift.testing.fixtures import LibraryRoot
from sift.testing.owed import wanting


@pytest.mark.parametrize(
    ("table", "column", "enum"),
    [
        ("assets", "media_type", Kind),
        ("asset_locations", "status", LocationStatus),
        ("derivatives", "kind", DerivativeKind),
    ],
)
async def test_the_check_constraints_agree_with_the_enums(
    temp_db: Database, table: str, column: str, enum: Any
) -> None:
    await temp_db.initialize_schema()
    row = await temp_db.fetch_one(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
    )
    assert row is not None

    ddl = str(row["sql"])
    start = ddl.index(f"CHECK({column} IN (")
    constraint = ddl[start : ddl.index(")", start)]

    assert {member.value for member in enum} == set(
        constraint.split("(")[-1].replace("'", "").split(",")
    )


async def test_an_initializer_at_its_current_version_does_nothing(
    temp_db: Database, library_root: LibraryRoot
) -> None:
    async with temp_db.write() as connection:
        await schema.initialize_library(connection, on_disk=schema.LIBRARY_VERSION)
        await schema.initialize_content(connection, on_disk=schema.CONTENT_VERSION)
        await schema.initialize_user_state(connection, on_disk=schema.USER_STATE_VERSION)

    survivors = await temp_db.fetch_all("SELECT id FROM library_roots")
    assert [row["id"] for row in survivors] == [library_root.id]


_ASSETS_V1 = """
CREATE TABLE assets (
  id                TEXT PRIMARY KEY,
  identity            TEXT NOT NULL UNIQUE,
  media_type        TEXT NOT NULL CHECK(media_type IN ('video','image','gif')),
  mime              TEXT,
  width             INTEGER,
  height            INTEGER,
  duration_ms       INTEGER,
  size_bytes        INTEGER,
  container         TEXT,
  vcodec            TEXT,
  acodec            TEXT,
  phash             TEXT,
  videohash         TEXT,
  original_filename TEXT,
  vault             INTEGER NOT NULL DEFAULT 0,
  added_at          INTEGER NOT NULL,
  probed_at         INTEGER
)
"""

_ASSETS_BEFORE_THE_SAMPLE = """
CREATE TABLE assets (
  id         TEXT PRIMARY KEY,
  blake3     TEXT NOT NULL UNIQUE,
  media_type TEXT NOT NULL CHECK(media_type IN ('video','image','gif')),
  added_at   INTEGER NOT NULL,
  probed_at  INTEGER
)
"""

_DERIVATIVES_V3 = """
CREATE TABLE derivatives (
  id             TEXT PRIMARY KEY,
  asset_id       TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  kind           TEXT NOT NULL CHECK(kind IN ('thumb','preview','sprite','rendition')),
  rel_cache_path TEXT NOT NULL,
  params         TEXT NOT NULL DEFAULT '{}',
  size_bytes     INTEGER,
  created_at     INTEGER NOT NULL,
  UNIQUE(asset_id, kind, params)
)
"""


async def _old_content_tables(connection: Connection) -> None:
    await connection.execute(_ASSETS_V1)
    await connection.execute("ALTER TABLE assets ADD COLUMN fps REAL")
    await connection.execute("ALTER TABLE assets ADD COLUMN interleave_gap INTEGER")
    await connection.execute(_DERIVATIVES_V3)
    await connection.execute(
        "CREATE INDEX IF NOT EXISTS ix_derivatives_asset ON derivatives(asset_id)"
    )


async def test_a_fresh_library_has_neither_flag(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await connection.execute("DROP TABLE IF EXISTS folders")
        await connection.execute("DROP TABLE IF EXISTS library_roots")
        await schema.initialize_library(connection, on_disk=0)

    columns = [
        row["name"]
        for row in await temp_db.fetch_all("SELECT name FROM pragma_table_info('library_roots')")
    ]
    assert "managed" not in columns
    assert "watched" not in columns


_USER_STATE_V1 = """
CREATE TABLE asset_user_state (
  asset_id       TEXT NOT NULL,
  user_id        TEXT NOT NULL,
  favorite       INTEGER NOT NULL DEFAULT 0,
  rating         INTEGER CHECK(rating IS NULL OR rating BETWEEN 1 AND 5),
  view_count     INTEGER NOT NULL DEFAULT 0,
  watched_ms     INTEGER NOT NULL DEFAULT 0,
  last_viewed_at INTEGER,
  updated_at     INTEGER NOT NULL,
  PRIMARY KEY (asset_id, user_id)
)
"""


async def test_a_fresh_watch_history_does_not_also_run_the_resume_migration(
    temp_db: Database,
) -> None:
    async with temp_db.write() as connection:
        await connection.execute("DROP TABLE IF EXISTS asset_user_state")
        await schema.initialize_user_state(connection, on_disk=0)

    columns = await temp_db.fetch_all("SELECT name FROM pragma_table_info('asset_user_state')")
    assert [row["name"] for row in columns].count("resume_ms") == 1


_USER_STATE_STEP_INDEXES = (
    "ix_aus_rated",
    "ix_aus_viewed_order",
    "ix_aus_views",
    "ix_aus_o_count",
    "ix_aus_held",
)
_DROP_USER_STATE_STEP_INDEXES = (
    "DROP INDEX ix_aus_rated",
    "DROP INDEX ix_aus_viewed_order",
    "DROP INDEX ix_aus_views",
    "DROP INDEX ix_aus_o_count",
    "DROP INDEX ix_aus_held",
)


async def test_a_watch_history_from_version_six_gets_every_later_index(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        for statement in _DROP_USER_STATE_STEP_INDEXES:
            await connection.execute(statement)
        await schema.initialize_user_state(connection, on_disk=6)

    rows = await temp_db.fetch_all(
        "SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'asset_user_state'"
    )
    assert set(_USER_STATE_STEP_INDEXES) <= {row["name"] for row in rows}


async def test_content_is_created_after_the_library_it_points_at() -> None:
    components = registered_components()
    assert LIBRARY_COMPONENT in components[CONTENT_COMPONENT].depends_on


@pytest.mark.integration
async def test_deleting_an_asset_takes_its_locations_and_derivatives_with_it(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    target = place("accepted.mp4", library_root, "clip.mp4")
    result = await content_store.ingest(
        checked(target, settings), root_id=library_root.id, rel_path="clip.mp4"
    )
    await content_store.add_derivative(result.asset.id, DerivativeKind.THUMB, extension="jpg")

    await temp_db.execute("DELETE FROM assets WHERE id = ?", (result.asset.id,))

    assert await content_store.locations(result.asset.id) == []
    assert await content_store.derivatives(result.asset.id) == []


@pytest.mark.integration
async def test_a_location_cannot_point_at_a_root_that_does_not_exist(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    target = place("accepted.mp4", library_root, "clip.mp4")
    proof = checked(target, settings)
    digest = await hash_file(proof)
    asset, _ = await content_store.upsert_asset(
        digest=digest, media=proof.media, size_bytes=proof.size
    )

    with pytest.raises(Exception, match="FOREIGN KEY"):
        await content_store.add_location(asset_id=asset.id, root_id=new_id(), rel_path="clip.mp4")


@pytest.mark.regression
async def test_two_thumbnails_with_no_settings_are_one_row(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    target = place("accepted.mp4", library_root, "clip.mp4")
    result = await content_store.ingest(
        checked(target, settings), root_id=library_root.id, rel_path="clip.mp4"
    )

    await content_store.add_derivative(result.asset.id, DerivativeKind.THUMB, extension="jpg")
    await content_store.add_derivative(result.asset.id, DerivativeKind.THUMB, extension="jpg")

    rows = await temp_db.fetch_all(
        "SELECT params FROM derivatives WHERE asset_id = ?", (result.asset.id,)
    )
    assert len(rows) == 1
    assert rows[0]["params"] == "{}"


def test_the_exact_file_hash_is_the_length_plus_both_ends() -> None:
    head = struct.pack("<QQ", 1, 2)
    tail = struct.pack("<QQ", 3, 4)
    assert hashing.oshash(head, tail, 32) == f"{1 + 2 + 3 + 4 + 32:016x}"


def test_the_exact_file_hash_wraps_rather_than_growing() -> None:
    head = struct.pack("<Q", 0xFFFFFFFFFFFFFFFF)
    tail = struct.pack("<Q", 0)
    assert hashing.oshash(head, tail, 16) == f"{15:016x}"


def test_a_file_too_small_to_hash_says_so_rather_than_guessing() -> None:
    with pytest.raises(ValueError, match="eight bytes"):
        hashing.oshash(b"", b"", 8)


def test_a_partial_word_is_refused() -> None:
    with pytest.raises(ValueError, match="8-byte words"):
        hashing.oshash(b"1234567", b"12345678", 64)


async def test_a_real_file_is_hashed_from_both_of_its_ends(tmp_path: Path) -> None:
    path = tmp_path / "clip.bin"
    path.write_bytes(bytes(range(256)) * 1024)
    size = path.stat().st_size

    expected = hashing.oshash(
        path.read_bytes()[: hashing.OSHASH_CHUNK],
        path.read_bytes()[-hashing.OSHASH_CHUNK :],
        size,
    )
    assert await hashing.oshash_file(path) == expected


async def test_a_short_file_uses_as_much_of_itself_as_divides_by_eight(tmp_path: Path) -> None:
    path = tmp_path / "tiny.bin"
    path.write_bytes(b"A" * 100)
    got = await hashing.oshash_file(path)
    assert got == hashing.oshash(b"A" * 96, b"A" * 96, 100)


async def test_a_file_of_eight_bytes_has_no_exact_hash(tmp_path: Path) -> None:
    path = tmp_path / "nothing.bin"
    path.write_bytes(b"12345678")
    assert await hashing.oshash_file(path) is None


async def test_the_stash_box_columns_are_not_added_twice_to_a_fresh_database(
    temp_db: Database,
) -> None:
    async with temp_db.write() as connection:
        await schema.initialize_library(connection, on_disk=0)
        await schema.initialize_content(connection, on_disk=0)
    columns = [
        str(row["name"])
        for row in await temp_db.fetch_all("SELECT name FROM pragma_table_info('assets')")
    ]
    assert columns, "a fresh database has no assets table at all"
    duplicated = sorted({name for name in columns if columns.count(name) > 1})
    assert not duplicated, f"a fresh database declared these columns twice: {duplicated}"


async def test_the_two_stash_box_hashes_are_written_without_touching_anything_else(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    store = content_store
    ingested = await store.ingest(
        checked(place("accepted.mp4", library_root, "clip.mp4"), settings),
        root_id=library_root.id,
        rel_path="clip.mp4",
    )
    await store.record_probe(ingested.asset.id, width=1920, height=1080, duration_ms=210000)

    await store.record_fingerprints(
        ingested.asset.id,
        phash="1122334455667788",
        videohash="8877665544332211",
        oshash="5ca1ab1e0dd5eed1",
        video_phash="deadbeef0badf00d",
    )

    after = await store.get(ingested.asset.id)
    assert after is not None
    assert after.phash == "1122334455667788"
    assert after.videohash == "8877665544332211"
    assert after.oshash == "5ca1ab1e0dd5eed1"
    assert after.video_phash == "deadbeef0badf00d"
    assert (after.width, after.height, after.duration_ms) == (1920, 1080, 210000)


async def test_a_read_that_gave_nothing_to_compare_says_so_on_its_event(
    content_store: ContentStore,
    library_root: Any,
    settings: Any,
) -> None:
    store = content_store
    empty = await store.ingest(
        checked(place("accepted.mp4", library_root, "silent.mp4"), settings),
        root_id=library_root.id,
        rel_path="silent.mp4",
    )
    full = await store.ingest(
        checked(place("accepted.jpg", library_root, "shot.jpg"), settings),
        root_id=library_root.id,
        rel_path="shot.jpg",
    )

    await store.record_fingerprints(
        empty.asset.id, phash="", videohash="", oshash="", video_phash=""
    )
    await store.record_fingerprints(
        full.asset.id, phash="1122334455667788", videohash=None, oshash=None, video_phash=None
    )

    rows = await store._db.fetch_all(
        "SELECT s.subject_id AS asset_id, d.payload AS payload FROM workbench_decisions d "
        "JOIN workbench_decision_subjects s ON s.decision_id = d.id WHERE d.verb = 'scanned'"
    )
    said = {str(row["asset_id"]): row["payload"] for row in rows}
    assert json.loads(said[empty.asset.id]) == {FINGERPRINTS_EMPTY: True}
    assert FINGERPRINTS_EMPTY not in json.loads(said[full.asset.id] or "{}")


async def test_a_scan_only_probe_does_not_blank_the_fingerprints_it_did_not_compute(
    content_store: ContentStore,
    library_root: Any,
    settings: Any,
) -> None:
    store = content_store
    ingested = await store.ingest(
        checked(place("accepted.mp4", library_root, "clip.mp4"), settings),
        root_id=library_root.id,
        rel_path="clip.mp4",
    )
    await store.record_probe(
        ingested.asset.id, width=1920, height=1080, duration_ms=210000, phash="aaaabbbbccccdddd"
    )

    await store.record_probe(
        ingested.asset.id, width=1280, height=720, duration_ms=210000, keep_fingerprints=True
    )

    after = await store.get(ingested.asset.id)
    assert after is not None
    assert after.phash == "aaaabbbbccccdddd", "a scan that computed no fingerprint erased one"
    assert (after.width, after.height) == (1280, 720), "the pass wrote nothing at all"


async def test_a_caller_cannot_hand_over_a_fingerprint_and_ask_for_it_to_be_dropped(
    content_store: ContentStore,
) -> None:
    store = content_store
    video = next(media for media in ALLOWED_MEDIA if media.kind is Kind.VIDEO)
    asset, _ = await store.upsert_asset(digest="keep", media=video, size_bytes=1)

    with pytest.raises(ValueError, match="asked to keep"):
        await store.record_probe(asset.id, phash="0011223344556677", keep_fingerprints=True)


async def test_everything_read_and_missing_a_fingerprint_is_offered_to_the_backfill(
    content_store: ContentStore,
    library_root: LibraryRoot,
) -> None:
    store = content_store
    video = next(media for media in ALLOWED_MEDIA if media.kind is Kind.VIDEO)
    still = next(media for media in ALLOWED_MEDIA if media.kind is Kind.IMAGE)

    async def read(digest: str, media: MediaType) -> str:
        asset, _ = await store.upsert_asset(digest=digest, media=media, size_bytes=1)
        await store.record_probe(asset.id, width=16, height=16, duration_ms=1000)
        await store.add_location(asset_id=asset.id, root_id=library_root.id, rel_path=digest)
        return asset.id

    waiting = await read("a", video)
    picture = await read("b", still)

    done = await read("c", video)
    await store.record_fingerprints(
        done, phash="aa", videohash="bb", oshash="0123456789abcdef", video_phash="cc"
    )

    broken = await read("d", video)
    await store.record_fingerprints(broken, phash="", videohash="", oshash="", video_phash="")

    shot = await read("e", still)
    await store.record_fingerprints(shot, phash="dd", videohash=None, oshash=None, video_phash=None)

    unread, _ = await store.upsert_asset(digest="f", media=video, size_bytes=1)
    await store.add_location(asset_id=unread.id, root_id=library_root.id, rel_path="f")

    refused = await read("g", video)
    await store.record_verdict(
        refused,
        VerdictProduct.FINGERPRINTS,
        code="not_decodable",
        reason="this file could not be decoded",
    )
    blinked = await read("h", video)
    await store.record_verdict(
        blinked,
        VerdictProduct.FINGERPRINTS,
        code="unreadable",
        reason="the share was away",
        transient=True,
    )
    gone, _ = await store.upsert_asset(digest="i", media=video, size_bytes=1)
    await store.record_probe(gone.id, width=16, height=16, duration_ms=1000)
    copy = await store.add_location(asset_id=gone.id, root_id=library_root.id, rel_path="i")
    assert await store.mark_missing(copy.id)

    offered = await store.unfingerprinted(10)

    assert offered == [waiting, picture, blinked], "the wrong files are waiting for a fingerprint"
    assert done not in offered
    assert broken not in offered, "a file recorded as unreadable comes back for ever"
    assert shot not in offered, "a photograph is being asked for a video fingerprint"
    assert unread.id not in offered, "a file nobody has read is being fingerprinted"
    assert refused not in offered, "a file the pass has given up on is offered to it again"
    assert gone.id not in offered, "a file with no copy to read is offered to the pass"
    assert await store.unfingerprinted_count() == 3
    assert await store.unfingerprinted_among(
        [waiting, picture, done, broken, shot, refused, blinked, unread.id, gone.id, "nobody"]
    ) == {waiting, picture, blinked}

    assert await store.unfingerprinted(10, skip=1) == [picture, blinked]
    assert await store.unfingerprinted(1, skip=2) == [blinked]
    assert await store.unfingerprinted(10, skip=3) == []
    assert await store.unfingerprinted(10) == [waiting, picture, blinked]
    with pytest.raises(ValueError):
        await store.unfingerprinted(10, skip=-1)
    assert await store.count_lacking([lacks_fingerprint()]) == Lacking(each=(3,), files=3)


async def test_the_set_wise_count_agrees_with_the_page_question_and_counts_a_file_once(
    content_store: ContentStore,
    library_root: LibraryRoot,
) -> None:
    store = content_store
    video = next(media for media in ALLOWED_MEDIA if media.kind is Kind.VIDEO)

    async def read(digest: str) -> str:
        asset, _ = await store.upsert_asset(digest=digest, media=video, size_bytes=1)
        await store.record_probe(asset.id, width=16, height=16, duration_ms=1000)
        await store.add_location(asset_id=asset.id, root_id=library_root.id, rel_path=digest)
        return asset.id

    bare, thumbed, pictured = [await read(digest) for digest in ("bare", "thumbed", "pictured")]
    await store.add_derivative(thumbed, DerivativeKind.THUMB, extension="jpg")
    await store.add_derivative(pictured, DerivativeKind.THUMB, extension="jpg")
    await store.add_derivative(pictured, DerivativeKind.PREVIEW, extension="mp4")
    await store.record_fingerprints(
        pictured, phash="aa", videohash="bb", oshash="0123456789abcdef", video_phash="cc"
    )
    unread, _ = await store.upsert_asset(digest="unread", media=video, size_bytes=1)

    pictures = lacks_derivative([DerivativeKind.THUMB, DerivativeKind.PREVIEW])
    assert pictures is not None
    everything = [bare, thumbed, pictured, unread.id]
    page = await store.lacking_derivative(DerivativeKind.THUMB, everything) | (
        await store.lacking_derivative(DerivativeKind.PREVIEW, everything)
    )
    assert page == {bare, thumbed}

    counted = await store.count_lacking([pictures, lacks_fingerprint()])
    assert counted == Lacking(each=(2, 2), files=2), "bare and thumbed lack both; one file each"

    assert await store.count_lacking([pictures, lacks_fingerprint()], ticked=[True, False]) == (
        Lacking(each=(2, 2), files=2)
    )
    assert await store.count_lacking([pictures, lacks_fingerprint()], ticked=[False, False]) == (
        Lacking(each=(2, 2), files=0)
    )
    only_previews = lacks_derivative([DerivativeKind.PREVIEW])
    assert only_previews is not None
    assert await store.count_lacking(
        [only_previews, lacks_fingerprint()], ticked=[True, False]
    ) == (Lacking(each=(2, 2), files=2))
    assert await store.count_lacking(
        [Lack("a.id = ?", (thumbed,)), lacks_fingerprint()], ticked=[True, False]
    ) == Lacking(each=(1, 2), files=1)

    assert lacks_derivative([]) is None, "no kind wanted is nothing lacking, not a term"
    assert await store.count_lacking([]) == Lacking(each=(), files=0)
    with pytest.raises(ValueError, match="one tick per term"):
        await store.count_lacking([pictures], ticked=[True, False])


async def test_a_folder_that_refuses_a_piece_of_work_takes_its_files_out_of_every_count_of_it(
    content_store: ContentStore, library_root: LibraryRoot, temp_db: Database
) -> None:
    store = content_store
    video = next(media for media in ALLOWED_MEDIA if media.kind is Kind.VIDEO)
    refusing = new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'no', '/no', 0)",
        (refusing,),
    )

    async def taken_in(digest: str, roots: tuple[str, ...], *, read: bool = True) -> str:
        asset, _ = await store.upsert_asset(digest=digest, media=video, size_bytes=1)
        if read:
            await store.record_probe(asset.id, width=16, height=16, duration_ms=1000)
        for root in roots:
            await store.add_location(asset_id=asset.id, root_id=root, rel_path=digest)
        return asset.id

    await taken_in("refused", (refusing,))
    await taken_in("both", (refusing, library_root.id))
    await taken_in("open", (library_root.id,))
    await taken_in("unread-refused", (refusing,), read=False)
    await taken_in("unread-open", (library_root.id,), read=False)

    assert identity.wanted_outside([]) is None
    assert identity.wanted_outside([[], []]) is None
    within = identity.wanted_outside([[refusing]])
    assert within is not None
    two_keys = identity.wanted_outside([[refusing], [refusing, library_root.id]])
    assert two_keys is not None and len(two_keys.params) == 4

    assert (await store.asset_count(), await store.asset_count(within)) == (5, 3)
    thumbs = VerdictProduct.THUMBNAILS.value
    assert await wanting(store, thumbs) == 5
    assert await wanting(store, thumbs, within) == 3
    assert await store.coming_count(thumbs) == 2
    assert await store.coming_count(thumbs, within) == 1

    lacking = lacks_derivative([DerivativeKind.THUMB])
    assert lacking is not None
    narrowed = replace(lacking, product=thumbs, within=within)
    assert await store.count_lacking([lacking]) == Lacking(each=(3,), files=3)
    assert await store.count_lacking([narrowed]) == Lacking(each=(2,), files=2)


async def test_folders_that_turn_work_on_count_their_files_and_no_others(
    content_store: ContentStore, library_root: LibraryRoot, temp_db: Database
) -> None:
    video = next(media for media in ALLOWED_MEDIA if media.kind is Kind.VIDEO)
    allowing = new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'yes', '/yes', 0)",
        (allowing,),
    )
    for digest, roots in (
        ("allowed", (allowing,)),
        ("both", (allowing, library_root.id)),
        ("outside", (library_root.id,)),
    ):
        asset, _ = await content_store.upsert_asset(digest=digest, media=video, size_bytes=1)
        for root in roots:
            await content_store.add_location(asset_id=asset.id, root_id=root, rel_path=digest)
    await temp_db.execute(
        "UPDATE asset_locations SET status = 'missing' WHERE rel_path = 'allowed'"
    )

    assert wanted_inside([]) is None
    assert wanted_inside([[], []]) is None
    one_key = wanted_inside([[allowing]])
    assert await content_store.asset_count(one_key) == 2
    two_keys = wanted_inside([[allowing], [library_root.id]])
    assert await content_store.asset_count(two_keys) == 1

    refusing = identity.wanted_outside([[library_root.id]])
    assert wanted_by_both(None, None) is None
    assert wanted_by_both(one_key, None) == one_key
    assert wanted_by_both(None, refusing) == refusing
    assert await content_store.asset_count(refusing) == 2
    either = wanted_inside([[allowing, library_root.id]])
    assert await content_store.asset_count(either) == 3
    assert await content_store.asset_count(wanted_by_both(either, refusing)) == 2


async def test_an_arriving_files_fingerprints_write_no_line_of_their_own(
    content_store: ContentStore, temp_db: Database
) -> None:
    store = content_store
    arriving = await _read_video(store, "arriving")
    swept = await _read_video(store, "swept")
    for asset_id, is_arriving in ((arriving, True), (swept, False)):
        await store.record_fingerprints(
            asset_id,
            phash="aa",
            videohash="bb",
            oshash="0123456789abcdef",
            video_phash="cc",
            arriving=is_arriving,
        )

    after = await store.get(arriving)
    assert after is not None and after.phash == "aa"
    lines = await temp_db.fetch_all(
        "SELECT subject_id FROM workbench_decision_subjects WHERE kind = 'asset'"
    )
    assert [str(row["subject_id"]) for row in lines] == [swept]


async def test_a_split_count_refuses_a_tick_list_of_the_wrong_length(
    content_store: ContentStore,
) -> None:
    thumbs = lacks_derivative([DerivativeKind.THUMB])
    assert thumbs is not None
    with pytest.raises(ValueError, match="one tick per term"):
        await content_store.count_lacking_by_kind([thumbs], ticked=[True, False])


async def test_the_count_by_kind_splits_the_same_count_by_media_kind(
    content_store: ContentStore, library_root: LibraryRoot
) -> None:
    store = content_store
    video = next(media for media in ALLOWED_MEDIA if media.kind is Kind.VIDEO)
    image = next(media for media in ALLOWED_MEDIA if media.kind is Kind.IMAGE)

    async def read(digest: str, media: MediaType) -> str:
        asset, _ = await store.upsert_asset(digest=digest, media=media, size_bytes=1)
        await store.record_probe(asset.id, width=16, height=16, duration_ms=1000)
        await store.add_location(asset_id=asset.id, root_id=library_root.id, rel_path=digest)
        return asset.id

    clips = [await read(f"clip{n}", video) for n in range(3)]
    shots = [await read(f"shot{n}", image) for n in range(2)]
    await store.add_derivative(clips[0], DerivativeKind.THUMB, extension="jpg")
    await store.upsert_asset(digest="unread", media=video, size_bytes=1)

    thumbs = lacks_derivative([DerivativeKind.THUMB])
    assert thumbs is not None
    split = await store.count_lacking_by_kind([thumbs])
    assert split == {
        "video": Lacking(each=(2,), files=2, lengths={1: 2}),
        "image": Lacking(each=(2,), files=2),
    }
    whole = await store.count_lacking([thumbs])
    assert sum(one.files for one in split.values()) == whole.files
    assert await store.count_lacking_by_kind([]) == {}

    assert await store.kinds_of([clips[0], shots[0], "nobody"]) == {
        clips[0]: "video",
        shots[0]: "image",
    }
    assert await store.kinds_of([]) == {}


async def _read_video(store: ContentStore, digest: str) -> str:
    video = next(media for media in ALLOWED_MEDIA if media.kind is Kind.VIDEO)
    asset, _ = await store.upsert_asset(digest=digest, media=video, size_bytes=1)
    await store.record_probe(asset.id, width=16, height=16, duration_ms=1000)
    return asset.id


async def test_a_verdict_is_written_once_per_file_and_product_and_can_be_taken_back(
    content_store: ContentStore,
) -> None:
    store = content_store
    one = await _read_video(store, "one")
    other = await _read_video(store, "other")

    await store.record_verdict(one, VerdictProduct.THUMBNAILS, code="no_frame", reason="No frame.")
    await store.record_verdict(one, VerdictProduct.FACES, code="no_frame", reason="No frame.")
    await store.record_verdict(
        other,
        VerdictProduct.THUMBNAILS,
        code="share_away",
        reason="The share was away.",
        transient=True,
    )

    kept = await store.verdict_of(one, VerdictProduct.THUMBNAILS)
    assert kept is not None and kept.code == "no_frame" and kept.transient is False
    assert [v.product for v in await store.verdicts_of(one)] == ["faces", "thumbnails"]
    await store.record_verdict(
        one, VerdictProduct.THUMBNAILS, code="truncated", reason="Cut short."
    )
    kept = await store.verdict_of(one, VerdictProduct.THUMBNAILS)
    assert kept is not None and kept.code == "truncated"

    assert await store.verdicted_among(VerdictProduct.THUMBNAILS, [one, other, "nobody"]) == {one}
    assert await store.products_given_up_on() == {"thumbnails", "faces"}

    assert await store.forget_transient_verdicts(other) == 1
    assert await store.forget_transient_verdicts(one) == 0
    assert await store.verdicts_of(other) == []

    assert await store.clear_verdicts(VerdictProduct.THUMBNAILS) == 1
    assert await store.verdict_of(one, VerdictProduct.THUMBNAILS) is None
    assert await store.verdict_of(one, VerdictProduct.FACES) is not None


async def test_what_keeps_a_file_from_a_pass_is_one_answer_each(
    content_store: ContentStore, library_root: LibraryRoot
) -> None:
    faces = VerdictProduct.FACES
    made = {}
    for name in ("gone", "refused", "unread", "tried", "open"):
        made[name] = await _read_video(content_store, name)
        if name != "gone":
            await content_store.add_location(
                asset_id=made[name], root_id=library_root.id, rel_path=f"{name}.mp4"
            )
    for name, transient in (("gone", False), ("refused", False), ("tried", True)):
        await content_store.record_verdict(
            made[name], faces, code="x", reason="y", transient=transient
        )
    await content_store.record_verdict(
        made["open"], VerdictProduct.THUMBNAILS, code="x", reason="y"
    )
    await content_store._db.execute(
        "UPDATE assets SET probed_at = NULL WHERE id = ?", (made["unread"],)
    )

    reach = await content_store.reach_of([*made.values(), "nobody"], faces)

    assert reach == {asset_id: name for name, asset_id in made.items()}
    assert await content_store.reach_of([], faces) == {}


async def test_trying_fingerprints_again_offers_the_files_left_empty_and_no_other(
    content_store: ContentStore, library_root: LibraryRoot
) -> None:
    files = {}
    for name, value in (("empty", ""), ("full", "0f0f0f0f0f0f0f0f")):
        files[name] = await _read_video(content_store, name)
        await content_store.add_location(
            asset_id=files[name],
            root_id=library_root.id,
            rel_path=f"{name}.mp4",
            size_bytes=1,
            mtime=1,
        )
        await content_store.record_fingerprints(
            files[name], phash=value, videohash=value, oshash=value, video_phash=value
        )

    await content_store.clear_verdicts(VerdictProduct.THUMBNAILS)
    assert await content_store.unfingerprinted(10) == [], "another product's verdicts"

    await content_store.clear_verdicts(VerdictProduct.FINGERPRINTS)
    assert await content_store.unfingerprinted(10) == [files["empty"]]
    kept = await content_store.get(files["full"])
    assert kept is not None and kept.phash == "0f0f0f0f0f0f0f0f"


async def test_the_standing_verdicts_on_a_page_are_read_per_file_for_the_products_asked(
    content_store: ContentStore,
) -> None:
    store = content_store
    one = await _read_video(store, "one")
    other = await _read_video(store, "other")
    clean = await _read_video(store, "clean")
    await store.record_verdict(one, VerdictProduct.THUMBNAILS, code="no_frame", reason="No frame.")
    await store.record_verdict(one, VerdictProduct.FACES, code="no_frame", reason="No frame.")
    await store.record_verdict(
        other, VerdictProduct.THUMBNAILS, code="away", reason="Away.", transient=True
    )
    await store.record_verdict(other, VerdictProduct.FACES, code="no_frame", reason="No frame.")

    found = await store.standing_verdicts_among(
        [one, other, clean], [VerdictProduct.THUMBNAILS.value, VerdictProduct.FACES.value]
    )

    assert {asset: [v.product for v in held] for asset, held in found.items()} == {
        one: ["faces", "thumbnails"],
        other: ["faces"],
    }
    assert await store.standing_verdicts_among([one], [VerdictProduct.PREVIEWS.value]) == {}
    assert await store.standing_verdicts_among([], [VerdictProduct.FACES.value]) == {}
    assert await store.standing_verdicts_among([one], []) == {}


async def test_the_naming_facts_say_what_a_template_can_name_and_skip_unknown_files(
    temp_db: Database, content_store: ContentStore
) -> None:
    store = content_store
    filed = await _read_video(store, "filed")
    loose = await _read_video(store, "loose")
    await store.set_site_code(filed, "QH-0042")
    await temp_db.execute("INSERT INTO sites (id, name) VALUES ('s1', 'Quillhouse')")
    for user_id, name, decided in (("u1", "first_name", 10), ("u2", "later_name", 20)):
        await temp_db.execute(
            "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, 's1', ?, 1)",
            (user_id, name),
        )
        await temp_db.execute(
            "INSERT INTO asset_usernames (asset_id, username_id, decided_at) VALUES (?, ?, ?)",
            (filed, user_id, decided),
        )

    facts = await store.naming_facts([filed, loose, *[new_id() for _ in range(600)]])

    assert set(facts) == {filed, loose}
    assert (facts[filed]["creator"], facts[filed]["site"], facts[filed]["site_code"]) == (
        "first_name",
        "Quillhouse",
        "QH-0042",
    )
    assert (facts[loose]["creator"], facts[loose]["site"]) == (None, None)


async def test_every_file_a_product_gave_up_on_can_be_listed_in_one_go(
    content_store: ContentStore,
) -> None:
    store = content_store
    one = await _read_video(store, "one")
    other = await _read_video(store, "other")
    third = await _read_video(store, "third")
    await store.record_verdict(one, VerdictProduct.FACES, code="no_frame", reason="No frame.")
    await store.record_verdict(third, VerdictProduct.FACES, code="no_frame", reason="No frame.")
    await store.record_verdict(
        other, VerdictProduct.FACES, code="share_away", reason="Away.", transient=True
    )
    await store.record_verdict(
        other, VerdictProduct.THUMBNAILS, code="no_frame", reason="No frame."
    )

    assert await store.verdicted_ids(VerdictProduct.FACES) == {one, third}
    assert await store.verdicted_ids(VerdictProduct.MEANING) == set()


async def test_a_file_a_feature_gave_up_on_is_not_lacking_what_it_cannot_have(
    content_store: ContentStore, temp_db: Database, library_root: LibraryRoot
) -> None:
    store = content_store
    bare = await _read_video(store, "bare")
    given_up = await _read_video(store, "given-up")
    later = await _read_video(store, "later")
    for one in (bare, given_up, later):
        await temp_db.execute(
            "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename, status,"
            " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, 'present', 1, 1)",
            (new_id(), one, library_root.id, f"{one}.mp4", f"{one}.mp4"),
        )
    await store.record_verdict(given_up, VerdictProduct.THUMBNAILS, code="no_frame", reason="x")
    await store.record_verdict(
        later, VerdictProduct.THUMBNAILS, code="share_away", reason="y", transient=True
    )

    pictures = lacks_derivative([DerivativeKind.THUMB])
    assert pictures is not None
    filed = Lack(pictures.condition, pictures.params, product=VerdictProduct.THUMBNAILS.value)
    assert (await store.count_lacking([pictures])).each == (3,), "without a product, all three"
    assert (await store.count_lacking([filed])).each == (2,), "with one, the given-up file is out"
    assert await store.count_lacking([filed], ticked=[True]) == Lacking(each=(2,), files=2)

    video = next(media for media in ALLOWED_MEDIA if media.kind is Kind.VIDEO)
    unread, _ = await store.upsert_asset(digest="unread", media=video, size_bytes=1)
    unreadable, _ = await store.upsert_asset(digest="unreadable", media=video, size_bytes=1)
    await store.upsert_asset(digest="placeless", media=video, size_bytes=1)
    for one in (unread.id, unreadable.id):
        await temp_db.execute(
            "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename, status,"
            " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, 'present', 1, 1)",
            (new_id(), one, library_root.id, f"{one}.mp4", f"{one}.mp4"),
        )
    await store.record_verdict(
        unreadable.id, VerdictProduct.PROBE, code="not_decodable", reason="z"
    )
    assert await store.unread_count() == 1


async def test_what_is_lacking_can_be_counted_over_what_one_user_sees(
    content_store: ContentStore, temp_db: Any, library_root: LibraryRoot
) -> None:
    from sift.kernel.access import Role
    from sift.testing.fixtures import create_user

    store = content_store
    seen = await _read_video(store, "seen")
    hidden = await _read_video(store, "hidden")
    given_up = await _read_video(store, "given-up")
    unseen = await _read_video(store, "unseen")
    for one in (seen, hidden, given_up, unseen):
        await store.add_location(asset_id=one, root_id=library_root.id, rel_path=f"{one}.mp4")
    await store.record_verdict(given_up, VerdictProduct.THUMBNAILS, code="no_frame", reason="x")
    viewer = (await create_user(temp_db, Role.ADMIN)).id
    other = (await create_user(temp_db, Role.GUEST)).id
    await temp_db.execute("DELETE FROM viewer_assets WHERE user_id = ?", (viewer,))
    for asset_id, concealed in ((seen, 0), (hidden, 1), (given_up, 0)):
        await temp_db.execute(
            "INSERT INTO viewer_assets (user_id, asset_id, concealed) VALUES (?, ?, ?)",
            (viewer, asset_id, concealed),
        )
    pictures = lacks_derivative([DerivativeKind.THUMB])
    assert pictures is not None
    filed = Lack(pictures.condition, pictures.params, product=VerdictProduct.THUMBNAILS.value)

    assert await store.count_lacking_visible(viewer, [filed]) == Lacking(each=(1,), files=1)
    assert await store.count_lacking_visible(viewer, [pictures]) == Lacking(each=(2,), files=2)
    assert await store.count_lacking_visible(other, [filed]) == Lacking(each=(0,), files=0)
    assert await store.count_lacking_visible(viewer, []) == Lacking(each=(), files=0)


async def test_an_admins_count_is_the_librarys_less_what_is_concealed_from_them(
    content_store: ContentStore, temp_db: Any, library_root: LibraryRoot
) -> None:
    from sift.kernel.access import Role
    from sift.testing.fixtures import create_user

    store = content_store
    files = [await _read_video(store, name) for name in ("seen", "hidden", "given-up", "unseen")]
    for one in files:
        await store.add_location(asset_id=one, root_id=library_root.id, rel_path=f"{one}.mp4")
    await store.record_verdict(files[2], VerdictProduct.THUMBNAILS, code="no_frame", reason="x")
    admin = (await create_user(temp_db, Role.ADMIN)).id
    await temp_db.execute(
        "UPDATE viewer_assets SET concealed = 1 WHERE user_id = ? AND asset_id = ?",
        (admin, files[1]),
    )
    pictures = lacks_derivative([DerivativeKind.THUMB])
    assert pictures is not None
    filed = Lack(pictures.condition, pictures.params, product=VerdictProduct.THUMBNAILS.value)

    assert await store.count_lacking_visible(admin, [filed], admin=True) == Lacking((2,), 2)
    for lacks in ([filed], [pictures], [filed, pictures]):
        walked = await store.count_lacking_visible(admin, lacks)
        assert await store.count_lacking_visible(admin, lacks, admin=True) == walked


async def test_a_row_the_pass_gave_up_on_stops_costing_every_import_a_whole_read(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    target = place("accepted.mp4", library_root, "clip.mp4")
    proof = checked(target, settings)
    taken = await content_store.ingest(proof, root_id=library_root.id, rel_path="clip.mp4")
    await _make_legacy(content_store, taken.asset.id, await hash_file(proof))
    assert await content_store.legacy_identities_remain()
    assert await content_store.legacy_identity_count() == 1

    await content_store.record_verdict(
        taken.asset.id, VerdictProduct.IDENTITY, code="no_copy", reason="No readable copy."
    )

    assert not await content_store.legacy_identities_remain()
    assert await content_store.legacy_identity_count() == 0
    assert await content_store.legacy_identity_page(10) == []

    await content_store.record_verdict(
        taken.asset.id, VerdictProduct.IDENTITY, code="share_away", reason="Away.", transient=True
    )
    assert await content_store.legacy_identities_remain()

    await content_store.clear_verdicts(VerdictProduct.IDENTITY)
    assert await content_store.legacy_identities_remain()
    assert await content_store.adopt_identity(taken.asset.id, GOLDEN_IDENTITY["accepted.mp4"])
    assert not await content_store.legacy_identities_remain()


async def test_a_copy_goes_once_neither_its_creation_nor_its_last_play_is_since_the_cutoff(
    content_store: ContentStore, settings: Any, temp_db: Database
) -> None:
    video = next(media for media in ALLOWED_MEDIA if media.kind is Kind.VIDEO)
    kept_by_play, _ = await content_store.upsert_asset(digest="played", media=video, size_bytes=1)
    gone, _ = await content_store.upsert_asset(digest="gone", media=video, size_bytes=1)
    swept, _ = await content_store.upsert_asset(digest="swept", media=video, size_bytes=1)
    on_disk = []
    for asset in (kept_by_play, gone, swept):
        copy = await content_store.add_derivative(
            asset.id, DerivativeKind.REMUX, extension="mp4", size_bytes=1000
        )
        on_disk.append(settings.cache_dir / copy.rel_cache_path)
    for path in on_disk[:2]:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
    await temp_db.execute("UPDATE derivatives SET created_at = 100")
    await content_store.copy_played(kept_by_play.id)

    assert await content_store.drop_copies_unplayed_since(100) == (0, 0)
    assert await content_store.drop_copies_unplayed_since(101) == (2, 1000)
    assert on_disk[0].exists() and not on_disk[1].exists()
    assert [d.kind for d in await content_store.derivatives(kept_by_play.id)] == [
        DerivativeKind.REMUX
    ]
    assert await content_store.derivatives(swept.id) == []


async def test_dropping_a_kind_of_derivative_takes_the_files_with_the_rows(
    content_store: ContentStore, settings: Any
) -> None:
    video = next(media for media in ALLOWED_MEDIA if media.kind is Kind.VIDEO)
    asset, _ = await content_store.upsert_asset(digest="repaired", media=video, size_bytes=1)

    kept = await content_store.add_derivative(asset.id, DerivativeKind.THUMB, extension="jpg")
    dropped = await content_store.add_derivative(
        asset.id, DerivativeKind.REMUX, extension="mp4", size_bytes=4096
    )
    swept = await content_store.add_derivative(
        asset.id, DerivativeKind.REMUX, extension="mp4", params={"quality": 1}, size_bytes=2048
    )
    for derivative in (kept, dropped):
        on_disk = settings.cache_dir / derivative.rel_cache_path
        on_disk.parent.mkdir(parents=True, exist_ok=True)
        on_disk.write_bytes(b"x")

    count, freed = await content_store.drop_derivatives(DerivativeKind.REMUX)

    assert count == 2
    assert freed == 4096
    assert not (settings.cache_dir / dropped.rel_cache_path).exists()
    assert (settings.cache_dir / kept.rel_cache_path).exists()
    assert [one.kind for one in await content_store.derivatives(asset.id)] == [DerivativeKind.THUMB]
    assert swept.kind is DerivativeKind.REMUX

    assert await content_store.drop_derivatives(DerivativeKind.SPRITE) == (0, 0)


@pytest.mark.integration
async def test_a_title_is_written_and_a_blank_one_clears_it(
    content_store: Any, library_root: LibraryRoot, settings: Any
) -> None:
    held = await content_store.ingest(
        checked(place("accepted.mp4", library_root, "clip.mp4"), settings),
        root_id=library_root.id,
        rel_path="clip.mp4",
        folder_id=None,
    )

    await content_store.set_title(held.asset.id, "  A Name  ")
    assert (await content_store.get(held.asset.id)).title == "A Name"

    await content_store.set_title(held.asset.id, "   ")
    assert (await content_store.get(held.asset.id)).title is None


@pytest.mark.integration
async def test_a_release_date_is_written_and_a_blank_one_clears_it(
    content_store: Any, library_root: LibraryRoot, settings: Any
) -> None:
    held = await content_store.ingest(
        checked(place("accepted.mp4", library_root, "clip.mp4"), settings),
        root_id=library_root.id,
        rel_path="clip.mp4",
        folder_id=None,
    )

    await content_store.set_release_date(held.asset.id, " 1991-02-02 ")
    assert (await content_store.get(held.asset.id)).release_date == "1991-02-02"

    await content_store.set_release_date(held.asset.id, None)
    assert (await content_store.get(held.asset.id)).release_date is None


@pytest.mark.integration
async def test_an_address_somebody_types_is_cleaned_the_way_a_seeded_one_is(
    content_store: Any, library_root: LibraryRoot, settings: Any
) -> None:
    held = await content_store.ingest(
        checked(place("accepted.mp4", library_root, "clip.mp4"), settings),
        root_id=library_root.id,
        rel_path="clip.mp4",
        folder_id=None,
    )

    await content_store.set_download_url(held.asset.id, "https://example.test/a?utm_source=x")
    typed = (await content_store.get(held.asset.id)).download_url

    await content_store.set_download_url(held.asset.id, None)
    assert (await content_store.get(held.asset.id)).download_url is None

    await content_store.seed_download_url(held.asset.id, "https://example.test/a?utm_source=x")
    assert (await content_store.get(held.asset.id)).download_url == typed


@pytest.mark.integration
async def test_a_seeded_address_never_overwrites_one_that_is_already_there(
    content_store: Any, library_root: LibraryRoot, settings: Any
) -> None:
    held = await content_store.ingest(
        checked(place("accepted.mp4", library_root, "clip.mp4"), settings),
        root_id=library_root.id,
        rel_path="clip.mp4",
        folder_id=None,
    )
    await content_store.set_download_url(held.asset.id, "https://example.test/corrected")

    await content_store.seed_download_url(held.asset.id, "https://example.test/from-the-drop")

    assert (await content_store.get(held.asset.id)).download_url == "https://example.test/corrected"


@pytest.mark.integration
async def test_a_seeded_address_that_cleans_away_to_nothing_writes_nothing(
    content_store: Any, library_root: LibraryRoot, settings: Any
) -> None:
    held = await content_store.ingest(
        checked(place("accepted.mp4", library_root, "clip.mp4"), settings),
        root_id=library_root.id,
        rel_path="clip.mp4",
        folder_id=None,
    )

    await content_store.seed_download_url(held.asset.id, "   ")

    assert (await content_store.get(held.asset.id)).download_url is None


@pytest.mark.integration
async def test_the_rest_of_a_records_words_are_trimmed_and_a_blank_one_clears_it(
    content_store: Any, library_root: LibraryRoot, settings: Any
) -> None:
    held = await content_store.ingest(
        checked(place("accepted.mp4", library_root, "clip.mp4"), settings),
        root_id=library_root.id,
        rel_path="clip.mp4",
        folder_id=None,
    )
    asset_id = held.asset.id

    await content_store.set_details(asset_id, "  What it is about.  ")
    await content_store.set_production_date(asset_id, " 1990-06-01 ")
    await content_store.set_site_code(asset_id, "  SITE-1234  ")
    await content_store.set_music(asset_id, "  Plain Jane - Someone  ")

    record = await content_store.get(asset_id)
    assert record.details == "What it is about."
    assert record.production_date == "1990-06-01"
    assert record.site_code == "SITE-1234"
    assert record.music == "Plain Jane - Someone"

    await content_store.set_details(asset_id, "   ")
    await content_store.set_production_date(asset_id, None)
    await content_store.set_site_code(asset_id, "")
    await content_store.set_music(asset_id, None)

    cleared = await content_store.get(asset_id)
    assert cleared.details is None
    assert cleared.production_date is None
    assert cleared.site_code is None
    assert cleared.music is None


@pytest.mark.integration
async def test_a_song_typed_again_as_it_already_reads_changes_nothing_and_tells_no_screen(
    content_store: Any, library_root: LibraryRoot, settings: Any
) -> None:
    held = await content_store.ingest(
        checked(place("accepted.mp4", library_root, "clip.mp4"), settings),
        root_id=library_root.id,
        rel_path="clip.mp4",
        folder_id=None,
    )
    first = await content_store.set_music(held.asset.id, "Plain Jane - Someone")
    bus = ChangeBus()
    changes.listens(bus)
    try:
        watching = bus.subscribe("admin")
        again = await content_store.set_music(held.asset.id, "  Plain Jane - Someone ")
        told = watching.take(as_admin=True)
    finally:
        changes.listens(None)

    assert first.changed and not again.changed
    assert (again.before, again.after) == (first.after, first.after)
    assert not told


@pytest.mark.integration
async def test_a_files_links_are_a_whole_set_and_replacing_them_takes_the_rest_away(
    content_store: Any, library_root: LibraryRoot, settings: Any
) -> None:
    held = await content_store.ingest(
        checked(place("accepted.mp4", library_root, "clip.mp4"), settings),
        root_id=library_root.id,
        rel_path="clip.mp4",
        folder_id=None,
    )
    asset_id = held.asset.id

    await content_store.set_links(
        asset_id, ["https://example.test/one", "https://example.test/two"]
    )
    assert await content_store.links_of(asset_id) == [
        "https://example.test/one",
        "https://example.test/two",
    ]

    await content_store.set_links(asset_id, ["https://example.test/two"])
    assert await content_store.links_of(asset_id) == ["https://example.test/two"]

    await content_store.set_links(asset_id, [])
    assert await content_store.links_of(asset_id) == []


@pytest.mark.integration
async def test_a_link_is_cleaned_the_way_the_download_address_is_and_not_kept_twice(
    content_store: Any, library_root: LibraryRoot, settings: Any
) -> None:
    held = await content_store.ingest(
        checked(place("accepted.mp4", library_root, "clip.mp4"), settings),
        root_id=library_root.id,
        rel_path="clip.mp4",
        folder_id=None,
    )

    await content_store.set_links(
        held.asset.id,
        [
            "https://example.test/a?utm_source=x",
            "https://example.test/a?utm_source=y",
            "   ",
        ],
    )

    assert await content_store.links_of(held.asset.id) == ["https://example.test/a"]


@pytest.mark.integration
async def test_a_file_nothing_has_been_said_about_has_no_links(
    content_store: Any, library_root: LibraryRoot, settings: Any
) -> None:
    held = await content_store.ingest(
        checked(place("accepted.mp4", library_root, "clip.mp4"), settings),
        root_id=library_root.id,
        rel_path="clip.mp4",
        folder_id=None,
    )

    assert await content_store.links_of(held.asset.id) == []


@pytest.mark.integration
async def test_a_track_from_a_download_is_seeded_once_and_never_over_a_correction(
    content_store: Any, library_root: LibraryRoot, settings: Any
) -> None:
    held = await content_store.ingest(
        checked(place("accepted.mp4", library_root, "clip.mp4"), settings),
        root_id=library_root.id,
        rel_path="clip.mp4",
        folder_id=None,
    )
    asset_id = held.asset.id

    await content_store.seed_music(asset_id, "  Plain Jane - Someone  ")
    assert (await content_store.get(asset_id)).music == "Plain Jane - Someone"

    await content_store.seed_music(asset_id, "Something Else")
    assert (await content_store.get(asset_id)).music == "Plain Jane - Someone"


async def _songs_named(content_store: Any) -> list[Any]:
    return list(
        await content_store._db.fetch_all(
            "SELECT d.actor_kind, d.actor_id, d.object_kind, d.object_id, d.object_name,"
            " d.payload, s.kind, s.subject_id, s.name"
            " FROM workbench_decisions d JOIN workbench_decision_subjects s ON s.decision_id = d.id"
            " WHERE d.verb = 'song_named' ORDER BY d.id"
        )
    )


@pytest.mark.integration
async def test_a_song_named_from_a_page_is_an_act_the_record_says_once(
    content_store: Any, library_root: LibraryRoot, settings: Any
) -> None:
    from sift.kernel.ledger import Object

    held = await content_store.ingest(
        checked(place("accepted.mp4", library_root, "clip.mp4"), settings),
        root_id=library_root.id,
        rel_path="clip.mp4",
        folder_id=None,
    )
    asset_id = held.asset.id
    site = Object(kind="site", id="s-page", name="Another Studio")

    assert await content_store.seed_music(asset_id, "  Plain Jane - Someone  ", page=site)
    assert not await content_store.seed_music(asset_id, "Something Else", page=site)

    (event,) = await _songs_named(content_store)
    assert (event["actor_kind"], event["actor_id"]) == ("sift", "download")
    assert (event["object_kind"], event["object_id"], event["object_name"]) == (
        "site",
        "s-page",
        "Another Studio",
    )
    said = json.loads(event["payload"])
    song_id = said.pop("song_id")
    assert said == {"song": "Plain Jane - Someone"}
    carried = await content_store._db.fetch_one(
        "SELECT song_id, source FROM song_files WHERE asset_id = ?", (asset_id,)
    )
    assert carried is not None and (carried["song_id"], carried["source"]) == (song_id, "site")
    assert (event["kind"], event["subject_id"], event["name"]) == ("asset", asset_id, "clip.mp4")
    assert (event["kind"], event["subject_id"]) == ("asset", asset_id)
    assert event["name"] == "clip.mp4", "the file's name at the moment, not an unnamed file"


@pytest.mark.integration
async def test_a_typed_song_is_neither_overwritten_nor_claimed_by_a_page(
    content_store: Any, library_root: LibraryRoot, settings: Any
) -> None:
    held = await content_store.ingest(
        checked(place("accepted.mp4", library_root, "clip.mp4"), settings),
        root_id=library_root.id,
        rel_path="clip.mp4",
        folder_id=None,
    )
    await content_store.set_music(held.asset.id, "Someone Else")

    assert not await content_store.seed_music(held.asset.id, "Something Else")
    assert (await content_store.get(held.asset.id)).music == "Someone Else"
    assert await _songs_named(content_store) == []


@pytest.mark.integration
async def test_a_download_that_says_nothing_about_a_track_writes_nothing(
    content_store: Any, library_root: LibraryRoot, settings: Any
) -> None:
    held = await content_store.ingest(
        checked(place("accepted.mp4", library_root, "clip.mp4"), settings),
        root_id=library_root.id,
        rel_path="clip.mp4",
        folder_id=None,
    )

    await content_store.seed_music(held.asset.id, "   ")

    assert (await content_store.get(held.asset.id)).music is None


@pytest.mark.integration
async def test_every_song_of_a_name_is_found_by_it_and_none_by_a_blank_one(
    content_store: Any, library_root: LibraryRoot, settings: Any
) -> None:
    held = await content_store.ingest(
        checked(place("accepted.mp4", library_root, "clip.mp4"), settings),
        root_id=library_root.id,
        rel_path="clip.mp4",
        folder_id=None,
    )
    await content_store.set_music(held.asset.id, "Plain Jane - Someone")
    (song,) = await content_store.songs_called("  Plain Jane - Someone ")
    assert song
    assert await content_store.songs_called("Another Song - Someone") == []
    assert await content_store.songs_called("  ") == []
    assert await content_store.songs_called(None) == []
