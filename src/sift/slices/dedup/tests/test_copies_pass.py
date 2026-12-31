# SPDX-License-Identifier: AGPL-3.0-or-later
"""Removing extra copies by themselves, against a real library, real files and the real remover.

Every file here is under `tmp_path`; what a test asserts about the disk is the disk itself."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import pytest

from sift.kernel.access import Effect, ObjectType, Repository, Role, Viewer
from sift.kernel.content import ContentStore, LibraryStore
from sift.kernel.content.hashing import whole_digest_of
from sift.kernel.db import Connection, Database
from sift.kernel.jobs import (
    STOP_TO_HAND_BACK,
    JobCanceled,
    JobContext,
    JobQueue,
    SystemCapabilities,
)
from sift.kernel.jobs.workspaces import Workspaces
from sift.kernel.library_write import LibraryWriteRefused, check_may_change
from sift.kernel.workbench import DOER, Recorded
from sift.slices.dedup import copies_pass, copies_reads, copies_task
from sift.slices.dedup.copies_pass import REMOVED_QUEUE, ExtraCopies, Tally
from sift.slices.dedup.copies_undo import CopiesRemoved, places_of
from sift.slices.dedup.service import (
    RECLAIM_QUEUE,
    DedupError,
    HeldOpen,
    NotAllowed,
    RemovalRefused,
)
from sift.slices.dedup.tests.conftest import Library, NoneHeld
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
    assert (
        "from your disk. Sift kept the oldest copy of each file." in receipts.written[0]["detail"]
    )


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

    async def door(folder: Path, *, so: str) -> None:
        if folder == refused:
            raise LibraryWriteRefused("This folder is read-only.")

    monkeypatch.setattr(copies_reads, "check_may_change", door)
    monkeypatch.setattr(copies_reads, "deletes_anyway", _never)
    tally = Tally()
    await service.run(mode="disk", actor=admin, since=None, tally=tally)

    assert (refused / "new.mp4").exists()
    assert set(tally.left.values()) == {(asset_id, "read_only")}


async def _never(_target: Path) -> bool:
    return False


async def test_a_copy_in_a_folder_that_takes_nothing_new_goes_where_the_disk_lets_it(
    copies: tuple[ExtraCopies, Receipts],
    add_file: Callable[..., Any],
    managed: Library,
    temp_db: Database,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _ = copies
    await _two_copies(add_file, managed, temp_db)
    refusing = managed.path / "b"
    asked: list[Path] = []

    async def door(folder: Path, *, so: str) -> None:
        if folder == refusing:
            raise LibraryWriteRefused("Sift isn't allowed to write in this folder.")

    async def lets_go(target: Path) -> bool:
        asked.append(target)
        return True

    monkeypatch.setattr(copies_reads, "check_may_change", door)
    monkeypatch.setattr(copies_reads, "deletes_anyway", lets_go)
    tally = Tally()
    await service.run(mode="disk", actor=admin, since=None, tally=tally)

    assert asked == [refusing / "new.mp4"]
    assert not (refusing / "new.mp4").exists()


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


async def test_the_count_goes_on_past_one_page_and_leaves_out_a_copy_that_would_stay(
    copies: tuple[ExtraCopies, Receipts],
    add_file: Callable[..., Any],
    managed: Library,
    library_store: LibraryStore,
    access: Repository,
    temp_db: Database,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _ = copies
    await _two_copies(add_file, managed, temp_db)
    second = await _second_library(library_store, tmp_path)
    await add_file(managed, "old.png", "accepted.png")
    await add_file(second, "new.png", "accepted.png")
    await add_file(managed, "a/old.webm", "accepted.webm")
    await add_file(managed, "b/new.webm", "accepted.webm")
    guest = await create_user(temp_db, Role.GUEST)
    await access.grant(ObjectType.ROOT, second.root.id, guest.id, Effect.SHARE)
    monkeypatch.setattr(copies_pass, "COUNT_PAGE_FILES", 1)

    counted = await service.count()

    assert (counted.copies, counted.files) == (2, 2)
    assert await service.files_stored_twice() == 3


async def test_a_pass_told_to_stop_ends_after_its_page_and_goes_on_from_there(
    copies: tuple[ExtraCopies, Receipts],
    add_file: Callable[..., Any],
    managed: Library,
    temp_db: Database,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _ = copies
    await _two_copies(add_file, managed, temp_db)
    await add_file(managed, "a/one.png", "accepted.png")
    await add_file(managed, "b/two.png", "accepted.png")
    monkeypatch.setattr(copies_pass, "PAGE_FILES", 1)
    judged: list[int] = []

    async def stop(count: int) -> bool:
        judged.append(count)
        return False

    tally = Tally()
    assert not await service.run(mode="sift", actor=admin, since=None, tally=tally, progress=stop)
    assert (judged, tally.removed) == ([1], 1)

    # What a restart carries is the same tally, and the file already judged is not judged again.
    carried = Tally.from_carried(json.loads(json.dumps(tally.carried())))
    assert carried == tally
    assert await service.run(mode="sift", actor=admin, since=None, tally=carried)
    assert (carried.removed, len(carried.files), len(carried.places)) == (2, 2, 2)


@dataclass
class Told:
    """The viewers and the settings the task asks: this admin, and removing from Sift on."""

    admin: Viewer

    async def load_viewer(self, user_id: str, *, show_hidden: bool = False) -> Viewer:
        return self.admin

    async def get_app(self, key: str) -> Any:
        return "sift"


async def test_a_pass_cut_by_a_restart_can_still_be_undone_whatever_its_folders_are_called(
    copies: tuple[ExtraCopies, Receipts],
    add_file: Callable[..., Any],
    managed: Library,
    temp_db: Database,
    admin: Viewer,
    job_queue: JobQueue,
    content_store: ContentStore,
    library_store: LibraryStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    clean_handlers: None,
) -> None:
    """A folder named with a `~` reads as a path to the queue, which refuses one in a payload."""
    service, receipts = copies
    for name in ("accepted.mp4", "accepted.png"):
        first = await add_file(managed, f"a/{name}", name)
        await add_file(managed, f"~archive/{name}", name)
        await temp_db.execute(
            "UPDATE asset_locations SET first_seen_at = first_seen_at - 10 WHERE id = ?",
            (first.location.id,),
        )
    monkeypatch.setattr(copies_pass, "PAGE_FILES", 1)
    told = Told(admin)
    copies_task.register(copies=service, viewers=told, settings=cast("Any", told))
    await service.arm("sift", admin)
    await copies_task.start(job_queue, "sift", actor=admin)
    job = await job_queue.claim("worker")
    assert job is not None
    capabilities = SystemCapabilities(
        content=content_store, library=library_store, workspaces=Workspaces(tmp_path / "work")
    )

    async def stretch(stop: str | None) -> None:
        held = await job_queue.get(job.id)
        assert held is not None
        context = JobContext(
            job=held, worker_id="worker", queue=job_queue, capabilities=capabilities
        )
        context.told_to_stop(stop)
        await copies_task.extra_copies(
            context, copies=service, viewers=told, settings=cast("Any", told)
        )

    with pytest.raises(JobCanceled):
        await stretch(STOP_TO_HAND_BACK)
    held = await job_queue.get(job.id)
    assert held is not None and "~archive" not in json.dumps(held.payload)
    assert receipts.written == []

    await stretch(None)
    (receipt,) = receipts.written
    assert receipt["title"] == "Removed 2 copies from Sift"
    assert sorted(places_of(receipt["payload"])) == [
        (managed.root.id, "~archive/accepted.mp4"),
        (managed.root.id, "~archive/accepted.png"),
    ]


def test_a_tally_carried_across_a_restart_keeps_only_what_can_be_read() -> None:
    held = {
        "removed": 1,
        "freed": 9,
        "files": ["f1"],
        "left": {"l1": ["f2", "changed"], "l2": "broken"},
        "places": [["r", "b/new.mp4"], "broken"],
        "after": "f1",
    }
    assert Tally.from_carried(held) == Tally(
        removed=1,
        freed=9,
        files={"f1"},
        left={"l1": ("f2", "changed")},
        places=[("r", "b/new.mp4")],
        after="f1",
    )
    assert Tally.from_carried({"left": [], "places": {}}) == Tally()


async def test_the_mode_turned_on_is_kept_with_who_and_the_mark_moves(
    copies: tuple[ExtraCopies, Receipts], admin: Viewer
) -> None:
    service, _ = copies
    assert await service.last() is None
    since = await service.arm("disk", admin)
    await service.move_since(since + 60)

    armed = await service.armed()
    assert armed is not None
    assert (armed.mode, armed.by_user, armed.since) == ("disk", admin.id, since + 60)
    # On, and nothing has run yet.
    assert await service.last() is None


async def test_a_run_after_a_scan_that_judged_nothing_keeps_the_last_report(
    copies: tuple[ExtraCopies, Receipts],
    add_file: Callable[..., Any],
    managed: Library,
    temp_db: Database,
    admin: Viewer,
) -> None:
    service, receipts = copies
    await _two_copies(add_file, managed, temp_db)
    await service.arm("sift", admin)
    tally = Tally()
    await service.run(mode="sift", actor=admin, since=None, tally=tally)
    await service.finish(tally, mode="sift", actor=admin, pressed=True)

    await service.finish(Tally(), mode="sift", actor=admin, pressed=False)
    last = await service.last()
    assert last is not None and last.removed == 1
    assert len(receipts.written) == 1

    await service.finish(Tally(), mode="sift", actor=admin, pressed=True)
    last = await service.last()
    assert last is not None and last.removed == 0


async def test_every_copy_left_is_kept_however_many_writes_it_takes(
    copies: tuple[ExtraCopies, Receipts],
    add_file: Callable[..., Any],
    managed: Library,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _ = copies
    await service.arm("sift", admin)
    added = [await add_file(managed, f"{n}/clip.mp4") for n in range(3)]
    monkeypatch.setattr(copies_pass, "LEFT_PER_WRITE", 1)
    tally = Tally(left={one.location.id: (one.asset.id, "changed") for one in added})

    await service.finish(tally, mode="sift", actor=admin, pressed=True)

    left, total = await service.left_page(offset=0, limit=20)
    assert total == 3
    assert [one.rel_path for one in left] == ["0/clip.mp4", "1/clip.mp4", "2/clip.mp4"]


@pytest.mark.parametrize(
    ("raised", "reason"),
    [
        (HeldOpen("A program has it open."), "in_use"),
        (NotAllowed("This folder is read-only."), "refused"),
        (RemovalRefused("The disk said no."), "refused"),
    ],
)
async def test_a_copy_the_remover_refuses_stays_with_the_reason(
    temp_db: Database,
    content_store: ContentStore,
    add_file: Callable[..., Any],
    managed: Library,
    admin: Viewer,
    raised: DedupError,
    reason: str,
) -> None:
    class Refusing(NoneHeld):
        async def is_there(self, asset_id: str) -> bool:
            return True

        async def remove(self, asset_id: str, **_: Any) -> None:
            raise raised

    asset_id, _, newer = await _two_copies(add_file, managed, temp_db)
    service = ExtraCopies(temp_db, content_store, Refusing())
    tally = Tally()
    await service.run(mode="disk", actor=admin, since=None, tally=tally)

    assert tally.removed == 0
    assert tally.left == {newer: (asset_id, reason)}


@pytest.mark.parametrize(
    ("unread", "reason"), [("a/old.mp4", "kept_unreadable"), ("b/new.mp4", "changed")]
)
async def test_a_copy_that_cannot_be_read_to_its_end_deletes_nothing(
    copies: tuple[ExtraCopies, Receipts],
    add_file: Callable[..., Any],
    managed: Library,
    temp_db: Database,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
    unread: str,
    reason: str,
) -> None:
    service, _ = copies
    asset_id, _, newer = await _two_copies(add_file, managed, temp_db)
    real = whole_digest_of

    async def digest(path: Path, expected: int) -> str:
        if path.as_posix().endswith(unread):
            raise OSError("the disk stopped answering")
        return await real(path, expected)

    monkeypatch.setattr(copies_pass, "whole_digest_of", digest)
    tally = Tally()
    await service.run(mode="disk", actor=admin, since=None, tally=tally)

    assert (managed.path / "b" / "new.mp4").exists()
    assert tally.left == {newer: (asset_id, reason)}


async def test_a_file_gone_from_sift_while_it_was_judged_deletes_nothing(
    copies: tuple[ExtraCopies, Receipts],
    add_file: Callable[..., Any],
    managed: Library,
    temp_db: Database,
    admin: Viewer,
    content_store: ContentStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _ = copies
    asset_id, _, newer = await _two_copies(add_file, managed, temp_db)

    async def gone(_asset_id: str) -> None:
        return None

    monkeypatch.setattr(content_store, "get", gone)
    tally = Tally()
    await service.run(mode="disk", actor=admin, since=None, tally=tally)

    assert (managed.path / "b" / "new.mp4").exists()
    assert tally.left == {newer: (asset_id, "changed")}


@pytest.mark.parametrize("how", ["no_age", "not_there"])
async def test_a_copy_whose_file_cannot_be_checked_stays_in_sift(
    copies: tuple[ExtraCopies, Receipts],
    add_file: Callable[..., Any],
    managed: Library,
    temp_db: Database,
    admin: Viewer,
    how: str,
) -> None:
    """With no age on record, or nothing at its path, nobody can say it is the file Sift knew."""
    service, _ = copies
    asset_id, _, newer = await _two_copies(add_file, managed, temp_db)
    if how == "no_age":
        await temp_db.execute("UPDATE asset_locations SET mtime = NULL WHERE id = ?", (newer,))
    else:
        (managed.path / "b" / "new.mp4").unlink()
    tally = Tally()
    await service.run(mode="sift", actor=admin, since=None, tally=tally)

    assert await _places(temp_db, asset_id) == ["a/old.mp4", "b/new.mp4"]
    assert tally.left == {newer: (asset_id, "changed")}


async def test_a_missing_copy_is_neither_removed_nor_counted_as_left(
    copies: tuple[ExtraCopies, Receipts],
    add_file: Callable[..., Any],
    managed: Library,
    temp_db: Database,
    admin: Viewer,
) -> None:
    service, _ = copies
    asset_id, _, _ = await _two_copies(add_file, managed, temp_db)
    lost = await add_file(managed, "c/lost.mp4")
    await temp_db.execute(
        "UPDATE asset_locations SET status = 'missing' WHERE id = ?", (lost.location.id,)
    )
    tally = Tally()
    await service.run(mode="sift", actor=admin, since=None, tally=tally)

    assert await _places(temp_db, asset_id) == ["a/old.mp4", "c/lost.mp4"]
    assert (tally.removed, tally.left) == (1, {})


async def test_a_path_that_leads_out_of_its_library_is_never_followed(
    copies: tuple[ExtraCopies, Receipts],
    add_file: Callable[..., Any],
    managed: Library,
    temp_db: Database,
    admin: Viewer,
) -> None:
    service, _ = copies
    asset_id, _, newer = await _two_copies(add_file, managed, temp_db)
    outside = managed.path.parent / "outside.mp4"
    outside.write_bytes((managed.path / "b" / "new.mp4").read_bytes())
    await temp_db.execute(
        "UPDATE asset_locations SET rel_path = '../outside.mp4' WHERE id = ?", (newer,)
    )
    tally = Tally()
    await service.run(mode="disk", actor=admin, since=None, tally=tally)

    assert outside.exists()
    assert tally.left == {newer: (asset_id, "storage_unknown")}


async def test_a_copy_whose_place_cannot_be_followed_stays(
    copies: tuple[ExtraCopies, Receipts],
    add_file: Callable[..., Any],
    managed: Library,
    temp_db: Database,
    admin: Viewer,
    content_store: ContentStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Its library folder was removed after the copy was judged."""
    service, _ = copies
    asset_id, _, newer = await _two_copies(add_file, managed, temp_db)
    real = content_store.container_path_of

    async def followed(location: Any) -> Path:
        if location.id == newer:
            raise LookupError("points at a root that no longer exists")
        return await real(location)

    monkeypatch.setattr(content_store, "container_path_of", followed)
    tally = Tally()
    await service.run(mode="disk", actor=admin, since=None, tally=tally)

    assert (managed.path / "b" / "new.mp4").exists()
    assert tally.left == {newer: (asset_id, "linked")}


async def test_a_folder_is_asked_once_whether_it_can_change_however_many_copies_it_holds(
    copies: tuple[ExtraCopies, Receipts],
    add_file: Callable[..., Any],
    managed: Library,
    temp_db: Database,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _ = copies
    await _two_copies(add_file, managed, temp_db)
    await add_file(managed, "b/newer.mp4")
    asked: list[str] = []

    async def door(folder: Path, *, so: str) -> None:
        asked.append(folder.name)
        await check_may_change(folder, so=so)

    monkeypatch.setattr(copies_reads, "check_may_change", door)
    tally = Tally()
    await service.run(mode="sift", actor=admin, since=None, tally=tally)

    assert tally.removed == 2
    assert sorted(asked) == ["a", "b"]


def _recorded(payload: object, detail: str = "") -> Recorded:
    return Recorded(
        id="01R",
        queue=REMOVED_QUEUE,
        payload=json.dumps(payload),
        title="",
        detail=detail,
        decided_at=0,
    )


async def test_a_passes_line_counts_the_copies_its_receipt_names_and_draws_no_picture(
    copies: tuple[ExtraCopies, Receipts], admin: Viewer
) -> None:
    undo = CopiesRemoved(copies[0], Returned(), Settings())
    payload = {"mode": "sift", "places": [["r", "b/new.mp4"], ["r", "c/third.mp4"]]}

    said = undo.worded(_recorded(payload, "Extra copies of 1 file left Sift."))
    assert said is not None
    assert said.said == (DOER, " removed 2 copies from Sift")
    assert said.more == ("Extra copies of 1 file left Sift.",)
    bare = undo.worded(_recorded(payload))
    assert bare is not None and bare.more == ()
    assert undo.worded(_recorded({"places": []})) is None
    assert await undo.pictures_of(admin, json.dumps(payload)) == ()


@pytest.mark.parametrize("payload", ["{not json", '{"places": "b/new.mp4"}', '{"places": [["r"]]}'])
async def test_undo_of_a_receipt_naming_no_place_changes_nothing(
    copies: tuple[ExtraCopies, Receipts], admin: Viewer, payload: str
) -> None:
    service, _ = copies
    await service.arm("sift", admin)
    returned, settings = Returned(), Settings()

    assert await CopiesRemoved(service, returned, settings).reverse(admin, "1", payload) is False
    assert (returned.asked, settings.applied) == ([], [])
    assert await service.armed() is not None
