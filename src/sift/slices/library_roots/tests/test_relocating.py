# SPDX-License-Identifier: AGPL-3.0-or-later
"""Change location: library folders pointed at a copy of their files, keeping every file the same
file, and the check that comes first."""

from __future__ import annotations

import os
import shutil
import struct
import threading
import zlib
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.access import Repository, Role, Viewer
from sift.kernel.access.sentences_ledger import Group
from sift.kernel.access.sentences_pieces import Line, text_of
from sift.kernel.access.viewer import Concealment
from sift.kernel.config import Settings
from sift.kernel.content import LibraryStore, Root, identity_arrivals
from sift.kernel.content.library import LibraryError, RootKind, RootOverlap
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.ingress import IngressResult
from sift.kernel.jobs import JobContext
from sift.slices.library_roots import jobs, relocating, relocation_check, taking_in
from sift.slices.library_roots.relocating import RelocationRefused, Relocations
from sift.slices.library_roots.relocation_check import FolderCheck
from sift.slices.library_roots.relocation_routes import _which
from sift.slices.library_roots.schema import initialize_scan_memory
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.tests.conftest import RecordingReindexer, draw, refused_file
from sift.slices.library_roots.tests.test_archive_scan import gallery
from sift.slices.library_roots.walking import Walked, _Listing
from sift.testing.fixtures import create_user

Context = Callable[..., Awaitable[JobContext]]

#: What a change of location is allowed to change: the folder's place, and the times the check
#: read there. Everything else in every table stays as it was.
_MAY_CHANGE = {
    "library_roots": {"abs_path", "name", "kind"},
    "asset_locations": {"mtime", "last_seen_at"},
    "folders": {"seen_mtime", "name"},
    "scan_archives": {"mtime_ns"},
    "scan_rejections": {"mtime_ns", "last_seen_at"},
}
#: The record of the change itself and SQLite's own; the queue's tables (`job*`) are asserted apart.
_NOT_COMPARED = {"library_root_moves", "sqlite_sequence"}


def _pictures(seed: Path, folder: Path, count: int) -> None:
    """Pictures with bytes of their own: the seed with a text chunk naming each."""
    body = seed.read_bytes()
    head, rest = body[:33], body[33:]
    folder.mkdir(parents=True, exist_ok=True)
    for number in range(count):
        data = b"Comment\0" + str(number).encode()
        chunk = struct.pack(">I", len(data)) + b"tEXt" + data
        chunk += struct.pack(">I", zlib.crc32(b"tEXt" + data) & 0xFFFFFFFF)
        (folder / f"p{number}.png").write_bytes(head + chunk + rest)


async def _tables(database: Database) -> dict[str, list[dict[str, object]]]:
    """Every row of every table, with the columns a change may move left out."""
    names = [
        str(row["name"])
        for row in await database.fetch_all(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE '%_fts%'"
        )
    ]
    tables: dict[str, list[dict[str, object]]] = {}
    for name in names:
        if name in _NOT_COMPARED or name.startswith("job"):
            continue
        # nosemgrep: sift-no-string-built-sql (table names read from sqlite_master)
        rows = await database.fetch_all(f'SELECT * FROM "{name}"')  # noqa: S608
        leave = _MAY_CHANGE.get(name, set())
        tables[name] = sorted(
            ({key: row[key] for key in row.keys() if key not in leave} for row in rows),  # noqa: SIM118
            key=repr,
        )
    return tables


async def _queued(database: Database) -> dict[str, int]:
    rows = await database.fetch_all(
        "SELECT type, count(*) AS n FROM jobs WHERE state IN ('queued', 'running') AND type != 'scan' "
        "GROUP BY type"
    )
    return {str(row["type"]): int(row["n"]) for row in rows}


@pytest.fixture
async def relocations(temp_db: Database, library_store: LibraryStore) -> AsyncIterator[Relocations]:
    held = Relocations(temp_db, library_store)
    yield held
    await held.close()


@pytest.fixture
def scan(
    context_for: Context,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> Callable[[Root], Awaitable[None]]:
    async def run(root: Root) -> None:
        context = await context_for(jobs.SCAN, {"root_id": root.id})
        await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    return run


@pytest.fixture
def fingerprinted(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every file a take-in opened from here on, by name: put through the gate, looked inside as
    an archive, or fingerprinted. A file read again."""
    read: list[str] = []
    real = identity_arrivals.identity_file  # type: ignore[attr-defined]
    real_gate = taking_in._through_the_gate
    real_inspect = taking_in.inspect_archive  # type: ignore[attr-defined]

    async def counted(checked: IngressResult) -> str:
        read.append(checked.path.name)
        return await real(checked)

    async def gated(item: Walked, **parts: Any) -> Any:
        read.append(f"gate:{item.path.name}")
        return await real_gate(item, **parts)

    def inspected(archive: Path, **parts: Any) -> Any:
        read.append(f"inside:{archive.name}")
        return real_inspect(archive, **parts)

    monkeypatch.setattr(identity_arrivals, "identity_file", counted)
    monkeypatch.setattr(taking_in, "_through_the_gate", gated)
    monkeypatch.setattr(taking_in, "inspect_archive", inspected)
    return read


async def _checked(relocations: Relocations, root: Root, old: Path, new: Path) -> str:
    planned = relocating.plan([root], str(old), str(new), hidden=set())
    check = await relocations.start(planned, old_start=str(old), new_start=str(new))
    assert check.task is not None
    await check.task
    return check.id


async def _library(
    library_store: LibraryStore,
    temp_db: Database,
    tmp_path: Path,
    scan: Callable[..., Awaitable[None]],
) -> tuple[Root, Path]:
    old = tmp_path / "old" / "Stash"
    seed = draw(tmp_path / "seed.png", "testsrc2=size=32x32")
    _pictures(seed, old / "Movies" / "set", 6)
    _pictures(seed, old / "Movies", 3)
    gallery(old / "Movies" / "album.zip", ["a.png", "b.png"], tmp_path)
    refused_file(old / "Movies" / "not-a-film.mp4")
    root = await library_store.create_root(name="Movies", abs_path=old / "Movies")
    await scan(root)
    # Every pass has run: a file read once is never handed to a pass again unless it changed.
    await temp_db.execute("UPDATE assets SET probed_at = 1")
    await temp_db.execute("DELETE FROM jobs")
    assert len(await temp_db.fetch_all("SELECT 1 FROM scan_archives")) == 1
    assert len(await temp_db.fetch_all("SELECT 1 FROM scan_rejections")) == 1
    return root, old


@pytest.mark.parametrize("dates", ["kept", "lost"])
async def test_a_moved_library_keeps_every_file_the_same_file_and_reads_nothing_again(
    dates: str,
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
    shutil.copytree(old, new, copy_function=shutil.copy2 if dates == "kept" else shutil.copy)
    if dates == "lost":
        # A copy that did not keep the dates, on a share that rounds them to two seconds.
        for path in (new / "Movies").rglob("*.png"):
            os.utime(path, ns=(1_700_000_002_000_000_000, 1_700_000_002_000_000_000))

    check_id = await _checked(relocations, root, old, new)
    assert relocations.get(check_id).folders[0].verdict == "go"  # type: ignore[union-attr]
    (moved,) = await relocations.apply(check_id, [root.id], go_on=False, moved_by=None)
    await scan(moved)

    assert moved.abs_path == str((new / "Movies").resolve())
    assert fingerprinted == [], "no file is opened again"
    assert await _queued(temp_db) == {}, "nothing is read or built again"
    assert await _tables(temp_db) == before


def _on_disk(top: Path) -> dict[str, tuple[bytes, int]]:
    return {
        str(path.relative_to(top)): (path.read_bytes(), path.stat().st_mtime_ns)
        for path in sorted(top.rglob("*"))
        if path.is_file()
    }


async def test_a_change_of_location_removes_renames_and_writes_no_file_at_either_place(
    library_store: LibraryStore,
    relocations: Relocations,
    temp_db: Database,
    tmp_path: Path,
    scan: Callable[[Root], Awaitable[None]],
) -> None:
    """Only the record moves: the old place keeps every file it had, and the new place is read,
    never written."""
    root, old = await _library(library_store, temp_db, tmp_path, scan)
    new = tmp_path / "new" / "Stash"
    shutil.copytree(old, new, copy_function=shutil.copy2)
    before = {"old": _on_disk(old), "new": _on_disk(new)}
    assert before["old"], "the library has files to keep"

    check_id = await _checked(relocations, root, old, new)
    (moved,) = await relocations.apply(check_id, [root.id], go_on=False, moved_by=None)
    await scan(moved)

    assert {"old": _on_disk(old), "new": _on_disk(new)} == before


async def test_without_the_check_a_copy_that_lost_its_dates_is_read_again_by_fingerprint_only(
    library_store: LibraryStore,
    temp_db: Database,
    tmp_path: Path,
    scan: Callable[[Root], Awaitable[None]],
    fingerprinted: list[str],
) -> None:
    """What the check saves: pointed at the copy with no check, every file is fingerprinted again
    (the same assets, no pass queued), which on a share is every picture copied in whole."""
    root, old = await _library(library_store, temp_db, tmp_path, scan)
    fingerprinted.clear()
    assets = await temp_db.fetch_all("SELECT id FROM assets ORDER BY id")
    new = tmp_path / "new" / "Stash"
    shutil.copytree(old, new, copy_function=shutil.copy)
    for path in (new / "Movies").rglob("*.png"):
        os.utime(path, ns=(1_700_000_002_000_000_000, 1_700_000_002_000_000_000))
    moved = await library_store.repoint_root(root.id, new / "Movies")
    assert moved is not None
    await scan(moved)
    assert await temp_db.fetch_all("SELECT id FROM assets ORDER BY id") == assets
    # Every picture through the gate and fingerprinted, the refused file refused again, and the
    # archive opened: on a share, each picture copied in whole first.
    assert sum(name.startswith("gate:") for name in fingerprinted) == 10
    assert sum(":" not in name for name in fingerprinted) >= 9
    assert "inside:album.zip" in fingerprinted
    assert await _queued(temp_db) == {}


async def test_an_empty_new_place_is_refused_and_a_partial_one_asks_first(
    library_store: LibraryStore,
    relocations: Relocations,
    temp_db: Database,
    tmp_path: Path,
    scan: Callable[[Root], Awaitable[None]],
) -> None:
    root, old = await _library(library_store, temp_db, tmp_path, scan)
    new = tmp_path / "new" / "Stash"
    (new / "Movies").mkdir(parents=True)
    check_id = await _checked(relocations, root, old, new)
    (folder,) = relocations.get(check_id).folders  # type: ignore[union-attr]
    assert folder.verdict == "refused"
    assert "none of the folder's files" in folder.said
    with pytest.raises(RelocationRefused):
        await relocations.apply(check_id, [root.id], go_on=True, moved_by=None)
    assert (await library_store.get_root(root.id)) == root, "a refusal changes nothing"

    shutil.rmtree(new)
    shutil.copytree(old, new)
    (new / "Movies" / "p0.png").unlink()
    check_id = await _checked(relocations, root, old, new)
    (folder,) = relocations.get(check_id).folders  # type: ignore[union-attr]
    assert (folder.verdict, folder.missing, folder.same) == ("some_missing", 1, 10)
    with pytest.raises(RelocationRefused):
        await relocations.apply(check_id, [root.id], go_on=False, moved_by=None)
    await relocations.apply(check_id, [root.id], go_on=True, moved_by=None)


async def test_a_check_names_the_file_it_misses_and_lists_several_but_never_one_in_hidden(
    library_store: LibraryStore,
    relocations: Relocations,
    temp_db: Database,
    access: Repository,
    tmp_path: Path,
    scan: Callable[[Root], Awaitable[None]],
) -> None:
    root, old = await _library(library_store, temp_db, tmp_path, scan)
    admin = await create_user(temp_db, role=Role.ADMIN)
    new = tmp_path / "new" / "Stash"
    shutil.copytree(old, new)
    (new / "Movies" / "p0.png").unlink()
    with (new / "Movies" / "p1.png").open("ab") as grown:
        grown.write(b"more")

    async def read(viewer: Viewer) -> tuple[Line, tuple[Group, ...]]:
        check_id = await _checked(relocations, root, old, new)
        (folder,) = relocations.get(check_id).folders  # type: ignore[union-attr]
        return await _which(access, viewer, folder)

    line, groups = await read(admin)
    assert "p0.png isn't there. Sift marks the file missing" in text_of(line)
    assert "a different size in the new location, so Sift scans" in text_of(line)
    assert [one.text for one in line if one.kind == "asset"] == ["p0.png", "p1.png"]
    assert groups == ()

    (new / "Movies" / "album.zip").unlink()
    line, (missing,) = await read(admin)
    assert "2 files aren't there." in text_of(line)
    assert missing.words == "2 files missing"
    # A ZIP file holds several of Sift's files, so its path is said and leads nowhere.
    assert {(one.text, one.kind) for one in missing.things} == {
        ("p0.png", "asset"),
        ("album.zip", None),
    }

    inside = await temp_db.fetch_one(
        "SELECT asset_id FROM asset_locations WHERE archive_rel_path IS NOT NULL"
    )
    assert inside is not None
    await access.set_asset_vault(admin, str(inside["asset_id"]), vault=True)
    # Shown as a locked tile or not at all, a file in Hidden is counted and never named.
    for reader in (admin, replace(admin, concealment=Concealment.PLACEHOLDER)):
        line, (missing,) = await read(reader)
        assert "2 files aren't there." in text_of(line)
        assert (missing.words, [one.text for one in missing.things]) == (
            "1 file missing",
            ["p0.png"],
        )
    _line, (missing,) = await read(replace(admin, show_hidden=True))
    assert missing.words == "2 files missing"


async def test_a_check_counts_every_file_it_misses_and_keeps_the_names_of_the_first_few(
    library_store: LibraryStore,
    relocations: Relocations,
    temp_db: Database,
    tmp_path: Path,
    scan: Callable[[Root], Awaitable[None]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, old = await _library(library_store, temp_db, tmp_path, scan)
    new = tmp_path / "new" / "Stash"
    shutil.copytree(old, new)
    for number in range(4):
        (new / "Movies" / "set" / f"p{number}.png").unlink()
    monkeypatch.setattr(relocation_check, "MOST_LISTED", 3)

    check_id = await _checked(relocations, root, old, new)

    (folder,) = relocations.get(check_id).folders  # type: ignore[union-attr]
    assert folder.missing == 4
    assert len(folder.missing_files) == 3


async def test_a_place_holding_other_files_of_the_same_names_and_sizes_is_refused(
    library_store: LibraryStore,
    relocations: Relocations,
    temp_db: Database,
    tmp_path: Path,
    scan: Callable[[Root], Awaitable[None]],
) -> None:
    root, old = await _library(library_store, temp_db, tmp_path, scan)
    new = tmp_path / "new" / "Stash"
    shutil.copytree(old, new)
    for path in (new / "Movies").rglob("*.png"):
        body = bytearray(path.read_bytes())
        body[-20] ^= 0xFF
        path.write_bytes(bytes(body))
    check_id = await _checked(relocations, root, old, new)
    (folder,) = relocations.get(check_id).folders  # type: ignore[union-attr]
    assert folder.sampled == 9
    assert folder.verdict == "refused"


async def test_two_library_folders_may_trade_places_and_an_overlap_changes_nothing(
    library_store: LibraryStore, tmp_path: Path
) -> None:
    one, two = tmp_path / "one", tmp_path / "two"
    one.mkdir()
    two.mkdir()
    first = await library_store.create_root(name="one", abs_path=one)
    second = await library_store.create_root(name="two", abs_path=two)

    await library_store.relocate_roots(
        {first.id: (two, RootKind.LOCAL), second.id: (one, RootKind.LOCAL)}
    )
    assert (await library_store.get_root(first.id)).abs_path == str(two.resolve())  # type: ignore[union-attr]
    assert (await library_store.get_root(second.id)).abs_path == str(one.resolve())  # type: ignore[union-attr]

    (two / "inside").mkdir()
    with pytest.raises(RootOverlap):
        await library_store.relocate_roots(
            {first.id: (two, RootKind.LOCAL), second.id: (two / "inside", RootKind.LOCAL)}
        )
    assert (await library_store.get_root(second.id)).abs_path == str(one.resolve())  # type: ignore[union-attr]
    with pytest.raises(LibraryError, match=r"That library folder isn't in your library anymore\."):
        await library_store.relocate_roots({new_id(): (two, RootKind.LOCAL)})


async def test_only_the_folders_under_the_old_start_are_offered_and_hidden_ones_only_when_open(
    library_store: LibraryStore, tmp_path: Path
) -> None:
    for name in ("a", "b", "elsewhere"):
        (tmp_path / ("stash" if name != "elsewhere" else "other") / name).mkdir(parents=True)
    a = await library_store.create_root(name="a", abs_path=tmp_path / "stash" / "a")
    b = await library_store.create_root(name="b", abs_path=tmp_path / "stash" / "b")
    await library_store.create_root(name="x", abs_path=tmp_path / "other" / "elsewhere")
    roots = await library_store.roots()

    planned = relocating.plan(roots, str(tmp_path / "stash"), str(tmp_path / "nas"), hidden=set())
    assert {one.root.id: one.new_path for one in planned} == {
        a.id: tmp_path / "nas" / "a",
        b.id: tmp_path / "nas" / "b",
    }
    hidden = relocating.plan(roots, str(tmp_path / "stash"), str(tmp_path / "nas"), hidden={b.id})
    assert [one.root.id for one in hidden] == [a.id]
    with pytest.raises(RelocationRefused):
        relocating.plan(roots, "not/a/full/path", str(tmp_path), hidden=set())


async def test_the_change_is_kept_on_record_for_taking_it_back(
    library_store: LibraryStore,
    relocations: Relocations,
    temp_db: Database,
    tmp_path: Path,
    scan: Callable[[Root], Awaitable[None]],
) -> None:
    root, old = await _library(library_store, temp_db, tmp_path, scan)
    new = tmp_path / "new" / "Stash"
    shutil.copytree(old, new, copy_function=shutil.copy2)
    assert await relocations.last() is None
    check_id = await _checked(relocations, root, old, new)
    await relocations.apply(check_id, [root.id], go_on=False, moved_by=None)
    last = await relocations.last()
    assert last is not None
    assert (last.from_start, last.to_start, last.roots) == (str(old), str(new), (root.id,))

    # Taking it back is a change the other way, checked like any other.
    back = await _checked(relocations, (await library_store.get_root(root.id)), new, old)  # type: ignore[arg-type]
    (moved,) = await relocations.apply(back, [root.id], go_on=False, moved_by=None)
    assert moved.abs_path == str((old / "Movies").resolve())


async def test_a_running_scan_of_the_folder_holds_the_change(
    library_store: LibraryStore,
    relocations: Relocations,
    temp_db: Database,
    tmp_path: Path,
    scan: Callable[[Root], Awaitable[None]],
    context_for: Context,
) -> None:
    root, old = await _library(library_store, temp_db, tmp_path, scan)
    new = tmp_path / "new" / "Stash"
    shutil.copytree(old, new, copy_function=shutil.copy2)
    check_id = await _checked(relocations, root, old, new)
    await context_for(jobs.SCAN, {"root_id": root.id})
    with pytest.raises(RelocationRefused, match="scan"):
        await relocations.apply(check_id, [root.id], go_on=False, moved_by=None)


async def test_a_folder_of_the_folder_changing_location_holds_the_change(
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
    await temp_db.execute(
        "INSERT INTO folder_transfers (id, folder_id, from_root_id, from_rel_path, to_root_id,"
        " to_abs_path, step, started_at, updated_at) VALUES ('t', 'f', ?, 'a', 'elsewhere', ?,"
        " 'copying', 0, 0)",
        (root.id, str(tmp_path / "elsewhere")),
    )
    with pytest.raises(RelocationRefused, match="is still moving"):
        await relocations.apply(check_id, [root.id], go_on=False, moved_by=None)
    assert (await library_store.get_root(root.id)).abs_path == root.abs_path  # type: ignore[union-attr]


async def test_an_existing_library_gains_the_record_of_changes_and_the_step_runs_twice_safely(
    temp_db: Database,
) -> None:
    """Versions 5 and 6 of the scan memory, on a library made before them, and again over
    themselves: the record of changes, and what a change still owes."""
    # A library at version 4 holds everything up to it: later steps index those tables.
    await temp_db.execute("CREATE TABLE IF NOT EXISTS library_roots (id TEXT PRIMARY KEY)")
    async with temp_db.write() as connection:
        await initialize_scan_memory(connection, on_disk=0)
    await temp_db.execute("DROP TABLE IF EXISTS library_root_moves_owed")
    await temp_db.execute("DROP TABLE IF EXISTS library_root_moves")
    for _ in range(2):
        async with temp_db.write() as connection:
            await initialize_scan_memory(connection, on_disk=4)
    assert await temp_db.fetch_all("SELECT * FROM library_root_moves") == []
    assert await temp_db.fetch_all("SELECT * FROM library_root_moves_owed") == []
    await temp_db.execute("DROP TABLE library_root_moves_owed")
    async with temp_db.write() as connection:
        await initialize_scan_memory(connection, on_disk=5)
    assert await temp_db.fetch_all("SELECT * FROM library_root_moves_owed") == []


def _folder(**facts: object) -> FolderCheck:
    folder = FolderCheck(root_id="r", name="Films", old_path=Path("old"), new_path=Path("new"))
    folder.state = "done"
    for key, value in facts.items():
        setattr(folder, key, value)
    return folder


@pytest.mark.parametrize(
    ("facts", "verdict", "words"),
    [
        ({"state": "listing"}, None, "Checking"),
        ({"state": "canceled"}, None, "Not checked."),
        (
            {"unreadable": True},
            "refused",
            "Sift couldn't open the new location, so the folder's location didn't change. Check the path and the permissions.",
        ),
        (
            {"known": 4, "same": 4, "sample_differs": 1},
            "refused",
            "match the folder's files, so the folder's location didn't change.",
        ),
        (
            {"known": 4, "same": 4, "sample_differs": 2},
            "refused",
            "match the folder's files, so the folder's location didn't change.",
        ),
        ({"known": 4, "same": 1, "missing": 3}, "refused", "only 1 of the folder's 4 files"),
        ({"known": 4, "same": 4}, "go", "All 4 files are in the new location."),
        ({"known": 1, "same": 1, "unknown": 1}, "go", "1 file at the new location is new to Sift."),
        ({"known": 4, "same": 4, "unknown": 2}, "go", "2 files at the new location are new"),
        (
            {"known": 4, "same": 3, "missing": 1},
            "some_missing",
            "1 file isn't there. Sift marks the file",
        ),
        (
            {"known": 5, "same": 3, "missing": 2},
            "some_missing",
            "2 files aren't there. Sift marks the files",
        ),
        (
            {"known": 4, "same": 3, "other_size": 1},
            "some_missing",
            "a different size in the new location, so Sift scans",
        ),
        (
            {"known": 5, "same": 3, "other_size": 2},
            "some_missing",
            "a different size in the new location, so Sift scans",
        ),
        ({"known": 1, "same": 1}, "go", "The folder's only file is in the new location."),
        ({"known": 4, "same": 3, "missing": 1}, "some_missing", "the missing file turns up."),
        ({}, "go", "Sift doesn't have any files from the folder."),
    ],
)
def test_each_result_is_said_in_plain_words(
    facts: dict[str, object], verdict: str | None, words: str
) -> None:
    folder = _folder(**facts)
    assert folder.verdict == verdict
    assert words in folder.said


async def test_a_check_is_refused_nothing_and_canceled_folders_are_not_checked(
    library_store: LibraryStore,
    relocations: Relocations,
    temp_db: Database,
    tmp_path: Path,
    scan: Callable[[Root], Awaitable[None]],
) -> None:
    root, old = await _library(library_store, temp_db, tmp_path, scan)
    new = tmp_path / "new" / "Stash"
    shutil.copytree(old, new)
    with pytest.raises(
        RelocationRefused, match=r"There aren't any library folders in the old location\."
    ):
        await relocations.start([], old_start=str(old), new_start=str(new))
    with pytest.raises(RelocationRefused, match="the same"):
        relocating.plan([root], str(old), str(old), hidden=set())
    assert relocations.cancel("nothing") is False

    # The old place may be the library folder itself.
    planned = relocating.plan([root], str(old / "Movies"), str(new / "Movies"), hidden=set())
    assert [one.new_path for one in planned] == [new / "Movies"]
    check = await relocations.start(planned, old_start=str(old), new_start=str(new))
    assert relocations.cancel(check.id) is True
    await relocations.close()
    assert check.state == "canceled"
    assert check.folders[0].said == "Not checked."
    with pytest.raises(RelocationRefused, match="Wait for the check"):
        await relocations.apply(check.id, [root.id], go_on=True, moved_by=None)
    with pytest.raises(
        RelocationRefused, match=r"That check expired\. Check the new location again\."
    ):
        await relocations.apply("nothing", [root.id], go_on=True, moved_by=None)

    # Only a few are kept; an older one is stopped and let go.
    for _ in range(5):
        await relocations.start(planned, old_start=str(old), new_start=str(new))
    await relocations.close()
    assert relocations.get(check.id) is None

    done = await _checked(relocations, root, old, new)
    with pytest.raises(RelocationRefused, match="at least one"):
        await relocations.apply(done, ["someone-else"], go_on=True, moved_by=None)
    # The new place went between the check and the change: nothing changes.
    shutil.rmtree(new)
    with pytest.raises(RelocationRefused):
        await relocations.apply(done, [root.id], go_on=True, moved_by=None)
    assert await library_store.get_root(root.id) == root


async def test_a_place_that_will_not_list_or_open_is_said_and_a_stop_is_heeded(
    library_store: LibraryStore,
    relocations: Relocations,
    temp_db: Database,
    tmp_path: Path,
    scan: Callable[[Root], Awaitable[None]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, old = await _library(library_store, temp_db, tmp_path, scan)
    nowhere = tmp_path / "nowhere"
    check_id = await _checked(relocations, root, old, nowhere)
    (folder,) = relocations.get(check_id).folders  # type: ignore[union-attr]
    assert folder.unreadable
    assert folder.verdict == "refused"

    new = tmp_path / "new" / "Stash"
    shutil.copytree(old, new)
    with (new / "Movies" / "p0.png").open("ab") as grown:
        grown.write(b"more")
    # Files that would not open are not evidence either way, and a folder that would not list
    # is passed over.
    real_listings = relocation_check._listings  # type: ignore[attr-defined]

    def with_a_shut_folder(
        place: Path, width: int, *, moved: object = None
    ) -> Iterator[tuple[Path, object]]:
        yield place / "shut", _Listing(None, error=OSError("shut"))
        yield from real_listings(place, width)

    def unopenable(path: Path, size: int) -> str:
        raise OSError("gone")

    monkeypatch.setattr(relocation_check, "_listings", with_a_shut_folder)
    monkeypatch.setattr(relocation_check, "_identity_settled", unopenable)
    await temp_db.execute(
        "UPDATE assets SET identity_version = 0 WHERE id = (SELECT asset_id FROM asset_locations "
        "WHERE archive_rel_path IS NULL LIMIT 1)"
    )
    check_id = await _checked(relocations, root, old, new)
    (folder,) = relocations.get(check_id).folders  # type: ignore[union-attr]
    assert (folder.other_size, folder.sampled, folder.verdict) == (1, 0, "some_missing")

    # A stop before the listing, and one while files are opened, leave the folder not checked.
    stop = threading.Event()
    stop.set()
    stopped = FolderCheck(root_id=root.id, name="Movies", old_path=old, new_path=new / "Movies")
    await relocation_check._check_folder(temp_db, library_store, stopped, stop)
    assert stopped.state == "listing"

    async def stopped_while_opening(
        folder: FolderCheck, known: object, stop: threading.Event
    ) -> None:
        stop.set()

    real_sample = relocation_check._sample
    monkeypatch.setattr(relocation_check, "_sample", stopped_while_opening)
    check_id = await _checked(relocations, root, old, new)
    assert relocations.get(check_id).state == "canceled"  # type: ignore[union-attr]

    folder = FolderCheck(root_id=root.id, name="Movies", old_path=old, new_path=new / "Movies")
    folder.seen = {"p1.png": (1, 1)}
    await real_sample(folder, relocation_check.Known(identities={"p1.png": "x"}), stop)
    assert folder.sampled == 0
