# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file another program moved is at its new place alone, and its History says where it went."""

from __future__ import annotations

import shutil
from dataclasses import replace
from functools import partial
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from sift.kernel.access import Repository, Role, Viewer
from sift.kernel.access.history import history_of_asset
from sift.kernel.config import get_settings
from sift.kernel.content import ContentStore, LibraryStore, Root
from sift.kernel.content.kept_from import kept_from_somebody
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.jobs.registry import registered_handlers
from sift.main import create_app
from sift.slices.library_roots import jobs
from sift.slices.library_roots.tests import test_moved_files
from sift.slices.library_roots.tests.test_moved_files import TAKEN, Scan, everywhere, put
from sift.slices.library_roots.tests.test_read_once import _OPENED
from sift.slices.organize import moved_outside
from sift.testing.fixtures import create_user, hide
from sift.testing.logs import uncached_log

pytestmark = pytest.mark.integration

share = test_moved_files.share
scan = test_moved_files.scan

NAME = "beach.jpg"


@pytest.fixture
async def admin(temp_db: Database) -> Viewer:
    return await create_user(temp_db, role=Role.ADMIN)


@pytest.fixture
async def library(share: object, admin: Viewer, scan: Scan, root_path: Path) -> Path:
    """One file in `a`, and a file that stays in each of three folders."""
    put(root_path / "a" / NAME)
    for n, folder in enumerate("abc"):
        put(root_path / folder / "stays.jpg", more=bytes([n]) * (n + 1))
    await scan()
    _OPENED.clear()
    return root_path


def move(root_path: Path, was: str, now: str) -> None:
    (root_path / was / NAME).rename(root_path / now / NAME)


async def places(temp_db: Database) -> dict[str, str]:
    """Where the file is recorded, and whether it is said to be there."""
    found = await everywhere(temp_db)
    return {path: status for path, (_, status) in found.items() if path.endswith(NAME)}


async def the_file(temp_db: Database) -> str:
    row = await temp_db.fetch_one(
        "SELECT asset_id FROM asset_locations WHERE filename = ?", (NAME,)
    )
    assert row is not None
    return str(row["asset_id"])


async def test_a_file_moved_twice_is_at_its_last_place_and_its_history_says_both_moves(
    library: Path,
    scan: Scan,
    temp_db: Database,
    access: Repository,
    admin: Viewer,
    content_store: ContentStore,
    root: Root,
) -> None:
    before = await content_store.location_at(root.id, f"a/{NAME}")
    assert before is not None
    for was, now in ("ab", "bc"):
        move(library, was, now)
        await scan(now)
        await scan(was)
    await scan()

    assert _OPENED == []
    assert await places(temp_db) == {f"c/{NAME}": "present"}
    after = await content_store.location_at(root.id, f"c/{NAME}")
    assert after is not None
    assert (after.id, after.asset_id) == (before.id, before.asset_id)
    lines = await history_of_asset(temp_db, access, admin, after.asset_id)
    assert [one.what for one in lines if one.kind == "moved"] == [
        f"{NAME} was moved to b",
        f"{NAME} was moved to c",
    ]
    assert next(one.what for one in lines if one.kind == "added").endswith("a")


async def test_a_file_moved_and_moved_back_is_at_its_first_place_alone(
    library: Path, scan: Scan, temp_db: Database
) -> None:
    for was, now in ("ab", "ba"):
        move(library, was, now)
        await scan(now)
        await scan(was)
    assert await places(temp_db) == {f"a/{NAME}": "present"}
    assert _OPENED == []


async def test_a_real_second_copy_keeps_its_place_when_the_other_one_moves(
    library: Path, scan: Scan, temp_db: Database
) -> None:
    shutil.copy2(library / "a" / NAME, library / "b" / NAME)
    await scan("b")
    move(library, "a", "c")
    await scan("c")
    assert await places(temp_db) == {f"b/{NAME}": "present", f"c/{NAME}": "present"}


async def test_a_copy_whose_first_place_still_holds_it_is_not_a_move(
    library: Path, scan: Scan, temp_db: Database
) -> None:
    shutil.copy2(library / "a" / NAME, library / "b" / NAME)
    await scan("b")
    assert await places(temp_db) == {f"a/{NAME}": "present", f"b/{NAME}": "present"}
    assert await temp_db.fetch_all("SELECT id FROM file_moves") == []


@pytest.mark.parametrize("how", ["away", "empty"])
async def test_a_file_whose_old_library_folder_does_not_answer_keeps_its_place_there(
    how: str,
    library: Path,
    scan: Scan,
    temp_db: Database,
    library_store: LibraryStore,
    content_store: ContentStore,
    tmp_path: Path,
) -> None:
    """A drive unplugged, and one whose mount point is left empty."""
    drive = tmp_path / "drive"
    put(drive / NAME)
    second = await library_store.create_root(name="Drive", abs_path=drive)
    await content_store.add_location(
        asset_id=await the_file(temp_db),
        root_id=second.id,
        rel_path=NAME,
        size_bytes=(drive / NAME).stat().st_size,
        mtime=TAKEN,
    )
    shutil.rmtree(drive)
    if how == "empty":
        drive.mkdir()
    shutil.copy2(library / "a" / NAME, library / "b" / NAME)

    await scan("b")

    assert await places(temp_db) == {
        f"a/{NAME}": "present",
        f"b/{NAME}": "present",
        NAME: "present",
    }
    assert await temp_db.fetch_all("SELECT id FROM file_moves") == []


async def leftovers(content_store: ContentStore, root: Root, asset_id: str, *folders: str) -> None:
    """The places an earlier version left missing behind a file it placed without a read."""
    here = (await content_store.locations(asset_id))[0]
    for folder in folders:
        old = await content_store.add_location(
            asset_id=asset_id,
            root_id=root.id,
            rel_path=f"{folder}/{NAME}",
            size_bytes=here.size_bytes,
            mtime=here.mtime,
        )
        await content_store.mark_missing(old.id)


async def test_the_next_move_takes_the_places_an_earlier_version_left_behind(
    library: Path, scan: Scan, temp_db: Database, content_store: ContentStore, root: Root
) -> None:
    await leftovers(content_store, root, await the_file(temp_db), "b", "c")
    (library / "d").mkdir()
    move(library, "a", "d")
    await scan("d")
    assert await places(temp_db) == {f"d/{NAME}": "present"}
    row = await temp_db.fetch_one("SELECT from_rel_path FROM file_moves")
    assert row is not None
    assert row["from_rel_path"] == f"a/{NAME}"


async def test_a_scan_ends_no_file_with_every_place_missing(
    library: Path, scan: Scan, temp_db: Database, content_store: ContentStore, root: Root
) -> None:
    """It cannot be told from a file somebody moved out of the library for a while."""
    asset_id = await the_file(temp_db)
    await leftovers(content_store, root, asset_id, "b")
    (library / "a" / NAME).unlink()
    await scan()
    assert await places(temp_db) == {f"a/{NAME}": "missing", f"b/{NAME}": "missing"}
    # Back anywhere, it is the same file, there alone.
    (library / "d").mkdir()
    put(library / "d" / NAME)
    await scan("d")
    assert await places(temp_db) == {f"d/{NAME}": "present"}
    assert await the_file(temp_db) == asset_id


async def folder_id(library_store: LibraryStore, root: Root, rel_path: str) -> str:
    return (await library_store.upsert_folder(root.id, rel_path)).id


async def test_a_file_moved_out_of_a_hidden_folder_stays_hidden(
    library: Path,
    scan: Scan,
    temp_db: Database,
    access: Repository,
    admin: Viewer,
    library_store: LibraryStore,
    root: Root,
) -> None:
    """Another program's move shows nobody a file that was kept from them."""
    asset_id = await the_file(temp_db)
    await hide(temp_db, "folder", await folder_id(library_store, root, "a"), admin.id)
    move(library, "a", "b")
    await scan()
    assert await places(temp_db) == {f"a/{NAME}": "missing", f"b/{NAME}": "present"}
    assert await access.open_asset(admin, asset_id) is None
    assert await access.open_asset(replace(admin, show_hidden=True), asset_id) is not None


@pytest.mark.parametrize("secret", ["a", "b"])
async def test_a_move_line_never_names_a_hidden_folder_while_hidden_is_shut(
    secret: str,
    library: Path,
    scan: Scan,
    temp_db: Database,
    access: Repository,
    admin: Viewer,
    library_store: LibraryStore,
    root: Root,
) -> None:
    where = library / f"{secret}-private"
    (library / secret).rename(where)
    await scan()
    folders = {"a": "a", "b": "b", "c": "c", secret: where.name}
    await hide(temp_db, "folder", await folder_id(library_store, root, where.name), admin.id)
    for was, now in ("ab", "bc"):
        move(library, folders[was], folders[now])
        await scan(folders[now])
    asset_id = await the_file(temp_db)

    shut = [one.what for one in await history_of_asset(temp_db, access, admin, asset_id)]
    unlocked = replace(admin, show_hidden=True)
    opened = [one.what for one in await history_of_asset(temp_db, access, unlocked, asset_id)]

    assert len(shut) == len(opened) == 3
    assert not any(where.name in line for line in shut), shut
    assert any(where.name in line for line in opened), opened


async def set_grant(temp_db: Database, user_id: str, folder: str, effect: str) -> None:
    await temp_db.execute("DELETE FROM acl_grants WHERE object_id = ?", (folder,))
    await temp_db.execute(
        "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
        " VALUES (?, 'folder', ?, ?, ?, 0)",
        (new_id(), folder, user_id, effect),
    )


async def test_only_a_place_that_keeps_the_file_from_somebody_is_kept(
    library: Path,
    temp_db: Database,
    library_store: LibraryStore,
    content_store: ContentStore,
    root: Root,
) -> None:
    guest = await create_user(temp_db, role=Role.GUEST)
    was = await content_store.location_at(root.id, f"a/{NAME}")
    assert was is not None
    a, b = [await folder_id(library_store, root, one) for one in "ab"]

    async def kept() -> bool:
        async with temp_db.write() as connection:
            found = await kept_from_somebody(connection, [was.id], root_id=root.id, folder_id=b)
        return found == {was.id}

    assert not await kept()
    await set_grant(temp_db, guest.id, a, "share")
    assert not await kept(), "a folder that showed the file keeps it from nobody"
    await set_grant(temp_db, guest.id, a, "restrict")
    assert await kept()
    await set_grant(temp_db, guest.id, b, "restrict")
    assert not await kept(), "the new folder keeps it from the same person"


async def test_a_scan_says_how_many_files_it_opened_and_how_many_it_placed(
    library: Path, scan: Scan, monkeypatch: pytest.MonkeyPatch
) -> None:
    move(library, "a", "b")
    put(library / "b" / "harbor.jpg", more=b"new")
    uncached_log(monkeypatch, jobs)
    with capture_logs() as logs:
        await scan("b")
    (said,) = [one for one in logs if one["event"] == "library.scan_read"]
    assert (said["files"], said["read"], said["settled_unread"]) == (3, 1, 1)


def test_the_application_hands_the_scan_the_organizers_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clean_handlers: None
) -> None:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    with TestClient(create_app()):
        handler = registered_handlers()[jobs.SCAN]
    get_settings.cache_clear()
    assert isinstance(handler, partial)
    assert handler.keywords["record_move"] is moved_outside
