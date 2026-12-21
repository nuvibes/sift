# SPDX-License-Identifier: AGPL-3.0-or-later
"""Removing extra copies by themselves, against a real library, real files and the real remover.

Every file here is under `tmp_path`; what a test asserts about the disk is the disk itself."""

from __future__ import annotations

import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.access import Effect, ObjectType, Repository, Role, Viewer
from sift.kernel.content import ContentStore, LibraryStore
from sift.kernel.db import Connection, Database
from sift.kernel.library_write import LibraryWriteRefused
from sift.slices.dedup import copies_reads
from sift.slices.dedup.copies_pass import REMOVED_QUEUE, ExtraCopies, Tally
from sift.slices.dedup.copies_undo import CopiesRemoved
from sift.slices.dedup.service import RECLAIM_QUEUE
from sift.slices.dedup.tests.conftest import Library
from sift.testing.fixtures import create_user
from sift.wiring.file_actions import _RemovalSeam

pytestmark = pytest.mark.unit


@dataclass
class Receipts:
    """The recorder, keeping each receipt's queue, title and payload."""

    written: list[dict[str, Any]] = field(default_factory=list)

    async def record_on(self, connection: Connection, **said: Any) -> str:
        self.written.append(said)
        return str(len(self.written))


@pytest.fixture
async def copies(
    temp_db: Database, content_store: ContentStore, deleter: Any
) -> tuple[ExtraCopies, Receipts]:
    await temp_db.initialize_schema()
    receipts = Receipts()
    return ExtraCopies(temp_db, content_store, _RemovalSeam(deleter), recorder=receipts), receipts


@pytest.fixture
async def admin(temp_db: Database) -> Viewer:
    await temp_db.initialize_schema()
    return await create_user(temp_db, Role.ADMIN)


async def _second_library(library_store: LibraryStore, tmp_path: Path) -> Library:
    directory = tmp_path / "second"
    directory.mkdir()
    root = await library_store.create_root(name="Second", abs_path=directory)
    return Library(root=root, path=directory)


async def _two_copies(
    add_file: Callable[..., Any], managed: Library, temp_db: Database
) -> tuple[str, str, str]:
    """The same bytes at two paths of one library, the first seen ten seconds before the second."""
    first = await add_file(managed, "a/old.mp4")
    second = await add_file(managed, "b/new.mp4")
    assert first.asset.id == second.asset.id
    await temp_db.execute(
        "UPDATE asset_locations SET first_seen_at = first_seen_at - 10 WHERE id = ?",
        (first.location.id,),
    )
    return first.asset.id, first.location.id, second.location.id


async def _places(temp_db: Database, asset_id: str) -> list[str]:
    rows = await temp_db.fetch_all(
        "SELECT rel_path FROM asset_locations WHERE asset_id = ? ORDER BY rel_path", (asset_id,)
    )
    return [str(row["rel_path"]) for row in rows]


async def test_remove_from_sift_keeps_the_oldest_and_leaves_the_file_on_disk(
    copies: tuple[ExtraCopies, Receipts],
    add_file: Callable[..., Any],
    managed: Library,
    temp_db: Database,
    admin: Viewer,
) -> None:
    service, receipts = copies
    asset_id, _, _ = await _two_copies(add_file, managed, temp_db)
    tally = Tally()
    assert await service.run(mode="sift", actor=admin, since=None, tally=tally)
    await service.finish(tally, mode="sift", actor=admin, pressed=True)

    assert await _places(temp_db, asset_id) == ["a/old.mp4"]
    assert (managed.path / "b" / "new.mp4").exists()
    assert tally.removed == 1
    assert tally.places == [(managed.root.id, "b/new.mp4")]
    assert [one["queue"] for one in receipts.written] == [REMOVED_QUEUE]


async def test_delete_from_disk_deletes_the_newer_copy_through_the_remover(
    copies: tuple[ExtraCopies, Receipts],
    add_file: Callable[..., Any],
    managed: Library,
    temp_db: Database,
    admin: Viewer,
) -> None:
    service, receipts = copies
    asset_id, _, _ = await _two_copies(add_file, managed, temp_db)
    tally = Tally()
    await service.run(mode="disk", actor=admin, since=None, tally=tally)
    await service.finish(tally, mode="disk", actor=admin, pressed=True)

    assert await _places(temp_db, asset_id) == ["a/old.mp4"]
    assert not (managed.path / "b" / "new.mp4").exists()
    assert (managed.path / "a" / "old.mp4").exists()
    assert [one["queue"] for one in receipts.written] == [RECLAIM_QUEUE]
    assert "can't be undone" in receipts.written[0]["detail"]


async def test_a_copy_whose_bytes_changed_is_never_deleted_from_disk(
    copies: tuple[ExtraCopies, Receipts],
    add_file: Callable[..., Any],
    managed: Library,
    temp_db: Database,
    admin: Viewer,
) -> None:
    """Same size and same age, different bytes: only reading both end to end tells them apart."""
    service, _ = copies
    asset_id, _, _ = await _two_copies(add_file, managed, temp_db)
    target = managed.path / "b" / "new.mp4"
    before = target.stat()
    data = bytearray(target.read_bytes())
    data[len(data) // 2] ^= 0xFF
    target.write_bytes(bytes(data))
    os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns))
    tally = Tally()
    await service.run(mode="disk", actor=admin, since=None, tally=tally)

    assert target.exists()
    assert await _places(temp_db, asset_id) == ["a/old.mp4", "b/new.mp4"]
    assert set(tally.left.values()) == {(asset_id, "changed")}


async def test_a_copy_changed_since_it_was_read_stays_in_sift(
    copies: tuple[ExtraCopies, Receipts],
    add_file: Callable[..., Any],
    managed: Library,
    temp_db: Database,
    admin: Viewer,
) -> None:
    service, _ = copies
    asset_id, _, _ = await _two_copies(add_file, managed, temp_db)
    target = managed.path / "b" / "new.mp4"
    later = target.stat().st_mtime_ns + 5_000_000_000
    os.utime(target, ns=(later, later))
    tally = Tally()
    await service.run(mode="sift", actor=admin, since=None, tally=tally)

    assert await _places(temp_db, asset_id) == ["a/old.mp4", "b/new.mp4"]
    assert set(tally.left.values()) == {(asset_id, "changed")}


async def test_nothing_goes_when_the_kept_copy_cannot_be_read(
    copies: tuple[ExtraCopies, Receipts],
    add_file: Callable[..., Any],
    managed: Library,
    temp_db: Database,
    admin: Viewer,
) -> None:
    service, _ = copies
    asset_id, _, _ = await _two_copies(add_file, managed, temp_db)
    (managed.path / "a" / "old.mp4").unlink()
    tally = Tally()
    # Removing from Sift reads no bytes, so only the look at the kept copy can stop it.
    await service.run(mode="sift", actor=admin, since=None, tally=tally)

    assert (managed.path / "b" / "new.mp4").exists()
    assert await _places(temp_db, asset_id) == ["a/old.mp4", "b/new.mp4"]
    assert set(tally.left.values()) == {(asset_id, "kept_unreadable")}


async def test_a_copy_in_a_folder_sift_may_not_change_stays(
    copies: tuple[ExtraCopies, Receipts],
    add_file: Callable[..., Any],
    managed: Library,
    temp_db: Database,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _ = copies
    asset_id, _, _ = await _two_copies(add_file, managed, temp_db)
    refused = managed.path / "b"

    async def door(folder: Path) -> None:
        if folder == refused:
            raise LibraryWriteRefused("This folder is read-only.")

    monkeypatch.setattr(copies_reads, "check_may_change", door)
    tally = Tally()
    await service.run(mode="disk", actor=admin, since=None, tally=tally)

    assert (refused / "new.mp4").exists()
    assert set(tally.left.values()) == {(asset_id, "read_only")}


async def test_a_copy_shared_differently_from_the_kept_copy_stays(
    copies: tuple[ExtraCopies, Receipts],
    add_file: Callable[..., Any],
    managed: Library,
    library_store: LibraryStore,
    access: Repository,
    temp_db: Database,
    admin: Viewer,
    tmp_path: Path,
) -> None:
    """Removing it would take the file out of what a guest is shown in the second library."""
    service, _ = copies
    second = await _second_library(library_store, tmp_path)
    first = await add_file(managed, "old.mp4")
    newer = await add_file(second, "new.mp4")
    await temp_db.execute(
        "UPDATE asset_locations SET first_seen_at = first_seen_at - 10 WHERE id = ?",
        (first.location.id,),
    )
    guest = await create_user(temp_db, Role.GUEST)
    await access.grant(ObjectType.ROOT, second.root.id, guest.id, Effect.SHARE)
    tally = Tally()
    await service.run(mode="sift", actor=admin, since=None, tally=tally)

    assert (second.path / "new.mp4").exists()
    assert tally.removed == 0
    assert tally.left == {newer.location.id: (first.asset.id, "shared_differently")}


async def test_two_different_files_of_one_name_and_size_are_never_candidates(
    copies: tuple[ExtraCopies, Receipts],
    add_file: Callable[..., Any],
    managed: Library,
    temp_db: Database,
    admin: Viewer,
) -> None:
    """A near-copy is two files, not two copies of one."""
    service, _ = copies
    one = await add_file(managed, "a/clip.mp4")
    target = managed.path / "b" / "clip.mp4"
    target.parent.mkdir()
    data = bytearray((managed.path / "a" / "clip.mp4").read_bytes())
    data[len(data) // 2] ^= 0xFF
    target.write_bytes(bytes(data))
    assert (await service.count()).copies == 0
    tally = Tally()
    await service.run(mode="disk", actor=admin, since=None, tally=tally)

    assert target.exists()
    assert await _places(temp_db, one.asset.id) == ["a/clip.mp4"]
    assert tally.removed == 0


async def test_after_the_pass_only_copies_found_since_may_go(
    copies: tuple[ExtraCopies, Receipts],
    add_file: Callable[..., Any],
    managed: Library,
    temp_db: Database,
    admin: Viewer,
) -> None:
    service, _ = copies
    asset_id, _, _ = await _two_copies(add_file, managed, temp_db)
    since = await service.arm("sift", admin)
    await temp_db.execute(
        "UPDATE asset_locations SET first_seen_at = ? WHERE rel_path = 'b/new.mp4'", (since - 5,)
    )
    tally = Tally()
    await service.run(mode="sift", actor=admin, since=since, tally=tally)
    assert await _places(temp_db, asset_id) == ["a/old.mp4", "b/new.mp4"]

    found = await add_file(managed, "c/found.mp4")
    await temp_db.execute(
        "UPDATE asset_locations SET first_seen_at = ? WHERE id = ?", (since + 5, found.location.id)
    )
    tally = Tally()
    await service.run(mode="sift", actor=admin, since=since, tally=tally)
    assert await _places(temp_db, asset_id) == ["a/old.mp4", "b/new.mp4"]
    assert tally.places == [(managed.root.id, "c/found.mp4")]


async def test_the_count_names_copies_files_and_size_before_anything_is_read(
    copies: tuple[ExtraCopies, Receipts],
    add_file: Callable[..., Any],
    managed: Library,
    temp_db: Database,
) -> None:
    service, _ = copies
    first = await add_file(managed, "a/old.mp4")
    await add_file(managed, "b/new.mp4")
    await add_file(managed, "c/newer.mp4")
    counted = await service.count()
    assert (counted.copies, counted.files) == (2, 1)
    assert counted.size_bytes == 2 * (first.location.size_bytes or 0)


@dataclass
class Returned:
    asked: list[tuple[str, str]] = field(default_factory=list)
    by: list[str] = field(default_factory=list)

    async def bring_back(self, places: Sequence[tuple[str, str]], *, by: str) -> int:
        self.asked.extend(places)
        self.by.append(by)
        return len(places)


@dataclass
class Settings:
    applied: list[dict[str, Any]] = field(default_factory=list)

    async def apply(self, viewer: Viewer, updates: dict[str, Any]) -> None:
        self.applied.append(updates)


async def test_undo_turns_it_off_and_brings_every_removed_copy_back(
    copies: tuple[ExtraCopies, Receipts],
    add_file: Callable[..., Any],
    managed: Library,
    temp_db: Database,
    admin: Viewer,
) -> None:
    service, receipts = copies
    await _two_copies(add_file, managed, temp_db)
    await add_file(managed, "c/third.mp4")
    await service.arm("sift", admin)
    tally = Tally()
    await service.run(mode="sift", actor=admin, since=None, tally=tally)
    await service.finish(tally, mode="sift", actor=admin, pressed=True)
    returned, settings = Returned(), Settings()
    undo = CopiesRemoved(service, returned, settings)

    done = await undo.reverse(admin, "1", receipts.written[0]["payload"])

    assert sorted(returned.asked) == sorted(
        [(managed.root.id, "b/new.mp4"), (managed.root.id, "c/third.mp4")]
    )
    assert settings.applied == [{"dedup.extra_copies": "off"}]
    assert await service.armed() is None
    assert not isinstance(done, bool) and done.put_back == 2
    assert returned.by == [admin.id]


async def test_a_copy_a_link_puts_on_another_disk_stays(
    copies: tuple[ExtraCopies, Receipts],
    add_file: Callable[..., Any],
    managed: Library,
    temp_db: Database,
    admin: Viewer,
    content_store: ContentStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Judged by its folder it shares a disk with the kept copy; followed, it does not."""
    service, _ = copies
    asset_id, _, newer = await _two_copies(add_file, managed, temp_db)
    away = managed.path / "away"
    real = content_store.container_path_of
    real_storage = copies_reads._storage_of

    async def followed(location: Any) -> Path:
        path = await real(location)
        return away / path.name if location.id == newer else path

    async def storage_of(folder: Path) -> str | None:
        return "//nas/first" if folder == away else await real_storage(folder)

    monkeypatch.setattr(content_store, "container_path_of", followed)
    monkeypatch.setattr(copies_reads, "_storage_of", storage_of)
    tally = Tally()
    await service.run(mode="disk", actor=admin, since=None, tally=tally)

    assert (managed.path / "b" / "new.mp4").exists()
    assert tally.left == {newer: (asset_id, "linked")}


async def test_the_panel_lists_each_copy_left_with_its_place_and_reason(
    copies: tuple[ExtraCopies, Receipts],
    add_file: Callable[..., Any],
    managed: Library,
    temp_db: Database,
    admin: Viewer,
) -> None:
    service, receipts = copies
    _, _, newer = await _two_copies(add_file, managed, temp_db)
    await service.arm("sift", admin)
    later = (managed.path / "b" / "new.mp4").stat().st_mtime_ns + 5_000_000_000
    os.utime(managed.path / "b" / "new.mp4", ns=(later, later))
    tally = Tally()
    await service.run(mode="sift", actor=admin, since=None, tally=tally)
    await service.finish(tally, mode="sift", actor=admin, pressed=True)

    left, total = await service.left_page(offset=0, limit=20)
    assert total == 1
    assert [(one.location_id, one.reason, one.rel_path) for one in left] == [
        (newer, "changed", "b/new.mp4")
    ]
    last = await service.last()
    assert last is not None and (last.removed, last.left) == (0, {"changed": 1})
    assert receipts.written == []
