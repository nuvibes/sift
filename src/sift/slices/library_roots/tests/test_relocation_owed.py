# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a Change location owes the rows after its switch: written down first, paid a page per
write, paid before any scan, dropped when no change claims it; and which places are one place."""

from __future__ import annotations

import asyncio
import os
import shutil
from collections.abc import Awaitable, Callable
from pathlib import Path, PureWindowsPath

import pytest
from fastapi import HTTPException

from sift.kernel.content import LibraryStore, Root
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.slices.library_roots import relocating, relocation_owed, relocation_routes
from sift.slices.library_roots.models import LocationChange
from sift.slices.library_roots.relocating import Relocations
from sift.slices.library_roots.tests.test_relocating import (
    _checked,
    _library,
    _tables,
    fingerprinted,
    relocations,
    scan,
)

__all__ = ["fingerprinted", "relocations", "scan"]

_OWED = "SELECT count(*) AS n FROM library_root_moves_owed"
_INSERT_WAITING = (
    "INSERT INTO stash_waiting_files (waiting_id, position, path, here) VALUES (?, ?, ?, ?)"
)
_WAITING_TABLE = """
CREATE TABLE stash_waiting_files (
  waiting_id TEXT NOT NULL, position INTEGER NOT NULL, path TEXT NOT NULL, here TEXT,
  PRIMARY KEY (waiting_id, position)
) WITHOUT ROWID
"""


async def _owed(database: Database) -> int:
    return int((await database.fetch_all(_OWED))[0]["n"])


async def _moved_without_paying(relocations: Relocations, root: Root, old: Path, new: Path) -> Root:
    """A change whose paying is stopped before its first page: Sift stopped right after it."""
    check_id = await _checked(relocations, root, old, new)
    (moved,) = await relocations.apply(check_id, [root.id], go_on=False, moved_by=None)
    assert relocations.settling is not None
    relocations.settling.cancel()
    await asyncio.gather(relocations.settling, return_exceptions=True)
    return moved


async def test_a_stop_after_the_switch_leaves_the_times_owed_and_the_next_scan_pays_them_first(
    library_store: LibraryStore,
    relocations: Relocations,
    temp_db: Database,
    tmp_path: Path,
    scan: Callable[[Root], Awaitable[None]],
    fingerprinted: list[str],
) -> None:
    root, old = await _library(library_store, temp_db, tmp_path, scan)
    fingerprinted.clear()
    before = await _tables(temp_db)
    new = tmp_path / "new" / "Stash"
    shutil.copytree(old, new, copy_function=shutil.copy)
    for path in (new / "Movies").rglob("*.png"):
        os.utime(path, ns=(1_700_000_002_000_000_000, 1_700_000_002_000_000_000))

    moved = await _moved_without_paying(relocations, root, old, new)
    assert await _owed(temp_db) > 0
    await scan(moved)

    assert fingerprinted == [], "the scan paid what was owed before it judged a file"
    assert await _owed(temp_db) == 0
    assert await _tables(temp_db) == before


async def test_a_second_change_pays_the_first_and_owed_rows_no_change_claims_are_dropped(
    library_store: LibraryStore,
    relocations: Relocations,
    temp_db: Database,
    tmp_path: Path,
    scan: Callable[[Root], Awaitable[None]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, old = await _library(library_store, temp_db, tmp_path, scan)
    new = tmp_path / "new" / "Stash"
    shutil.copytree(old, new, copy_function=shutil.copy2)
    monkeypatch.setattr(relocation_owed, "FIRST_PAGE", 3)
    moved = await _moved_without_paying(relocations, root, old, new)
    owed = await _owed(temp_db)
    assert owed > 3

    # Taking it back pays the first change's rows, then owes its own.
    back = await _checked(relocations, moved, new, old)
    await relocations.apply(back, [root.id], go_on=False, moved_by=None)
    assert relocations.settling is not None
    assert await relocations.settling > 0
    assert await _owed(temp_db) == 0

    # Rows written for a change that never happened are dropped, never applied.
    times = await temp_db.fetch_all("SELECT mtime FROM asset_locations ORDER BY id")
    stray = (new_id(), root.id, "file", "Movies/p0.png", 411, 1, None, None, None)
    await relocation_owed.write_down(temp_db, [stray] * 7)
    assert await relocation_owed.settle(temp_db, library_store, [root.id]) == 0
    assert await _owed(temp_db) == 0
    assert await temp_db.fetch_all("SELECT mtime FROM asset_locations ORDER BY id") == times
    assert await relocation_owed.settle(temp_db, library_store, [new_id()]) == 0


async def test_stash_files_waiting_under_a_moved_folder_wait_at_its_new_place(
    library_store: LibraryStore,
    relocations: Relocations,
    temp_db: Database,
    tmp_path: Path,
    scan: Callable[[Root], Awaitable[None]],
) -> None:
    root, old = await _library(library_store, temp_db, tmp_path, scan)
    new = tmp_path / "new" / "Stash"
    shutil.copytree(old, new, copy_function=shutil.copy2)
    # The Stash migration's own table where its part is loaded; the columns this reads otherwise.
    await temp_db.execute("DROP TABLE IF EXISTS stash_waiting_files")
    await temp_db.execute(_WAITING_TABLE)
    waiting = [
        ("w1", 0, "/stash/a.mp4", str(old / "Movies" / "a.mp4")),
        ("w1", 1, "/stash/b.mp4", str(old / "Movies")),
        ("w2", 0, "/stash/c.mp4", str(old / "Elsewhere" / "c.mp4")),
        ("w3", 0, "/stash/d.mp4", None),
    ]
    for row in waiting:
        await temp_db.execute(_INSERT_WAITING, row)

    check_id = await _checked(relocations, root, old, new)
    await relocations.apply(check_id, [root.id], go_on=False, moved_by=None)
    assert relocations.settling is not None
    await relocations.settling

    rows = await temp_db.fetch_all(
        "SELECT here FROM stash_waiting_files ORDER BY waiting_id, position"
    )
    assert [row["here"] for row in rows] == [
        str(new / "Movies" / "a.mp4"),
        str(new / "Movies"),
        str(old / "Elsewhere" / "c.mp4"),
        None,
    ]


async def test_closing_stops_the_paying_and_leaves_the_rest_owed(
    library_store: LibraryStore,
    relocations: Relocations,
    temp_db: Database,
    tmp_path: Path,
    scan: Callable[[Root], Awaitable[None]],
) -> None:
    root, old = await _library(library_store, temp_db, tmp_path, scan)
    new = tmp_path / "new" / "Stash"
    shutil.copytree(old, new, copy_function=shutil.copy2)
    check_id = await _checked(relocations, root, old, new)
    await relocations.apply(check_id, [root.id], go_on=False, moved_by=None)
    await relocations.close()
    assert relocations.settling is not None
    assert relocations.settling.cancelled()
    assert await _owed(temp_db) > 0


def test_a_drive_letter_is_asked_once_which_share_it_names() -> None:
    asked: list[str] = []

    def real(anchor: str) -> str:
        asked.append(anchor)
        return "\\\\nas\\Stash\\"

    seen: dict[str, PureWindowsPath] = {}
    films = relocating.drive_named(PureWindowsPath("Z:/Films/a"), real, seen)
    shows = relocating.drive_named(PureWindowsPath("Z:/Shows"), real, seen)
    share = relocating.drive_named(PureWindowsPath("//nas/Stash/Films"), real, seen)
    assert (films, shows, share) == (
        PureWindowsPath("//nas/Stash/Films/a"),
        PureWindowsPath("//nas/Stash/Shows"),
        PureWindowsPath("//nas/Stash/Films"),
    )
    assert asked == ["Z:\\"]


@pytest.mark.skipif(os.name != "nt", reason="names differ only by case on Windows")
async def test_the_old_start_matches_whatever_its_case_and_a_drive_letter_its_share(
    library_store: LibraryStore, tmp_path: Path
) -> None:
    (tmp_path / "Stash" / "Films").mkdir(parents=True)
    films = await library_store.create_root(name="Films", abs_path=tmp_path / "Stash" / "Films")
    roots = await library_store.roots()
    upper = str(tmp_path / "Stash").upper()
    planned = relocating.plan(roots, upper, "\\\\NAS\\Stash", hidden=set())
    assert [(one.root.id, one.new_path) for one in planned] == [
        (films.id, Path("\\\\NAS\\Stash\\Films"))
    ]

    # A library folder added by its share, and an old start typed as the drive letter for it.
    def real(anchor: str) -> str:
        return str(tmp_path) + "\\" if anchor == "Y:\\" else anchor

    by_letter = relocating.plan(roots, "Y:\\Stash", "\\\\nas\\new", hidden=set(), real=real)
    assert [one.new_path for one in by_letter] == [Path("\\\\nas\\new\\Films")]
    with pytest.raises(relocating.RelocationRefused, match="the same"):
        relocating.plan(roots, "\\\\NAS\\Stash", "\\\\nas\\stash", hidden=set())


async def test_a_drive_letter_that_will_not_say_its_share_refuses_the_plan(
    library_store: LibraryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    def slow(*_: object, **__: object) -> list[relocating.Planned]:
        import time

        time.sleep(0.3)
        return []

    monkeypatch.setattr(relocating, "plan", slow)
    monkeypatch.setattr(relocation_routes, "DRIVE_ANSWER_SECONDS", 0.05)

    class Admin:
        show_hidden = True
        id = "admin"

    asked = LocationChange(old_start="Z:\\Stash", new_start="Y:\\Stash")
    with pytest.raises(HTTPException, match="share"):
        await relocation_routes._offered(Admin(), library_store, asked)  # type: ignore[arg-type]
