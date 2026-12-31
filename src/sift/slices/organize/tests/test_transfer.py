# SPDX-License-Identifier: AGPL-3.0-or-later
"""A move to another disk: copied, read back, named without overwriting, repointed, then removed.

The two library folders here are two folders of one temporary disk, told apart by answering the
"same disk?" question no. A stop is a `Killed` raised between two steps, which no handler of the
move catches, as nothing runs after a process is ended; the next start is `settle_moves`.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.access import Viewer
from sift.kernel.content import ContentStore, LibraryStore
from sift.kernel.content.transfers import Step, TransferStore, moving_at
from sift.kernel.db import Database
from sift.slices.organize import service as organize_service
from sift.slices.organize import transfer
from sift.slices.organize.service import Organizer, OrganizeRefused
from sift.slices.organize.transfer import Transferer, TransferRefused

from .conftest import Library

pytestmark = pytest.mark.anyio


class Killed(BaseException):
    """The process ended here."""


@pytest.fixture(autouse=True)
def two_disks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(organize_service, "same_filesystem", lambda one, other: False)


async def _moved_out(
    organizer: Organizer, library_store: LibraryStore, added: Any, to: Library, admin: Viewer
) -> Any:
    folder = await library_store.root_folder(to.root.id)
    assert folder is not None
    return await organizer.move(added.asset.id, folder_id=folder.id, actor=admin)


def _copies(*folders: Path) -> list[Path]:
    """Every file in these folders, the staging copies included."""
    return sorted(path for folder in folders for path in folder.rglob("*") if path.is_file())


async def _where(content_store: ContentStore, asset_id: str) -> list[tuple[str, str]]:
    return [(one.root_id, one.rel_path) for one in await content_store.locations(asset_id)]


async def test_a_move_to_another_disk_keeps_the_file_its_id_and_its_time(
    organizer: Organizer,
    content_store: ContentStore,
    library_store: LibraryStore,
    temp_db: Database,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    before = (managed.path / "clip.mp4").read_bytes()
    mtime = (managed.path / "clip.mp4").stat().st_mtime_ns

    moved = await _moved_out(organizer, library_store, added, second_managed, admin)

    assert _copies(managed.path, second_managed.path) == [second_managed.path / "clip.mp4"]
    assert (second_managed.path / "clip.mp4").read_bytes() == before
    assert (second_managed.path / "clip.mp4").stat().st_mtime_ns == mtime
    assert moved.asset_id == added.asset.id and moved.location_id == added.location.id
    assert await _where(content_store, added.asset.id) == [(second_managed.root.id, "clip.mp4")]
    assert await TransferStore(temp_db).open() == []
    assert await organizer.undoable(added.asset.id) == (moved.move_id, "move")


async def test_a_step_only_a_later_version_knows_stops_no_other_move(
    organizer: Organizer,
    library_store: LibraryStore,
    temp_db: Database,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    await temp_db.execute(
        "INSERT INTO file_transfers (id, location_id, asset_id, from_root_id, from_rel_path,"
        " to_root_id, to_rel_path, staging, step, started_at, updated_at)"
        " VALUES ('t', 'l', 'a', ?, 'other.mp4', ?, 'other.mp4', 's', 'a later step', 1, 1)",
        (managed.root.id, second_managed.root.id),
    )
    store = TransferStore(temp_db)
    assert await store.open() == []

    added = await add_file(managed, "clip.mp4")
    await _moved_out(organizer, library_store, added, second_managed, admin)

    assert _copies(managed.path, second_managed.path) == [second_managed.path / "clip.mp4"]
    assert await moving_at(temp_db, managed.root.id, "other.mp4")


async def test_undo_brings_a_file_back_across_the_disks(
    organizer: Organizer,
    content_store: ContentStore,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    moved = await _moved_out(organizer, library_store, added, second_managed, admin)

    await organizer.undo(moved.move_id, actor=admin)

    assert _copies(managed.path, second_managed.path) == [managed.path / "clip.mp4"]
    assert await _where(content_store, added.asset.id) == [(managed.root.id, "clip.mp4")]


async def test_a_copy_that_reads_back_different_is_never_named_and_the_file_stays(
    organizer: Organizer,
    content_store: ContentStore,
    library_store: LibraryStore,
    temp_db: Database,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    added = await add_file(managed, "clip.mp4")
    monkeypatch.setattr(transfer, "read_back", lambda path: (0, "not what was copied"))

    with pytest.raises(OrganizeRefused, match="copy was damaged"):
        await _moved_out(organizer, library_store, added, second_managed, admin)

    assert _copies(managed.path, second_managed.path) == [managed.path / "clip.mp4"]
    assert await _where(content_store, added.asset.id) == [(managed.root.id, "clip.mp4")]
    assert await TransferStore(temp_db).open() == []


async def test_a_file_already_at_the_target_is_never_written_over(
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    clock: Any,
) -> None:
    """Asked of the engine itself: the organizer's earlier look at the name is only a courtesy."""
    added = await add_file(managed, "clip.mp4")
    taken = second_managed.path / "clip.mp4"
    taken.write_bytes(b"somebody else's file")

    with pytest.raises(
        TransferRefused,
        match="already exists in the destination folder, so Sift didn't move the file",
    ):
        await Transferer(temp_db, content_store, library_store, now=clock.now).move(
            added.location,
            source=managed.path / "clip.mp4",
            destination=taken,
            to_root_id=second_managed.root.id,
            to_rel_path="clip.mp4",
            to_folder_id=None,
        )

    assert taken.read_bytes() == b"somebody else's file"
    assert (managed.path / "clip.mp4").is_file()
    assert _copies(second_managed.path) == [taken]
    assert await TransferStore(temp_db).open() == []


async def test_a_file_that_changes_while_it_is_copied_stays_where_it_was(
    organizer: Organizer,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    added = await add_file(managed, "clip.mp4")
    real = os.fsync

    def written_to_meanwhile(handle: int) -> None:
        with open(managed.path / "clip.mp4", "ab") as writing:
            writing.write(b"more")
        real(handle)

    monkeypatch.setattr(os, "fsync", written_to_meanwhile)

    with pytest.raises(OrganizeRefused, match="changed while"):
        await _moved_out(organizer, library_store, added, second_managed, admin)

    assert _copies(managed.path, second_managed.path) == [managed.path / "clip.mp4"]


async def test_a_disk_without_room_is_refused_before_anything_is_copied(
    organizer: Organizer,
    library_store: LibraryStore,
    temp_db: Database,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    added = await add_file(managed, "clip.mp4")
    monkeypatch.setattr(transfer, "room_for", lambda directory, size: False)

    with pytest.raises(OrganizeRefused, match="enough free space"):
        await _moved_out(organizer, library_store, added, second_managed, admin)

    assert _copies(managed.path, second_managed.path) == [managed.path / "clip.mp4"]
    assert await TransferStore(temp_db).open() == []


def _half_then_stop(source: Path, staging: Path) -> tuple[int, str]:
    staging.write_bytes(source.read_bytes()[:100])
    raise Killed


def _stop_after(real: Any) -> Any:
    def wrapped(*args: Any) -> Any:
        real(*args)
        raise Killed

    return wrapped


def _stop(*args: Any, **kwargs: Any) -> Any:
    raise Killed


#: Where the process is ended, what that leaves the move's row at, and where the file ends up.
STOPS: dict[str, tuple[Callable[[], tuple[str, Any]], Step, str]] = {
    "after the intent": (lambda: ("copy_checked", _stop), Step.INTENT, "first"),
    "mid copy": (lambda: ("copy_checked", _half_then_stop), Step.INTENT, "first"),
    "after the copy": (
        lambda: ("copy_checked", _stop_after(transfer.copy_checked)),
        Step.INTENT,
        "first",
    ),
    "after the check": (lambda: ("place", _stop), Step.VERIFIED, "first"),
    "after the rename": (lambda: ("place", _stop_after(transfer.place)), Step.VERIFIED, "target"),
    "before the repoint": (lambda: ("_repoint", _stop), Step.PLACED, "target"),
    "before the removal": (lambda: ("_remove_first", _stop), Step.REPOINTED, "target"),
}


@pytest.mark.parametrize("stop", list(STOPS))
async def test_a_stop_at_any_step_leaves_a_whole_copy_and_the_next_start_settles_it(
    stop: str,
    organizer: Organizer,
    content_store: ContentStore,
    library_store: LibraryStore,
    temp_db: Database,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    added = await add_file(managed, "clip.mp4")
    whole = (managed.path / "clip.mp4").read_bytes()
    make, step, ends = STOPS[stop]
    name, replacement = make()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Transferer if name.startswith("_") else transfer, name, replacement)
        with pytest.raises(Killed):
            await _moved_out(organizer, library_store, added, second_managed, admin)

    [left] = await TransferStore(temp_db).open()
    assert left.step is step
    # The copy the location names is whole, whatever else is there.
    [named] = await content_store.locations(added.asset.id)
    assert (await content_store.path_of(named)).read_bytes() == whole

    assert await organizer.settle_moves() == 0

    first, target = managed.path / "clip.mp4", second_managed.path / "clip.mp4"
    expected = first if ends == "first" else target
    assert _copies(managed.path, second_managed.path) == [expected]
    assert expected.read_bytes() == whole
    root = managed.root.id if ends == "first" else second_managed.root.id
    assert await _where(content_store, added.asset.id) == [(root, "clip.mp4")]
    assert [one.id for one in await content_store.locations(added.asset.id)] == [named.id]
    assert await TransferStore(temp_db).open() == []


async def test_the_first_copy_is_kept_while_the_location_does_not_name_the_target(
    organizer: Organizer,
    content_store: ContentStore,
    library_store: LibraryStore,
    temp_db: Database,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A row that says repointed while the location names the first copy (put back meanwhile) is
    never settled by removing the one copy the library points at."""
    added = await add_file(managed, "clip.mp4")
    await _stopped_at(organizer, library_store, added, second_managed, admin, "_remove_first")
    await content_store.relocate(added.location.id, root_id=managed.root.id, rel_path="clip.mp4")

    assert await organizer.settle_moves() == 1

    assert (managed.path / "clip.mp4").is_file()
    assert (second_managed.path / "clip.mp4").is_file()


async def test_a_target_that_is_away_waits_and_the_move_finishes_when_it_is_back(
    organizer: Organizer,
    content_store: ContentStore,
    library_store: LibraryStore,
    temp_db: Database,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    added = await add_file(managed, "clip.mp4")
    await _stopped_at(organizer, library_store, added, second_managed, admin, "_repoint")
    away = tmp_path / "unplugged"
    second_managed.path.rename(away)

    assert await organizer.settle_moves() == 1
    assert await organizer.settle_moves() == 1
    assert (managed.path / "clip.mp4").is_file()

    away.rename(second_managed.path)
    assert await organizer.settle_moves() == 0
    assert _copies(managed.path, second_managed.path) == [second_managed.path / "clip.mp4"]
    assert await _where(content_store, added.asset.id) == [(second_managed.root.id, "clip.mp4")]


async def test_a_move_under_way_is_not_settled_from_under_it(
    organizer: Organizer,
    library_store: LibraryStore,
    temp_db: Database,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    """Settling runs on a timer beside the moves a person presses, and leaves those alone."""
    added = await add_file(managed, "clip.mp4")
    await _stopped_at(organizer, library_store, added, second_managed, admin, "_repoint")
    [left] = await TransferStore(temp_db).open()
    organizer._transfers._active.add(left.id)

    assert await organizer.settle_moves() == 1

    assert await TransferStore(temp_db).open() == [left]
    assert (managed.path / "clip.mp4").is_file()


async def _stopped_at(
    organizer: Organizer,
    library_store: LibraryStore,
    added: Any,
    to: Library,
    admin: Viewer,
    method: str,
) -> None:
    """A move ended by a stop as it reached `method`."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Transferer, method, _stop)
        with pytest.raises(Killed):
            await _moved_out(organizer, library_store, added, to, admin)


async def test_a_file_that_cannot_be_read_is_refused_and_nothing_is_left(
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    clock: Any,
) -> None:
    added = await add_file(managed, "clip.mp4")
    (managed.path / "clip.mp4").unlink()

    with pytest.raises(
        TransferRefused,
        match=r"Sift couldn't find the file. If you moved it, scan its new location.",
    ):
        await Transferer(temp_db, content_store, library_store, now=clock.now).move(
            added.location,
            source=managed.path / "clip.mp4",
            destination=second_managed.path / "clip.mp4",
            to_root_id=second_managed.root.id,
            to_rel_path="clip.mp4",
            to_folder_id=None,
        )

    assert _copies(second_managed.path) == []
    assert await TransferStore(temp_db).open() == []


async def test_a_checked_copy_lost_before_its_name_is_taken_back(
    organizer: Organizer,
    content_store: ContentStore,
    library_store: LibraryStore,
    temp_db: Database,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(transfer, "place", _stop)
        with pytest.raises(Killed):
            await _moved_out(organizer, library_store, added, second_managed, admin)
    for staging in _copies(second_managed.path):
        staging.unlink()

    assert await organizer.settle_moves() == 0

    assert _copies(managed.path, second_managed.path) == [managed.path / "clip.mp4"]
    assert await _where(content_store, added.asset.id) == [(managed.root.id, "clip.mp4")]


async def test_a_target_copy_gone_before_the_repoint_leaves_the_first_where_it_is(
    organizer: Organizer,
    content_store: ContentStore,
    library_store: LibraryStore,
    temp_db: Database,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    await _stopped_at(organizer, library_store, added, second_managed, admin, "_repoint")
    (second_managed.path / "clip.mp4").unlink()

    assert await organizer.settle_moves() == 0

    assert _copies(managed.path, second_managed.path) == [managed.path / "clip.mp4"]
    assert await _where(content_store, added.asset.id) == [(managed.root.id, "clip.mp4")]
    assert await TransferStore(temp_db).open() == []


async def test_a_file_removed_from_the_library_mid_move_is_settled_without_a_repoint(
    organizer: Organizer,
    content_store: ContentStore,
    library_store: LibraryStore,
    temp_db: Database,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    await _stopped_at(organizer, library_store, added, second_managed, admin, "_repoint")
    await content_store.remove_location(added.location.id)

    assert await organizer.settle_moves() == 0

    assert (managed.path / "clip.mp4").is_file()
    assert await TransferStore(temp_db).open() == []


async def test_a_first_copy_that_cannot_be_removed_yet_is_tried_again(
    organizer: Organizer,
    content_store: ContentStore,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")

    async def read_only(directory: Path) -> None:
        raise TransferRefused("This folder is read-only.")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(transfer, "check_folder_may_change", read_only)
        await _moved_out(organizer, library_store, added, second_managed, admin)
        assert await organizer.settle_moves() == 1
        assert (managed.path / "clip.mp4").is_file()

    assert await organizer.settle_moves() == 0
    assert _copies(managed.path, second_managed.path) == [second_managed.path / "clip.mp4"]
    assert await _where(content_store, added.asset.id) == [(second_managed.root.id, "clip.mp4")]


async def test_a_first_copy_whose_library_folder_was_removed_is_left_alone(
    organizer: Organizer,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    from sift.kernel.ledger import Actor

    added = await add_file(managed, "clip.mp4")
    await _stopped_at(organizer, library_store, added, second_managed, admin, "_remove_first")
    await library_store.delete_root(managed.root.id, actor=Actor.sift("folder"))

    assert await organizer.settle_moves() == 1
    assert (managed.path / "clip.mp4").is_file()


async def test_settling_runs_until_it_is_stopped(
    organizer: Organizer,
    library_store: LibraryStore,
    temp_db: Database,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    import asyncio

    added = await add_file(managed, "clip.mp4")
    await _stopped_at(organizer, library_store, added, second_managed, admin, "_repoint")
    stop = asyncio.Event()
    left: list[int] = []
    real = Transferer.recover

    async def twice(self: Transferer) -> int:
        left.append(await real(self))
        if len(left) == 2:
            stop.set()
        return left[-1]

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Transferer, "recover", twice)
        await organizer._transfers.keep_settling(stop, every=0.01)

    assert left == [0, 0]
    assert _copies(managed.path, second_managed.path) == [second_managed.path / "clip.mp4"]
    assert await TransferStore(temp_db).open() == []


async def test_settling_goes_on_after_a_round_that_failed(organizer: Organizer) -> None:
    import asyncio

    stop = asyncio.Event()
    rounds: list[int] = []

    async def fails_once(self: Transferer) -> int:
        rounds.append(1)
        if len(rounds) == 2:
            stop.set()
            return 0
        raise RuntimeError("the database went away")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Transferer, "recover", fails_once)
        await organizer._transfers.keep_settling(stop, every=0.01)

    assert len(rounds) == 2


async def test_a_disk_that_fails_while_settling_leaves_the_move_for_later(
    organizer: Organizer,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    await _stopped_at(organizer, library_store, added, second_managed, admin, "_repoint")

    async def fails(self: Transferer, one: Any) -> bool:
        raise OSError(5, "Access is denied")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Transferer, "_settle", fails)
        assert await organizer.settle_moves() == 1

    assert await organizer.settle_moves() == 0


async def test_a_library_brought_up_again_keeps_the_moves_it_has(temp_db: Database) -> None:
    from sift.kernel.content import transfers

    async with temp_db.write() as connection:
        await transfers.initialize(connection, 0)
        await transfers.initialize(connection, transfers.VERSION)

    assert await TransferStore(temp_db).open() == []


async def test_the_organizer_refuses_a_name_taken_on_the_other_disk_before_copying(
    organizer: Organizer,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    (second_managed.path / "clip.mp4").write_bytes(b"somebody else's file")

    with pytest.raises(
        OrganizeRefused,
        match="already exists in the destination folder, so Sift didn't move the file",
    ):
        await _moved_out(organizer, library_store, added, second_managed, admin)

    assert (second_managed.path / "clip.mp4").read_bytes() == b"somebody else's file"
    assert (managed.path / "clip.mp4").is_file()


async def test_the_organizer_settles_until_it_is_stopped(organizer: Organizer) -> None:
    import asyncio

    stop = asyncio.Event()
    stop.set()

    await organizer.keep_settling(stop)
