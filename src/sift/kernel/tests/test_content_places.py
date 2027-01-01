# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import itertools
import os
import shutil
import zipfile
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.content import (
    identity_arrivals,
    identity_places,
    identity_store,
)
from sift.kernel.content import identity_local_copies as local_copies
from sift.kernel.content.hashing import (
    hash_file,
)
from sift.kernel.content.identity import (
    ContentStore,
    DerivativeKind,
    FolderMedia,
    VerdictProduct,
)
from sift.kernel.db import Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.ids import new_id
from sift.kernel.ingress import (
    ALLOWED_MEDIA,
    CLASSIFIER_VERSION,
)
from sift.kernel.tests.content_helpers import (
    FIXTURES,
    GOLDEN,
    checked,
    corpus_survives,  # noqa: F401
    place,
)
from sift.testing.fixtures import LibraryRoot
from sift.testing.tools import POSIX_ONLY, WINDOWS_ONLY, junction


@pytest.mark.integration
async def test_a_location_resolves_to_the_file_it_describes(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    target = place("accepted.mp4", library_root, "clips/holiday.mp4")
    result = await content_store.ingest(
        checked(target, settings), root_id=library_root.id, rel_path="clips/holiday.mp4"
    )

    resolved = await content_store.path_of(result.location)

    assert resolved == target
    assert resolved.read_bytes() == (FIXTURES / "accepted.mp4").read_bytes()


@pytest.mark.integration
@POSIX_ONLY
async def test_path_of_returns_the_symlink_followed_path(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    real_dir = library_root.path / "real"
    real_dir.mkdir()
    shutil.copy(FIXTURES / "accepted.mp4", real_dir / "clip.mp4")
    (library_root.path / "via_link").symlink_to(real_dir)

    through_link = library_root.path / "via_link" / "clip.mp4"
    result = await content_store.ingest(
        checked(through_link, settings), root_id=library_root.id, rel_path="via_link/clip.mp4"
    )

    resolved = await content_store.path_of(result.location)

    assert resolved == (real_dir / "clip.mp4").resolve()
    assert "via_link" not in str(resolved)


@pytest.mark.regression
async def test_a_path_written_before_the_guard_existed_is_still_refused(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    target = place("accepted.mp4", library_root, "clip.mp4")
    proof = checked(target, settings)
    asset, _ = await content_store.upsert_asset(
        digest=GOLDEN["accepted.mp4"], media=proof.media, size_bytes=proof.size
    )

    location_id = new_id()
    await temp_db.execute(
        "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename, "
        "first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (location_id, asset.id, library_root.id, "../../../etc/passwd", "passwd", 1, 1),
    )

    smuggled = await content_store.location_at(library_root.id, "../../../etc/passwd")
    assert smuggled is not None

    with pytest.raises(ValueError, match="plain path"):
        await content_store.path_of(smuggled)


@pytest.mark.integration
@POSIX_ONLY
async def test_a_symlink_that_leaves_its_root_is_refused(
    temp_db: Database,
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Any,
    tmp_path: Path,
) -> None:
    secret = tmp_path / "outside" / "secret.txt"
    secret.parent.mkdir(parents=True)
    secret.write_bytes(b"not yours to serve")

    link = library_root.path / "sneaky.mp4"
    link.symlink_to(secret)

    target = place("accepted.mp4", library_root, "clip.mp4")
    proof = checked(target, settings)
    asset, _ = await content_store.upsert_asset(
        digest=GOLDEN["accepted.mp4"], media=proof.media, size_bytes=proof.size
    )
    await temp_db.execute(
        "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename, "
        "first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (new_id(), asset.id, library_root.id, "sneaky.mp4", "sneaky.mp4", 1, 1),
    )
    smuggled = await content_store.location_at(library_root.id, "sneaky.mp4")
    assert smuggled is not None

    with pytest.raises(ValueError, match="outside its library root"):
        await content_store.path_of(smuggled)


@WINDOWS_ONLY
async def test_a_junction_that_leaves_its_root_is_refused(
    temp_db: Database,
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Any,
    tmp_path: Path,
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir(parents=True, exist_ok=True)
    (outside / "secret.txt").write_bytes(b"not yours to serve")
    junction(library_root.path / "sneaky", outside)

    target = place("accepted.mp4", library_root, "clip.mp4")
    proof = checked(target, settings)
    asset, _ = await content_store.upsert_asset(
        digest=GOLDEN["accepted.mp4"], media=proof.media, size_bytes=proof.size
    )
    await temp_db.execute(
        "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename, "
        "first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (new_id(), asset.id, library_root.id, "sneaky/secret.txt", "secret.txt", 1, 1),
    )
    smuggled = await content_store.location_at(library_root.id, "sneaky/secret.txt")
    assert smuggled is not None

    with pytest.raises(ValueError, match="outside its library root"):
        await content_store.path_of(smuggled)


async def test_a_location_whose_root_is_gone_says_so(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    target = place("accepted.mp4", library_root, "clip.mp4")
    result = await content_store.ingest(
        checked(target, settings), root_id=library_root.id, rel_path="clip.mp4"
    )
    orphan = replace(result.location, root_id=new_id())

    with pytest.raises(LookupError, match="no longer exists"):
        await content_store.path_of(orphan)


async def test_the_probe_fills_in_what_a_file_turned_out_to_be(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    target = place("accepted.mp4", library_root, "clip.mp4")
    result = await content_store.ingest(
        checked(target, settings), root_id=library_root.id, rel_path="clip.mp4"
    )
    assert result.asset.probed_at is None

    probed = await content_store.record_probe(
        result.asset.id,
        width=1920,
        height=1080,
        duration_ms=12_500,
        container="mp4",
        vcodec="h264",
        acodec="aac",
        color_transfer="smpte2084",
        phash="1e18fe18fe0681ab",
        videohash="1e18fe18fe0681ab" * 30,
    )

    assert probed is not None
    assert probed.color_transfer == "smpte2084"
    assert (probed.width, probed.height) == (1920, 1080)
    assert probed.duration_ms == 12_500
    assert (probed.container, probed.vcodec, probed.acodec) == ("mp4", "h264", "aac")
    assert probed.probed_at is not None
    stored = await content_store.get(result.asset.id)
    assert stored == probed
    assert probed.is_hdr is True
    assert replace(probed, color_transfer="SMPTE2084").is_hdr is True, "the probe's case varies"
    assert replace(probed, color_transfer="arib-std-b67").is_hdr is True
    assert replace(probed, color_transfer="bt709").is_hdr is False
    assert replace(probed, color_transfer=None).is_hdr is False


async def test_the_probe_does_not_re_derive_what_the_gate_already_decided(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    target = place("accepted.mp4", library_root, "clip.mp4")
    result = await content_store.ingest(
        checked(target, settings), root_id=library_root.id, rel_path="clip.mp4"
    )

    probed = await content_store.record_probe(result.asset.id, width=64, height=64)

    assert probed is not None
    assert probed.media_type == result.asset.media_type
    assert probed.size_bytes == result.asset.size_bytes
    assert probed.original_filename == result.asset.original_filename
    assert probed.identity == result.asset.identity


async def test_a_re_probe_writes_what_it_found_and_not_what_it_did_not(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    target = place("accepted.mp4", library_root, "clip.mp4")
    result = await content_store.ingest(
        checked(target, settings), root_id=library_root.id, rel_path="clip.mp4"
    )
    await content_store.record_probe(result.asset.id, acodec="aac", width=1920)

    probed = await content_store.record_probe(result.asset.id, acodec=None, width=640)

    assert probed is not None
    assert probed.acodec is None
    assert probed.width == 640


async def test_the_probe_leaves_the_gates_mime_alone_unless_it_disagrees(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    target = place("accepted.mp4", library_root, "clip.mp4")
    result = await content_store.ingest(
        checked(target, settings), root_id=library_root.id, rel_path="clip.mp4"
    )
    assert result.asset.mime == "video/mp4"

    kept = await content_store.record_probe(result.asset.id, width=64)
    assert kept is not None
    assert kept.mime == "video/mp4"

    corrected = await content_store.record_probe(result.asset.id, mime="video/quicktime")
    assert corrected is not None
    assert corrected.mime == "video/quicktime"


async def test_probing_an_asset_that_is_gone_is_not_an_error(content_store: ContentStore) -> None:
    assert await content_store.record_probe(new_id(), width=64) is None


async def test_existing_ids_answers_which_of_a_list_are_still_in_the_library(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    ingested = await content_store.ingest(
        checked(place("accepted.mp4", library_root, "clip.mp4"), settings),
        root_id=library_root.id,
        rel_path="clip.mp4",
    )
    here = ingested.asset.id

    alive = await content_store.existing_ids([here, "01HX0000000000000000000ZZZ"])

    assert alive == {here}


async def test_existing_ids_asks_nothing_about_an_empty_list(content_store: ContentStore) -> None:
    assert await content_store.existing_ids([]) == set()


async def test_a_page_question_about_no_files_asks_nothing(content_store: ContentStore) -> None:
    assert await content_store.verdicted_among(VerdictProduct.THUMBNAILS, []) == set()
    assert await content_store.lacking_derivative(DerivativeKind.THUMB, []) == set()
    assert await content_store.unfingerprinted_among([]) == set()


async def test_existing_ids_answers_a_long_list_in_one_statement(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    ingested = await content_store.ingest(
        checked(place("accepted.mp4", library_root, "clip.mp4"), settings),
        root_id=library_root.id,
        rel_path="clip.mp4",
    )
    gone = [f"01HX{index:022d}" for index in range(2000)]

    alive = await content_store.existing_ids([*gone, ingested.asset.id])

    assert alive == {ingested.asset.id}


def _gallery(root: LibraryRoot, rel_path: str, members: dict[str, bytes]) -> Path:
    target = root.path / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w") as writing:
        for name, body in members.items():
            writing.writestr(name, body)
    return target


async def _picture_in_an_archive(
    store: ContentStore, root: LibraryRoot, settings: Any, tmp_path: Path
) -> tuple[str, Any]:
    picture = (FIXTURES / "accepted.jpg").read_bytes()
    _gallery(root, "galleries/shoot.zip", {"001.jpg": picture})
    scratch = tmp_path / "scratch" / "001.jpg"
    scratch.parent.mkdir(parents=True, exist_ok=True)
    scratch.write_bytes(picture)
    ingested = await store.ingest(
        checked(scratch, settings),
        root_id=root.id,
        rel_path="galleries/shoot.zip/001.jpg",
        archive_rel_path="galleries/shoot.zip",
        member_path="001.jpg",
    )
    return ingested.asset.id, ingested.location


async def test_a_picture_inside_an_archive_is_written_out_the_first_time_it_is_read(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any, tmp_path: Path
) -> None:
    asset_id, location = await _picture_in_an_archive(
        content_store, library_root, settings, tmp_path
    )

    produced = await content_store.path_of(location)

    assert produced.read_bytes() == (FIXTURES / "accepted.jpg").read_bytes()
    assert produced.is_relative_to(settings.cache_dir)
    assert asset_id in str(produced), "filed under the asset's id, so a copy cannot be stale"
    assert sorted(path.name for path in (library_root.path / "galleries").iterdir()) == [
        "shoot.zip"
    ], "something was unpacked next to the archive"


async def test_reading_the_same_picture_again_opens_the_copy_rather_than_the_archive(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any, tmp_path: Path
) -> None:
    _, location = await _picture_in_an_archive(content_store, library_root, settings, tmp_path)
    first = await content_store.path_of(location)
    (library_root.path / "galleries" / "shoot.zip").unlink()

    again = await content_store.path_of(location)

    assert again == first
    assert again.read_bytes() == (FIXTURES / "accepted.jpg").read_bytes()


async def test_an_ordinary_file_is_not_taken_through_the_archive_path(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    target = place("accepted.jpg", library_root, "pictures/one.jpg")
    ingested = await content_store.ingest(
        checked(target, settings), root_id=library_root.id, rel_path="pictures/one.jpg"
    )

    assert await content_store.path_of(ingested.location) == target
    assert not (settings.cache_dir / ContentStore.ARCHIVE_CACHE).exists()


def test_the_archive_cache_drops_what_has_not_been_read_and_keeps_what_has(
    tmp_path: Path,
) -> None:
    cache = tmp_path / "archives"
    for name, when, size in (("old", 1_600_000_000, 400), ("new", 1_700_000_000, 300)):
        member = cache / name / "001.jpg"
        member.parent.mkdir(parents=True)
        member.write_bytes(b"x" * size)
        os.utime(member, (when, when))
    wanted = cache / "wanted" / "001.jpg"
    wanted.parent.mkdir(parents=True)
    wanted.write_bytes(b"x" * 400)
    os.utime(wanted, (1_500_000_000, 1_500_000_000))

    local_copies._drop(cache, local_copies._cached(cache), 800, wanted)

    assert wanted.is_file(), "the cap deleted the picture it was called to make room for"
    assert not (cache / "old").exists(), "the oldest was kept and its empty directory with it"
    assert (cache / "new" / "001.jpg").is_file()


def test_a_cache_over_budget_with_nothing_it_may_drop_is_left_over_budget(tmp_path: Path) -> None:
    cache = tmp_path / "archives"
    wanted = cache / "one" / "001.jpg"
    wanted.parent.mkdir(parents=True)
    wanted.write_bytes(b"x" * 400)

    local_copies._drop(cache, local_copies._cached(cache), 100, wanted)

    assert wanted.is_file()


def test_a_cache_already_inside_its_budget_is_left_alone(tmp_path: Path) -> None:
    cache = tmp_path / "archives"
    member = cache / "one" / "001.jpg"
    member.parent.mkdir(parents=True)
    member.write_bytes(b"x" * 10)

    local_copies._drop(cache, local_copies._cached(cache), 1_000, cache / "nothing")

    assert member.is_file()


async def test_the_stills_among_a_list_come_back_in_the_order_they_were_asked_for(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    picture = await content_store.ingest(
        checked(place("accepted.jpg", library_root, "shoot/2.jpg"), settings),
        root_id=library_root.id,
        rel_path="shoot/2.jpg",
    )
    animation = await content_store.ingest(
        checked(place("accepted.gif", library_root, "shoot/1.gif"), settings),
        root_id=library_root.id,
        rel_path="shoot/1.gif",
    )
    video = await content_store.ingest(
        checked(place("accepted.mp4", library_root, "shoot/3.mp4"), settings),
        root_id=library_root.id,
        rel_path="shoot/3.mp4",
    )

    asked = [picture.asset.id, video.asset.id, animation.asset.id]
    assert await content_store.stills_among(asked) == [picture.asset.id, animation.asset.id]
    assert await content_store.stills_among([]) == [], "an empty list asks the database nothing"


async def test_a_folder_reports_its_pictures_in_name_order_and_counts_what_moves(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    folder_id = new_id()
    await temp_db.execute(
        "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, NULL, ?, ?)",
        (folder_id, library_root.id, "shoot", "shoot"),
    )
    second = await content_store.ingest(
        checked(place("accepted.jpg", library_root, "shoot/b.jpg"), settings),
        root_id=library_root.id,
        rel_path="shoot/b.jpg",
        folder_id=folder_id,
    )
    first = await content_store.ingest(
        checked(place("accepted.gif", library_root, "shoot/a.gif"), settings),
        root_id=library_root.id,
        rel_path="shoot/a.gif",
        folder_id=folder_id,
    )
    await content_store.ingest(
        checked(place("accepted.mp4", library_root, "shoot/c.mp4"), settings),
        root_id=library_root.id,
        rel_path="shoot/c.mp4",
        folder_id=folder_id,
    )

    held = await content_store.folder_media(folder_id)

    assert held.still_ids == [first.asset.id, second.asset.id]
    assert held.moving == 1
    assert await content_store.folder_media(new_id()) == FolderMedia(still_ids=[], moving=0)


async def test_a_folder_holds_only_its_own_files_that_are_there(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    folder_id = new_id()
    await temp_db.execute(
        "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, NULL, ?, ?)",
        (folder_id, library_root.id, "shoot", "shoot"),
    )
    own = await content_store.ingest(
        checked(place("accepted.jpg", library_root, "shoot/a.jpg"), settings),
        root_id=library_root.id,
        rel_path="shoot/a.jpg",
        folder_id=folder_id,
    )
    await content_store.ingest(
        checked(place("accepted.png", library_root, "shoot/member.png"), settings),
        root_id=library_root.id,
        rel_path="shoot/gallery.zip/member.png",
        folder_id=folder_id,
        archive_rel_path="shoot/gallery.zip",
        member_path="member.png",
    )
    gone = await content_store.ingest(
        checked(place("accepted.mp4", library_root, "shoot/c.mp4"), settings),
        root_id=library_root.id,
        rel_path="shoot/c.mp4",
        folder_id=folder_id,
    )
    assert await content_store.mark_missing(gone.location.id)

    held = await content_store.folder_media(folder_id)

    assert held == FolderMedia(still_ids=[own.asset.id], moving=0)


async def test_two_copies_of_one_file_in_a_folder_count_once(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    folder_id = new_id()
    await temp_db.execute(
        "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, NULL, ?, ?)",
        (folder_id, library_root.id, "shoot", "shoot"),
    )
    placed = {}
    for name in ("a.jpg", "b.jpg", "c.mp4", "d.mp4"):
        source = "accepted.jpg" if name.endswith(".jpg") else "accepted.mp4"
        placed[name] = await content_store.ingest(
            checked(place(source, library_root, f"shoot/{name}"), settings),
            root_id=library_root.id,
            rel_path=f"shoot/{name}",
            folder_id=folder_id,
        )
    assert placed["a.jpg"].asset.id == placed["b.jpg"].asset.id

    held = await content_store.folder_media(folder_id)

    assert held == FolderMedia(still_ids=[placed["a.jpg"].asset.id], moving=1)


@pytest.mark.integration
async def test_many_copies_are_marked_missing_in_one_write_and_one_already_missing_is_not_counted(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any, temp_db: Database
) -> None:
    taken = [
        await content_store.ingest(
            checked(place(name, library_root, f"moved/{name}"), settings),
            root_id=library_root.id,
            rel_path=f"moved/{name}",
        )
        for name in ("accepted.jpg", "accepted.png", "accepted.mp4")
    ]
    ids = [one.location.id for one in taken]
    assert await content_store.mark_missing(ids[0])
    writes: list[str] = []
    write = content_store._write_moving_files

    async def counted(sql: str, params: tuple[Any, ...], **kwargs: Any) -> Any:
        writes.append(sql)
        return await write(sql, params, **kwargs)

    content_store._write_moving_files = counted  # type: ignore[method-assign]

    assert await content_store.mark_many_missing([*ids, ids[1]]) == 2
    assert len(writes) == 1
    rows = await temp_db.fetch_all(
        "SELECT status FROM asset_locations WHERE root_id = ?", (library_root.id,)
    )
    assert [row["status"] for row in rows] == ["missing"] * 3


@pytest.mark.integration
async def test_only_a_copy_the_disk_no_longer_holds_is_marked_gone(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    clip, again, photo = await _two_files(content_store, library_root, settings)
    (library_root.path / "copy.mp4").unlink()
    copies = [one.location for one in (clip, again, photo)]

    assert await content_store.mark_gone(copies) == 1

    status = {one.id: one.status for one in await content_store.every_location()}
    assert [status[one.id] for one in copies] == ["present", "missing", "present"]
    assert await content_store.mark_gone(copies) == 0, "one already missing is not counted again"


@pytest.mark.integration
async def test_a_copy_given_a_new_place_since_it_was_looked_for_is_not_marked_gone(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    _clip, _again, photo = await _two_files(content_store, library_root, settings)
    (library_root.path / "photo.jpg").rename(library_root.path / "moved.jpg")
    await content_store.relocate(
        photo.location.id, root_id=library_root.id, rel_path="moved.jpg", folder_id=None
    )

    assert await content_store.mark_gone([photo.location]) == 0

    (now,) = await content_store.locations(photo.asset.id)
    assert (now.rel_path, now.status) == ("moved.jpg", "present")


@pytest.mark.integration
async def test_a_delete_tells_its_pacer_how_many_files_it_forgot_not_how_many_copies(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    told: list[int | None] = []

    class Told(PagePacer):
        def held(self, held_ms: float, *, carried: int | None = None) -> None:
            told.append(carried)

    taken = await _two_files(content_store, library_root, settings)
    pacer = Told(8, most=8)

    ended = await content_store.forget_locations([one.location.id for one in taken], pacer=pacer)

    assert set(ended) == {one.asset.id for one in taken}
    assert told == [2]


@pytest.mark.integration
async def test_a_file_taken_in_now_is_stamped_with_the_classifier_that_typed_it(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any, temp_db: Database
) -> None:
    store = content_store
    current = await store.ingest(
        checked(place("accepted.png", library_root, "holiday.png"), settings),
        root_id=library_root.id,
        rel_path="holiday.png",
    )
    older = await store.ingest(
        checked(place("accepted.jpg", library_root, "motion.avif"), settings),
        root_id=library_root.id,
        rel_path="motion.avif",
    )
    assert current.asset.classified_version == CLASSIFIER_VERSION
    await temp_db.execute(
        "UPDATE assets SET classified_version = ? WHERE id = ?",
        (CLASSIFIER_VERSION - 1, older.asset.id),
    )

    assert await store.unclassified(10) == [older.asset.id]


@pytest.mark.integration
async def test_correcting_what_a_file_IS_leaves_everything_else_it_knows_alone(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any, temp_db: Database
) -> None:
    store = content_store
    ingested = await store.ingest(
        checked(place("accepted.jpg", library_root, "motion.avif"), settings),
        root_id=library_root.id,
        rel_path="motion.avif",
    )
    await store.record_probe(ingested.asset.id, width=1440, height=1800, phash="abcdef01")
    await temp_db.execute(
        "UPDATE assets SET classified_version = 0 WHERE id = ?", (ingested.asset.id,)
    )
    sequence = next(media for media in ALLOWED_MEDIA if media.name == "avif-sequence")

    await store.reclassify(ingested.asset.id, sequence)

    after = await store.get(ingested.asset.id)
    assert after is not None
    assert (after.media_type, after.mime) == ("gif", "image/avif")
    assert after.classified_version == CLASSIFIER_VERSION
    assert (after.width, after.height) == (1440, 1800), "correcting the type blanked the shape"
    assert after.phash == "abcdef01", "correcting the type blanked the fingerprint"
    row = await temp_db.fetch_one("SELECT container FROM assets WHERE id = ?", (ingested.asset.id,))
    assert row is not None and row["container"] == "avif-sequence"


@pytest.mark.integration
async def test_a_file_the_classifier_now_refuses_is_stamped_and_nothing_else(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any, temp_db: Database
) -> None:
    store = content_store
    ingested = await store.ingest(
        checked(place("accepted.jpg", library_root, "holiday.heic"), settings),
        root_id=library_root.id,
        rel_path="holiday.heic",
    )
    await temp_db.execute(
        "UPDATE assets SET mime = 'image/heic', classified_version = 0 WHERE id = ?",
        (ingested.asset.id,),
    )

    await store.reclassify(ingested.asset.id, None)

    after = await store.get(ingested.asset.id)
    assert after is not None
    assert (after.media_type, after.mime) == ("image", "image/heic")
    assert await store.unclassified(10) == []


async def test_reading_a_file_is_announced_the_way_an_arrival_is(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    heard: list[object] = []

    def hear(*gone: object) -> None:
        heard.append(gone)

    for module in (identity_arrivals, identity_places, identity_store):
        monkeypatch.setattr(module, "announce_arrival", hear)
    place("accepted.mp4", library_root, "clips/read-me.mp4")
    taken = await content_store.ingest(
        checked(library_root.path / "clips/read-me.mp4", settings),
        root_id=library_root.id,
        rel_path="clips/read-me.mp4",
    )
    heard.clear()

    await content_store.record_probe(taken.asset.id, width=64, height=48, duration_ms=1000)

    assert len(heard) == 1
    assert await content_store.record_probe("no-such-asset", width=1) is None
    assert len(heard) == 1, "a probe of nothing is not news"


async def test_the_counters_answer_over_a_real_library(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    place("accepted.mp4", library_root, "clips/holiday.mp4")
    one = await content_store.ingest(
        checked(library_root.path / "clips/holiday.mp4", settings),
        root_id=library_root.id,
        rel_path="clips/holiday.mp4",
    )

    assert await content_store.asset_count() == 1
    assert await content_store.unread_count() == 1

    await content_store.record_probe(one.asset.id, width=64, height=48, duration_ms=1000)
    assert await content_store.unread_count() == 0


async def test_hashing_a_file_takes_its_storage_lane(
    tmp_path: Path, settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from contextlib import asynccontextmanager

    from sift.kernel import lanes

    asked: list[Path] = []

    @asynccontextmanager
    async def counting(path: Path) -> AsyncIterator[None]:
        asked.append(path)
        yield

    monkeypatch.setattr(lanes, "reading", counting)
    target = tmp_path / "accepted.jpg"
    shutil.copy(FIXTURES / "accepted.jpg", target)

    await hash_file(checked(target, settings))

    assert asked == [target]


async def _two_files(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> tuple[Any, Any, Any]:
    clip = await content_store.ingest(
        checked(place("accepted.mp4", library_root, "clips/Holiday.mp4"), settings),
        root_id=library_root.id,
        rel_path="clips/Holiday.mp4",
    )
    again = await content_store.ingest(
        checked(place("accepted.mp4", library_root, "copy.mp4"), settings),
        root_id=library_root.id,
        rel_path="copy.mp4",
    )
    photo = await content_store.ingest(
        checked(place("accepted.jpg", library_root, "photo.jpg"), settings),
        root_id=library_root.id,
        rel_path="photo.jpg",
    )
    assert again.asset.id == clip.asset.id
    return clip, again, photo


@pytest.mark.integration
async def test_every_location_is_every_place_every_file_sits_grouped_by_file(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    clip, again, photo = await _two_files(content_store, library_root, settings)

    every = await content_store.every_location()

    groups = [len(list(group)) for _, group in itertools.groupby(every, lambda one: one.asset_id)]
    assert sorted(groups) == [1, 2], "each file's places together"
    assert {one.id for one in every} == {clip.location.id, again.location.id, photo.location.id}
    assert [one.asset_id for one in every] == sorted(one.asset_id for one in every)


@pytest.mark.integration
async def test_the_carriers_of_an_identity_are_found_by_hash_and_by_place_in_any_case(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    clip, _again, photo = await _two_files(content_store, library_root, settings)
    await temp_db.execute(
        "UPDATE assets SET oshash = 'abcdef0123456789', video_phash = 'feedface' WHERE id = ?",
        (clip.asset.id,),
    )

    assert await content_store.carriers_of() == []
    found = await content_store.carriers_of(
        oshashes=["ABCDEF0123456789", "0000000000000000"],
        phashes=["FEEDFACE"],
        places=[(library_root.id, "PHOTO.JPG"), (library_root.id, "nowhere.jpg")],
    )

    assert sorted((one.kind, one.key, one.rel_path, one.asset_id) for one in found) == [
        ("oshash", "abcdef0123456789", None, clip.asset.id),
        ("phash", "feedface", None, clip.asset.id),
        ("place", None, "photo.jpg", photo.asset.id),
    ]


@pytest.mark.integration
async def test_every_fingerprint_is_every_file_with_either_hash_and_no_other(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    clip, _again, photo = await _two_files(content_store, library_root, settings)
    await temp_db.execute("UPDATE assets SET oshash = NULL, video_phash = NULL")
    await temp_db.execute(
        "UPDATE assets SET video_phash = 'feedface' WHERE id = ?", (clip.asset.id,)
    )

    assert await content_store.every_fingerprint() == [(clip.asset.id, None, "feedface")]
    assert photo.asset.id not in {one for one, _, _ in await content_store.every_fingerprint()}


@pytest.mark.integration
async def test_a_file_its_own_bytes_refute_goes_back_below_the_classifier_line(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    _clip, _again, photo = await _two_files(content_store, library_root, settings)

    await content_store.send_to_classifier(photo.asset.id)

    row = await temp_db.fetch_one(
        "SELECT classified_version FROM assets WHERE id = ?", (photo.asset.id,)
    )
    assert row is not None and row["classified_version"] == 0
    assert row["classified_version"] < CLASSIFIER_VERSION


@pytest.mark.integration
async def test_the_moment_a_tiles_still_was_cut_at_is_kept_on_the_file(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    clip, _again, _photo = await _two_files(content_store, library_root, settings)

    await content_store.record_still_moment(clip.asset.id, 4_250)

    record = await content_store.get(clip.asset.id)
    assert record is not None and record.still_at_ms == 4_250


def test_a_cached_copy_is_named_for_its_asset_without_pathlib_arithmetic(tmp_path: Path) -> None:
    directory = tmp_path / "cache" / "archives"
    held = [(0.0, 1, directory / f"asset-{n}" / "deep" / "copy.bin") for n in range(5)]
    from sift.kernel.content.identity_local_copies import _assets_of

    assert _assets_of(directory, held) == frozenset(f"asset-{n}" for n in range(5))
    assert _assets_of(directory, held) == frozenset(
        path.relative_to(directory).parts[0] for _, _, path in held
    )
