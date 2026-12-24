# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a scan knows of files somebody removed from Sift: the same bytes stay out wherever they turn
up unless Sift still holds them, and a removed picture of an archive that went away is listed again
once the archive is back."""

from __future__ import annotations

import pytest

from sift.kernel.content import Root
from sift.kernel.db import Database
from sift.kernel.forgetting import RemovedFile
from sift.slices.library_roots.service import REMOVED_FROM_SIFT, LibraryService

pytestmark = pytest.mark.anyio


async def _rows(database: Database) -> list[tuple[str, int, int]]:
    rows = await database.fetch_all(
        "SELECT rel_path, mtime_ns, on_disk FROM scan_rejections WHERE reason = ?"
        " ORDER BY rel_path",
        (REMOVED_FROM_SIFT,),
    )
    return [(str(row["rel_path"]), int(row["mtime_ns"]), int(row["on_disk"])) for row in rows]


async def _digest() -> str:
    return "aaaa"


async def _left_out(service: LibraryService, root: Root, rel_path: str, holder: str | None) -> bool:
    async def held(identity: str) -> str | None:
        assert identity == "aaaa"
        return holder

    return await service.still_removed(
        root_id=root.id,
        rel_path=rel_path,
        size_bytes=123,
        mtime_ns=9,
        identity=_digest,
        held=held,
    )


async def test_nothing_removed_writes_nothing(
    service: LibraryService, root: Root, temp_db: Database
) -> None:
    await service.remember_removed([])

    assert await _rows(temp_db) == []


async def test_the_removed_bytes_stay_out_at_their_path_and_as_a_copy_sift_no_longer_holds(
    service: LibraryService, root: Root, temp_db: Database
) -> None:
    await service.remember_removed([RemovedFile(root.id, "old.mp4", 123, 1, "aaaa")])

    # Back where it was removed from: out, even though a copy is still held elsewhere.
    assert await _left_out(service, root, "old.mp4", holder="asset-1") is True
    # A copy somewhere else while Sift holds those bytes: it comes in.
    assert await _left_out(service, root, "copy.mp4", holder="asset-1") is False
    # A copy somewhere else of bytes nobody holds: out, and written down at its own path.
    assert await _left_out(service, root, "moved/old.mp4", holder=None) is True

    assert await _rows(temp_db) == [("moved/old.mp4", 9, 1), ("old.mp4", 9, 1)]


async def test_a_copy_kept_out_says_which_file_it_was_only_where_every_match_does(
    service: LibraryService, root: Root, temp_db: Database
) -> None:
    """Skipped asks by that file whose Hidden held it, and holds one it cannot tell of."""
    was = "SELECT asset_id FROM scan_rejections WHERE rel_path = ?"
    await service.remember_removed([RemovedFile(root.id, "a.mp4", 123, 1, "aaaa", "file-1")])
    assert await _left_out(service, root, "copy.mp4", holder=None) is True
    row = await temp_db.fetch_one(was, ("copy.mp4",))
    assert row is not None and row["asset_id"] == "file-1"

    await service.remember_removed([RemovedFile(root.id, "b.mp4", 123, 1, "aaaa")])
    assert await _left_out(service, root, "another.mp4", holder=None) is True
    row = await temp_db.fetch_one(was, ("another.mp4",))
    assert row is not None and row["asset_id"] is None


async def test_other_bytes_of_a_removed_file_s_size_come_in(
    service: LibraryService, root: Root, temp_db: Database
) -> None:
    await service.remember_removed([RemovedFile(root.id, "old.mp4", 123, 1, "bbbb")])

    assert await _left_out(service, root, "new.mp4", holder=None) is False
    assert await _rows(temp_db) == [("old.mp4", 1, 1)]


async def test_a_removed_picture_is_listed_again_once_its_archive_is_back(
    service: LibraryService, root: Root, temp_db: Database
) -> None:
    inside = "set/shoot.zip/02.png"
    await service.remember_removed([RemovedFile(root.id, inside, 7, 0, "bbbb")])
    # The archive went from disk: its removed picture is remembered, no longer listed.
    await service.forget_rejection(root_id=root.id, rel_path=inside)
    assert await _rows(temp_db) == [(inside, 0, 0)]

    found = await service.removed_inside(root_id=root.id, archive_rel_path="set/shoot.zip")

    assert found == {inside: 7}
    assert await _rows(temp_db) == [(inside, 0, 1)]
