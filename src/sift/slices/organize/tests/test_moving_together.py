# SPDX-License-Identifier: AGPL-3.0-or-later
"""A move task copies several small files at once, as many as its pace says: in the order they
would have gone one at a time, never more than the target has room for together, and a stop with
several part way settles every one of them. How the pace is found is `test_pace`.

Two folders of one temporary disk, told apart by answering the "same disk?" question no, as in
`test_moving`. The copies are watched at the one call that makes them.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.access import Repository, Viewer
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, LibraryStore
from sift.kernel.content.transfers import Step, TransferStore
from sift.kernel.db import Database
from sift.kernel.ingress import Origin, verify_ingress
from sift.kernel.jobs import JobQueue
from sift.slices.organize import flight, moving, transfer
from sift.slices.organize import service as organize_service
from sift.slices.organize.flight import Pace
from sift.slices.organize.moving import Mover, register_mover
from sift.slices.organize.service import Organizer
from sift.slices.organize.transfer import Transferer

from .conftest import CORPUS, Library
from .test_moving import _folder, _mover, _Owed, _rule, _Task

pytestmark = pytest.mark.anyio


class Killed(BaseException):
    """The process ended here."""


@pytest.fixture(autouse=True)
def two_disks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(organize_service, "same_filesystem", lambda one, other: False)


@pytest.fixture
async def mover(
    organizer: Organizer,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    access: Repository,
) -> Mover:
    await temp_db.initialize_schema()
    made = _mover(
        organizer, temp_db, content_store, library_store, JobQueue(temp_db), access, _Owed(), []
    )
    register_mover(made)
    return made


def _held_at(monkeypatch: pytest.MonkeyPatch, width: int | None) -> None:
    """Every storage new to moves; with `width`, every move held at it."""
    monkeypatch.setattr(flight, "_SETTLED", {})
    if width is not None:
        monkeypatch.setattr(moving, "pace_for", lambda inside: Pace(cap=width, width=width))


class _Copies:
    """Every copy made, each held a moment, and how many were under way at once."""

    def __init__(self, real: Callable[[Path, Path], tuple[int, str]]) -> None:
        self._real = real
        self._lock = threading.Lock()
        self.now = 0
        self.most = 0

    def __call__(self, source: Path, staging: Path) -> tuple[int, str]:
        with self._lock:
            self.now += 1
            self.most = max(self.most, self.now)
        try:
            time.sleep(0.05)
            return self._real(source, staging)
        finally:
            with self._lock:
                self.now -= 1


@pytest.fixture
def copies(monkeypatch: pytest.MonkeyPatch) -> _Copies:
    watched = _Copies(transfer.copy_checked)
    monkeypatch.setattr(transfer, "copy_checked", watched)
    return watched


async def _unique(
    content_store: ContentStore, settings: Settings, library: Library, names: Sequence[str]
) -> list[str]:
    """Files of different bytes, indexed as a scan would; their location ids, in `names` order."""
    head = (CORPUS / "accepted.mp4").read_bytes()
    made = []
    for number, name in enumerate(names):
        target = library.path / name
        target.write_bytes(head + number.to_bytes(4, "big"))
        checked = verify_ingress(target, origin=Origin.SCAN, settings=settings)
        added = await content_store.ingest(checked, root_id=library.root.id, rel_path=name)
        made.append(added.location.id)
    return made


def _names(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.iterdir() if path.is_file())


async def test_a_rules_small_files_go_together_oldest_first(
    mover: Mover,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    settings: Settings,
    managed: Library,
    second_managed: Library,
    copies: _Copies,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _held_at(monkeypatch, 4)
    names = [f"clip{number}.mp4" for number in range(8)]
    ids = await _unique(content_store, settings, managed, names)
    # Arrived in the reverse of their names' order: that is the order they start in.
    async with temp_db.write() as connection:
        for seen, location_id in enumerate(reversed(ids)):
            await connection.execute(
                "UPDATE asset_locations SET first_seen_at = ? WHERE id = ?", (seen, location_id)
            )
    started: list[str] = []
    real = Organizer.move_to

    async def move_to(self: Organizer, location_id: str, **where: Any) -> Any:
        started.append(location_id)
        return await real(self, location_id, **where)

    monkeypatch.setattr(Organizer, "move_to", move_to)
    rule = await _rule(mover, library_store, managed, second_managed)
    task = _Task({"rule_id": rule.id})

    await mover.run(task)  # type: ignore[arg-type]

    assert started == list(reversed(ids))
    assert copies.most == 4
    assert _names(second_managed.path) == names and _names(managed.path) == []
    assert task.reported == sorted(task.reported) and task.reported[-1] == 1.0
    assert task.notes[-1].startswith("Moved 8 files")
    assert await TransferStore(temp_db).open() == []


async def test_a_storage_new_to_moves_starts_at_one_file_at_a_time(
    mover: Mover,
    content_store: ContentStore,
    library_store: LibraryStore,
    settings: Settings,
    managed: Library,
    second_managed: Library,
    copies: _Copies,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _held_at(monkeypatch, None)
    await _unique(content_store, settings, managed, ["a.mp4", "b.mp4", "c.mp4"])
    rule = await _rule(mover, library_store, managed, second_managed)

    await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]

    assert copies.most == 1
    assert _names(second_managed.path) == ["a.mp4", "b.mp4", "c.mp4"]


async def test_files_in_flight_together_never_ask_for_more_room_than_the_target_has(
    mover: Mover,
    content_store: ContentStore,
    library_store: LibraryStore,
    settings: Settings,
    managed: Library,
    second_managed: Library,
    copies: _Copies,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _held_at(monkeypatch, 4)
    await _unique(content_store, settings, managed, ["a.mp4", "b.mp4", "c.mp4", "d.mp4"])
    size = (managed.path / "a.mp4").stat().st_size
    # Room for two of them and a half, however many are asked about at once.
    monkeypatch.setattr(transfer, "room_for", lambda directory, wanted: wanted <= size * 2.5)
    rule = await _rule(mover, library_store, managed, second_managed)

    await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]

    assert copies.most == 2
    assert _names(second_managed.path) == ["a.mp4", "b.mp4", "c.mp4", "d.mp4"]


async def test_a_pressed_move_to_another_disk_copies_small_files_together(
    mover: Mover,
    organizer: Organizer,
    content_store: ContentStore,
    library_store: LibraryStore,
    settings: Settings,
    managed: Library,
    second_managed: Library,
    admin: Viewer,
    copies: _Copies,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _held_at(monkeypatch, 3)
    names = ["a.mp4", "b.mp4", "c.mp4", "d.mp4", "e.mp4"]
    ids = await _unique(content_store, settings, managed, names)
    assets = [(await content_store.location(one)).asset_id for one in ids]  # type: ignore[union-attr]
    target = await _folder(library_store, second_managed)
    task = _Task({"actor_id": admin.id, "folder_id": target, "asset_ids": assets})

    await mover.run(task)  # type: ignore[arg-type]

    assert copies.most == 3
    assert _names(second_managed.path) == names
    assert task.reported == sorted(task.reported) and task.reported[-1] == 1.0
    for asset in assets:
        assert await organizer.undoable(asset) is not None


async def test_a_stop_with_three_files_at_three_steps_settles_every_one_at_the_next_start(
    mover: Mover,
    organizer: Organizer,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    settings: Settings,
    managed: Library,
    second_managed: Library,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _held_at(monkeypatch, 3)
    names = ["mid_copy.mp4", "placed.mp4", "repointed.mp4"]
    ids = await _unique(content_store, settings, managed, names)
    whole = {name: (managed.path / name).read_bytes() for name in names}
    together = threading.Barrier(3, timeout=10)
    real_copy, real_repoint, real_remove = (
        transfer.copy_checked,
        Transferer._repoint,
        Transferer._remove_first,
    )

    def copy(source: Path, staging: Path) -> tuple[int, str]:
        together.wait()  # all three are part way at once
        if source.name == "mid_copy.mp4":
            staging.write_bytes(source.read_bytes()[:100])
            raise Killed
        return real_copy(source, staging)

    async def repoint(self: Transferer, moving: Any) -> Any:
        if moving.from_rel_path == "placed.mp4":
            raise Killed
        return await real_repoint(self, moving)

    async def remove_first(self: Transferer, moving: Any) -> bool:
        if moving.from_rel_path == "repointed.mp4":
            raise Killed
        return await real_remove(self, moving)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(transfer, "copy_checked", copy)
        patch.setattr(Transferer, "_repoint", repoint)
        patch.setattr(Transferer, "_remove_first", remove_first)
        rule = await _rule(mover, library_store, managed, second_managed)
        with pytest.raises(Killed):
            await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]

    steps = {one.from_rel_path: one.step for one in await TransferStore(temp_db).open()}
    assert steps == {
        "mid_copy.mp4": Step.INTENT,
        "placed.mp4": Step.PLACED,
        "repointed.mp4": Step.REPOINTED,
    }
    for location_id, name in zip(ids, names, strict=True):
        named = await content_store.location(location_id)
        assert named is not None
        assert (await content_store.path_of(named)).read_bytes() == whole[name]

    assert await organizer.settle_moves() == 0

    assert _names(managed.path) == ["mid_copy.mp4"]
    assert _names(second_managed.path) == ["placed.mp4", "repointed.mp4"]
    for location_id, name in zip(ids, names, strict=True):
        named = await content_store.location(location_id)
        assert named is not None
        assert named.root_id == (managed if name == "mid_copy.mp4" else second_managed).root.id
        assert (await content_store.path_of(named)).read_bytes() == whole[name]
    assert await TransferStore(temp_db).open() == []
