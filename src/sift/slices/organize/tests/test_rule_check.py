# SPDX-License-Identifier: AGPL-3.0-or-later
"""A rule's choice to check each copy whole before removing its original, on by default.

Off, the copy is still flushed, its size read back, and its first and last stretch read back past
the cache and compared; damage in the middle of a large file is not seen, and that is asserted as
the honest limit of the choice."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import uncached
from sift.kernel.access import Viewer
from sift.kernel.content import LibraryStore
from sift.kernel.db import Database
from sift.slices.organize import service as organize_service
from sift.slices.organize import transfer
from sift.slices.organize.rules import RuleStore, Timing
from sift.slices.organize.rules import initialize as initialize_rules
from sift.slices.organize.service import Organizer, OrganizeRefused

from .conftest import Library

pytestmark = pytest.mark.anyio

#: Larger than both ends together, so its middle is read by the whole check only.
SIZE = 3 * uncached.STRETCH + 1234


def _file(path: Path) -> Path:
    path.write_bytes(bytes(range(256)) * (SIZE // 256) + b"x" * (SIZE % 256))
    return path


def _damaged(source: Path, copy: Path, *, at: int | None = None, cut: bool = False) -> None:
    data = bytearray(source.read_bytes())
    if cut:
        data = data[:-1]
    if at is not None:
        data[at] ^= 0xFF
    copy.write_bytes(bytes(data))


#: What happened to the copy, and whether the check by its ends sees it.
DAMAGE: dict[str, tuple[dict[str, Any], bool]] = {
    "cut short": ({"cut": True}, True),
    "first byte": ({"at": 0}, True),
    "last byte": ({"at": SIZE - 1}, True),
    "the middle": ({"at": SIZE // 2}, False),
}


@pytest.mark.parametrize("damage", list(DAMAGE))
def test_a_damaged_copy_is_refused_whole_and_by_its_ends_except_in_the_middle(
    damage: str, tmp_path: Path
) -> None:
    source = _file(tmp_path / "source.bin")
    copy = tmp_path / "copy.bin"
    size, digest = transfer.digest_of(source)
    options, seen_by_ends = DAMAGE[damage]
    _damaged(source, copy, **options)

    assert not transfer.copy_is_right(copy, source, size, digest, whole=True)
    assert transfer.copy_is_right(copy, source, size, digest, whole=False) is not seen_by_ends


def test_a_whole_copy_passes_either_check(tmp_path: Path) -> None:
    source = _file(tmp_path / "source.bin")
    copy = tmp_path / "copy.bin"
    copy.write_bytes(source.read_bytes())
    size, digest = transfer.digest_of(source)
    assert transfer.copy_is_right(copy, source, size, digest, whole=True)
    assert transfer.copy_is_right(copy, source, size, digest, whole=False)


async def test_a_rule_checks_whole_unless_told_otherwise(
    temp_db: Database, library_store: LibraryStore, managed: Library, second_managed: Library
) -> None:
    rules = RuleStore(temp_db, library_store)
    source = await library_store.upsert_folder(managed.root.id, "in")
    target = await library_store.root_folder(second_managed.root.id)
    assert target is not None
    rule = await rules.put(source.id, target.id, Timing.FINISHED, now=1)
    assert rule.checked
    rule = await rules.put(source.id, target.id, Timing.FINISHED, now=2, checked=False)
    assert not rule.checked
    assert [one.checked for one in await rules.all()] == [False]


async def test_rules_made_before_the_choice_keep_the_whole_check(temp_db: Database) -> None:
    await temp_db.execute("DROP TABLE IF EXISTS move_rules")
    await temp_db.execute(
        "CREATE TABLE move_rules (id TEXT PRIMARY KEY, folder_id TEXT NOT NULL UNIQUE,"
        " target_folder_id TEXT NOT NULL, timing TEXT NOT NULL, said TEXT,"
        " waits INTEGER NOT NULL DEFAULT 0, wait_until INTEGER NOT NULL DEFAULT 0,"
        " created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL)"
    )
    await temp_db.execute(
        "INSERT INTO move_rules (id, folder_id, target_folder_id, timing, created_at, updated_at)"
        " VALUES ('r1', 'f1', 'f2', 'finished', 1, 1)"
    )
    async with temp_db.write() as connection:
        await initialize_rules(connection, 1)
    row = await temp_db.fetch_one("SELECT checked FROM move_rules WHERE id = 'r1'")
    assert row is not None and row["checked"] == 1


async def test_a_write_the_disk_refuses_takes_the_move_back_even_unchecked(
    managed: Library,
    second_managed: Library,
    add_file: Callable[..., Any],
    organizer: Organizer,
    library_store: LibraryStore,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(organize_service, "same_filesystem", lambda one, other: False)
    ingested = await add_file(managed, "in/clip.mp4")
    target = await library_store.root_folder(second_managed.root.id)
    assert target is not None

    def refused(_descriptor: int) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "fsync", refused)
    with transfer.checking(whole=False), pytest.raises(OrganizeRefused, match="enough free space"):
        await organizer.move(ingested.asset.id, folder_id=target.id, actor=admin)

    assert (managed.path / "in" / "clip.mp4").is_file()
    assert [one for one in second_managed.path.rglob("*") if one.is_file()] == []
