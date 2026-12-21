# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file removed from Sift stays out of every later scan until somebody brings it back.

Driven through the real deleter and the real scan on real files. The memory is the scanner's own
(`scan_rejections`), the one a picture removed out of an archive is written in: a row per place
the file sat, keyed by path, size and age so a pass walks past it unread, and by identity so a
moved or renamed copy of the same bytes is known when a scan reads it.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Awaitable, Callable
from pathlib import Path

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Viewer
from sift.kernel.config import Settings
from sift.kernel.db import Database
from sift.kernel.jobs import JobContext
from sift.slices.delete.service import Deleter
from sift.slices.library_roots import jobs, quarantine
from sift.slices.library_roots.service import REMOVED_FROM_SIFT, LibraryService
from sift.slices.library_roots.tests.conftest import RecordingReindexer
from sift.slices.library_roots.tests.test_archive_scan import gallery

from .conftest import CORPUS, Library

Context = Callable[[str, dict[str, object]], Awaitable[JobContext]]


async def _scan(
    context_for: Context, library: Library, settings: Settings, service: LibraryService
) -> None:
    context = await context_for(jobs.SCAN, {"root_id": library.root.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=RecordingReindexer())


async def _in_sift(database: Database) -> dict[str, str]:
    rows = await database.fetch_all("SELECT rel_path, asset_id FROM asset_locations", ())
    return {str(row["rel_path"]): str(row["asset_id"]) for row in rows}


async def _remembered(database: Database) -> list[tuple[str, str]]:
    """The rows Skipped lists: those whose file was on disk when last looked for."""
    rows = await database.fetch_all(
        "SELECT rel_path, reason FROM scan_rejections WHERE on_disk = 1 ORDER BY rel_path", ()
    )
    return [(str(row["rel_path"]), str(row["reason"])) for row in rows]


async def _every_row(database: Database) -> list[str]:
    rows = await database.fetch_all("SELECT rel_path FROM scan_rejections ORDER BY rel_path", ())
    return [str(row["rel_path"]) for row in rows]


def _put(library: Library, rel_path: str, source: str = "accepted.mp4") -> Path:
    target = library.path / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(CORPUS / source, target)
    return target


async def _removed(
    context_for: Context,
    managed: Library,
    settings: Settings,
    service: LibraryService,
    deleter: Deleter,
    admin: Viewer,
    rel_path: str = "clip.mp4",
) -> str:
    """A file scanned in and then removed from Sift; its asset id."""
    await _scan(context_for, managed, settings, service)
    asset_id = (await _in_sift(service._db))[rel_path]
    await deleter.remove(asset_id, mode="sift", actor=admin)
    return asset_id


async def test_an_ordinary_file_removed_from_sift_stays_out_of_every_later_scan(
    context_for: Context,
    managed: Library,
    settings: Settings,
    service: LibraryService,
    deleter: Deleter,
    temp_db: Database,
    admin: Viewer,
) -> None:
    """Two scans: the first reads the file once and writes down its exact age, the second walks
    past it without reading. Neither takes it in, and the other file is untouched."""
    held = _put(managed, "clip.mp4")
    _put(managed, "other.png", "accepted.png")
    await _removed(context_for, managed, settings, service, deleter, admin)
    assert sorted(await _in_sift(temp_db)) == ["other.png"]

    await _scan(context_for, managed, settings, service)
    (row,) = await temp_db.fetch_all("SELECT mtime_ns FROM scan_rejections", ())
    assert row["mtime_ns"] == os.stat(held).st_mtime_ns
    await _scan(context_for, managed, settings, service)

    assert sorted(await _in_sift(temp_db)) == ["other.png"]
    assert await _remembered(temp_db) == [("clip.mp4", REMOVED_FROM_SIFT)]
    assert held.is_file()


async def test_a_renamed_file_with_the_same_bytes_stays_out(
    context_for: Context,
    managed: Library,
    settings: Settings,
    service: LibraryService,
    deleter: Deleter,
    temp_db: Database,
    admin: Viewer,
) -> None:
    """Moved on disk after it was removed: still the same bytes, so still out, and the memory moves
    with it rather than counting it twice."""
    held = _put(managed, "clip.mp4")
    await _removed(context_for, managed, settings, service, deleter, admin)
    (managed.path / "kept").mkdir()
    held.rename(managed.path / "kept" / "renamed.mp4")

    await _scan(context_for, managed, settings, service)

    assert await _in_sift(temp_db) == {}
    assert await _remembered(temp_db) == [("kept/renamed.mp4", REMOVED_FROM_SIFT)]
    # The old path is gone from disk and from Skipped, and still remembered by what it was.
    assert await _every_row(temp_db) == ["clip.mp4", "kept/renamed.mp4"]


async def test_a_moved_file_stays_out_whichever_folder_is_scanned_first(
    context_for: Context,
    managed: Library,
    settings: Settings,
    service: LibraryService,
    deleter: Deleter,
    temp_db: Database,
    admin: Viewer,
) -> None:
    """The old folder scanned alone finds the path gone, and keeps the memory of what the file
    is: the new folder scanned after leaves it out. Skipped lists only the place it is now."""
    held = _put(managed, "old/clip.mp4")
    _put(managed, "new/other.png", "accepted.png")
    await _removed(context_for, managed, settings, service, deleter, admin, "old/clip.mp4")
    held.rename(managed.path / "new" / "clip.mp4")
    folders = {
        folder.rel_path: folder.id
        for folder in await deleter._library.folders_in_root(managed.root.id)
    }

    for folder in ("old", "new"):
        context = await context_for(
            jobs.SCAN, {"root_id": managed.root.id, "folder_id": folders[folder]}
        )
        await jobs.scan(context, settings=settings, service=service, reindexer=RecordingReindexer())

    assert sorted(await _in_sift(temp_db)) == ["new/other.png"]
    assert await _remembered(temp_db) == [("new/clip.mp4", REMOVED_FROM_SIFT)]
    assert await service.rejection_count() == 1


async def test_a_removed_file_deleted_from_disk_leaves_skipped(
    context_for: Context,
    managed: Library,
    settings: Settings,
    service: LibraryService,
    deleter: Deleter,
    temp_db: Database,
    admin: Viewer,
) -> None:
    """Deleted outside Sift, it is not listed for ever; a copy put back later still stays out."""
    held = _put(managed, "clip.mp4")
    await _removed(context_for, managed, settings, service, deleter, admin)
    held.unlink()
    await _scan(context_for, managed, settings, service)

    assert await _remembered(temp_db) == []
    rows, counts = await quarantine.refused_in_roots(temp_db, [managed.root.id], limit=10)
    assert (rows, counts) == ({}, {})

    _put(managed, "back/clip.mp4")
    await _scan(context_for, managed, settings, service)
    assert await _in_sift(temp_db) == {}


async def test_every_copy_of_a_removed_file_stays_out(
    context_for: Context,
    managed: Library,
    settings: Settings,
    service: LibraryService,
    deleter: Deleter,
    temp_db: Database,
    admin: Viewer,
) -> None:
    """Copies are one file with several places, and removing it removes every one: a copy that
    turns up later somewhere else is left out too."""
    _put(managed, "clip.mp4")
    _put(managed, "again/clip.mp4")
    await _removed(context_for, managed, settings, service, deleter, admin)
    _put(managed, "later/copy.mp4")

    await _scan(context_for, managed, settings, service)

    assert await _in_sift(temp_db) == {}
    assert [path for path, _ in await _remembered(temp_db)] == [
        "again/clip.mp4",
        "clip.mp4",
        "later/copy.mp4",
    ]


async def test_a_different_file_at_the_same_path_comes_in(
    context_for: Context,
    managed: Library,
    settings: Settings,
    service: LibraryService,
    deleter: Deleter,
    temp_db: Database,
    admin: Viewer,
) -> None:
    """Different bytes at the path a file was removed from are a new file: taken in, and the
    memory of the old one at that path goes."""
    _put(managed, "clip.mp4")
    await _removed(context_for, managed, settings, service, deleter, admin)
    _put(managed, "clip.mp4", "accepted.mov")

    await _scan(context_for, managed, settings, service)

    assert sorted(await _in_sift(temp_db)) == ["clip.mp4"]
    assert await _remembered(temp_db) == []


async def test_try_again_brings_it_back_with_its_copies_and_leaves_no_row(
    context_for: Context,
    managed: Library,
    settings: Settings,
    service: LibraryService,
    deleter: Deleter,
    temp_db: Database,
    admin: Viewer,
) -> None:
    """The way back is the press under Skipped. For a removed file it forgets every copy, or the
    copy left behind would keep the one brought back out by its identity."""
    _put(managed, "clip.mp4")
    _put(managed, "again/clip.mp4")
    await _removed(context_for, managed, settings, service, deleter, admin)

    await service.bring_back(root_id=managed.root.id, rel_path="clip.mp4")
    await _scan(context_for, managed, settings, service)

    places = await _in_sift(temp_db)
    assert sorted(places) == ["again/clip.mp4", "clip.mp4"]
    assert places["clip.mp4"] == places["again/clip.mp4"]
    assert await _every_row(temp_db) == []


async def test_try_again_on_a_refused_file_forgets_only_that_file(
    service: LibraryService, managed: Library, temp_db: Database
) -> None:
    """A refusal by the gate has no identity, so bringing one back touches no other row."""
    for path in ("a.mp4", "b.mp4"):
        await temp_db.execute(
            "INSERT INTO scan_rejections (id, root_id, rel_path, size_bytes, mtime_ns, reason,"
            " detected, first_seen_at, last_seen_at) VALUES (?, ?, ?, 1, 1, 'empty', NULL, 0, 0)",
            (path, managed.root.id, path),
        )

    await service.bring_back(root_id=managed.root.id, rel_path="a.mp4")

    assert await _remembered(temp_db) == [("b.mp4", "empty")]


async def test_the_skipped_count_includes_a_removed_file(
    context_for: Context,
    managed: Library,
    settings: Settings,
    service: LibraryService,
    deleter: Deleter,
    temp_db: Database,
    admin: Viewer,
) -> None:
    _put(managed, "clip.mp4")
    await _removed(context_for, managed, settings, service, deleter, admin)

    rows, counts = await quarantine.refused_in_roots(temp_db, [managed.root.id], limit=10)

    assert counts == {managed.root.id: 1}
    assert [str(row["reason"]) for row in rows[managed.root.id]] == [REMOVED_FROM_SIFT]
    assert await service.rejection_count() == 1


async def test_a_file_deleted_from_disk_leaves_nothing_to_remember(
    context_for: Context,
    managed: Library,
    settings: Settings,
    service: LibraryService,
    deleter: Deleter,
    temp_db: Database,
    admin: Viewer,
) -> None:
    _put(managed, "clip.mp4")
    await _scan(context_for, managed, settings, service)

    await deleter.remove((await _in_sift(temp_db))["clip.mp4"], mode="disk", actor=admin)

    assert await _every_row(temp_db) == []


async def test_one_copy_removed_leaves_the_copy_that_stays_in_sift(
    context_for: Context,
    managed: Library,
    settings: Settings,
    service: LibraryService,
    deleter: Deleter,
    temp_db: Database,
    admin: Viewer,
) -> None:
    """Taking one place off a file that has two: that place stays out, and the other stays in Sift
    even when a later scan reads it again."""
    _put(managed, "clip.mp4")
    kept = _put(managed, "again/clip.mp4")
    await _scan(context_for, managed, settings, service)
    asset_id = (await _in_sift(temp_db))["clip.mp4"]
    (gone,) = [
        one for one in await deleter._content.locations(asset_id) if one.rel_path == "clip.mp4"
    ]
    await deleter.remove(asset_id, mode="sift", actor=admin, location_id=gone.id)
    later = os.stat(kept).st_mtime_ns + 5_000_000_000
    os.utime(kept, ns=(later, later))

    await _scan(context_for, managed, settings, service)
    await _scan(context_for, managed, settings, service)

    assert sorted(await _in_sift(temp_db)) == ["again/clip.mp4"]
    assert await _remembered(temp_db) == [("clip.mp4", REMOVED_FROM_SIFT)]


async def test_a_walked_file_no_removed_file_shares_a_size_with_is_never_hashed(
    service: LibraryService, managed: Library, temp_db: Database
) -> None:
    """The cost rule: one seek by size, and the identity read only where a removed file had it."""

    async def never() -> str:
        raise AssertionError("hashed a file no removed file could be")

    async def nothing(identity: str) -> None:
        return None

    left_out = await service.still_removed(
        root_id=managed.root.id,
        rel_path="new.mp4",
        size_bytes=123,
        mtime_ns=1,
        identity=never,
        held=nothing,
    )

    assert left_out is False


async def test_the_same_size_with_other_bytes_comes_in(
    service: LibraryService, managed: Library, temp_db: Database
) -> None:
    await temp_db.execute(
        "INSERT INTO scan_rejections (id, root_id, rel_path, size_bytes, mtime_ns, reason,"
        " detected, identity, first_seen_at, last_seen_at)"
        " VALUES ('r', ?, 'old.mp4', 123, 1, ?, NULL, 'aaaa', 0, 0)",
        (managed.root.id, REMOVED_FROM_SIFT),
    )

    async def other() -> str:
        return "bbbb"

    async def nothing(identity: str) -> None:
        return None

    left_out = await service.still_removed(
        root_id=managed.root.id,
        rel_path="old.mp4",
        size_bytes=123,
        mtime_ns=2,
        identity=other,
        held=nothing,
    )

    assert left_out is False
    assert [
        str(row["id"]) for row in await temp_db.fetch_all("SELECT id FROM scan_rejections")
    ] == ["r"]


async def test_the_upgrade_adds_the_identity_and_keeps_every_row(
    managed: Library, temp_db: Database
) -> None:
    """A library from before keeps what it remembered; nothing invents a memory of a file removed
    earlier, since none was written then."""
    from sift.slices.library_roots.schema import initialize_scan_memory

    async with temp_db.write() as connection:
        await connection.execute("DROP INDEX ix_scan_rejections_removed")
        await connection.execute("DROP INDEX ix_scan_rejections_listed")
        await connection.execute("ALTER TABLE scan_rejections DROP COLUMN identity")
        await connection.execute("ALTER TABLE scan_rejections DROP COLUMN on_disk")
        await connection.execute(
            "INSERT INTO scan_rejections (id, root_id, rel_path, size_bytes, mtime_ns, reason,"
            " detected, first_seen_at, last_seen_at)"
            " VALUES ('r', ?, 'shoot.zip/01.png', 9, 0, ?, NULL, 0, 0)",
            (managed.root.id, REMOVED_FROM_SIFT),
        )
        await initialize_scan_memory(connection, on_disk=2)

    rows = await temp_db.fetch_all("SELECT id, identity, on_disk FROM scan_rejections", ())
    assert [(str(row["id"]), row["identity"], row["on_disk"]) for row in rows] == [("r", None, 1)]
    plans = await temp_db.fetch_all(
        "SELECT name FROM sqlite_master WHERE name = 'ix_scan_rejections_removed'", ()
    )
    assert len(plans) == 1


async def test_two_removed_files_at_one_path_are_both_remembered(
    context_for: Context,
    managed: Library,
    settings: Settings,
    service: LibraryService,
    deleter: Deleter,
    temp_db: Database,
    admin: Viewer,
    tmp_path: Path,
) -> None:
    """A removed, taken off the disk, another file put at its path and removed too: the first
    file's memory survives, so a copy of it brought back later still stays out."""
    held = _put(managed, "clip.mp4")
    await _removed(context_for, managed, settings, service, deleter, admin)
    away = tmp_path / "away.mp4"
    held.rename(away)
    await _scan(context_for, managed, settings, service)
    _put(managed, "clip.mp4", "accepted.mov")
    await _removed(context_for, managed, settings, service, deleter, admin)

    shutil.copyfile(away, managed.path / "back.mp4")
    await _scan(context_for, managed, settings, service)

    assert await _in_sift(temp_db) == {}
    assert await _remembered(temp_db) == [
        ("back.mp4", REMOVED_FROM_SIFT),
        ("clip.mp4", REMOVED_FROM_SIFT),
    ]


async def test_a_removed_picture_is_listed_again_when_its_archive_comes_back(
    context_for: Context,
    managed: Library,
    settings: Settings,
    service: LibraryService,
    deleter: Deleter,
    temp_db: Database,
    admin: Viewer,
    tmp_path: Path,
) -> None:
    """The archive taken away hides the removed picture from Skipped; put back, the picture is
    still left out and listed again, so it can be brought back."""
    gallery(managed.path / "shoot.zip", ["01.png", "02.png"], tmp_path)
    await _removed(context_for, managed, settings, service, deleter, admin, "shoot.zip/02.png")
    away = tmp_path / "away.zip"
    (managed.path / "shoot.zip").rename(away)
    await _scan(context_for, managed, settings, service)
    assert await _remembered(temp_db) == []

    away.rename(managed.path / "shoot.zip")
    await _scan(context_for, managed, settings, service)

    assert sorted(await _in_sift(temp_db)) == ["shoot.zip/01.png"]
    assert await _remembered(temp_db) == [("shoot.zip/02.png", REMOVED_FROM_SIFT)]
