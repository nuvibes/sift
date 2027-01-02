# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sqlite3
import threading
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import db_library
from sift.kernel.config import Settings
from sift.kernel.content import LibraryStore
from sift.kernel.db import Database
from sift.kernel.long_paths import listed
from sift.slices.backup import naming
from sift.slices.backup import packing as backup_packing
from sift.slices.backup import service as backup_service
from sift.slices.backup import sizes as carried_sizes
from sift.slices.backup.naming import (
    filename_for,
    is_backup_filename,
    moment_in_name,
    the_backup_from,
)
from sift.slices.backup.service import (
    FOLDER_KEY,
    INCLUDE_DETECTED_KEY,
    KEEP_KEY,
    BackupService,
    DestinationRefused,
)
from sift.slices.backup.tests.conftest import a_full_path, database_in
from sift.slices.settings_hub import SettingsService
from sift.testing.eventually import EVENTUALLY_SECONDS
from sift.testing.fixtures import Actors, FakeClock
from sift.testing.tools import POSIX_ONLY

pytestmark = pytest.mark.anyio

NO_PERIODS = {"backup.keep_daily": 1, "backup.keep_weekly": 0, "backup.keep_monthly": 0}


def rows_in(path: Path, sql: str) -> list[tuple[object, ...]]:
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return list(connection.execute(sql))
    finally:
        connection.close()


def saw_nothing(path: Path, sql: str) -> bool:
    try:
        return rows_in(path, sql) == []
    except sqlite3.OperationalError:
        return True


async def test_an_export_taken_from_a_wal_database_holds_the_newest_writes(
    backup: BackupService, prepared_db: Database, tmp_path: Path
) -> None:
    # quirk: SQLite's VACUUM INTO checkpoints the database it reads, so a plain copy taken after it has caught up
    await prepared_db.execute(
        "INSERT INTO tags (id, name, created_at) VALUES ('01T', 'written-just-now', 1)"
    )

    naive = tmp_path / "naive-copy.sqlite3"
    shutil.copyfile(prepared_db.path, naive)

    exported = tmp_path / "export.sqlite3"
    await backup.export_to(exported)

    assert rows_in(database_in(exported), "SELECT name FROM tags") == [("written-just-now",)]
    assert saw_nothing(naive, "SELECT name FROM tags"), (
        "a plain copy of this database saw the new row, so this test can no longer tell a "
        "snapshot from a copy: it has stopped proving anything"
    )


async def test_a_copy_is_one_moment_and_never_holds_the_writer(
    backup: BackupService,
    prepared_db: Database,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await prepared_db.execute(
        "CREATE TABLE burst (id INTEGER PRIMARY KEY, batch INTEGER, pad BLOB)"
    )
    async with prepared_db.write() as connection:
        await connection.executemany(
            "INSERT INTO burst (batch, pad) VALUES (-1, ?)", [(os.urandom(1024),)] * 20_000
        )
    copying = asyncio.Event()
    in_copy = threading.Event()
    wrote_in_copy = threading.Event()
    real = db_library.vacuum_into

    def copied(database: Path, target: Path) -> None:
        in_copy.set()
        wrote_in_copy.wait(EVENTUALLY_SECONDS)
        try:
            real(database, target)
        finally:
            in_copy.clear()

    monkeypatch.setattr(backup_service, "vacuum_into", copied)

    async def writing() -> None:
        batch = 0
        while copying.is_set():
            async with prepared_db.write() as connection:
                await connection.executemany(
                    "INSERT INTO burst (batch, pad) VALUES (?, x'00')", [(batch,)] * 10
                )
            if in_copy.is_set():
                wrote_in_copy.set()
            batch += 1
            await asyncio.sleep(0)

    writer = asyncio.create_task(writing())
    target = tmp_path / "moment.sqlite3"
    copying.set()
    try:
        await backup.snapshot_into(target)
    finally:
        copying.clear()
        await writer
    assert wrote_in_copy.is_set(), "no write ran while the library was copied"
    copy = sqlite3.connect(target)
    try:
        counts = copy.execute(
            "SELECT count(*) FROM burst WHERE batch >= 0 GROUP BY batch"
        ).fetchall()
    finally:
        copy.close()
    assert all(count == 10 for (count,) in counts), "a write was copied in part"


async def test_a_copy_that_fails_its_check_is_never_kept(
    backup: BackupService, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "sift.kernel.db_damage.QuickCheck.run", lambda _check: ["row 7 missing from index"]
    )
    destination = tmp_path / "export.zip"
    with pytest.raises(backup_service.SnapshotDamaged):
        await backup.export_to(destination)
    assert not destination.exists()
    assert not list(tmp_path.glob("*.snapshot"))


async def test_an_export_refuses_to_write_over_a_file_that_is_already_there(
    backup: BackupService, tmp_path: Path
) -> None:
    destination = tmp_path / "export.zip"
    await backup.export_to(destination)

    with pytest.raises(FileExistsError):
        await backup.export_to(destination)


async def test_the_export_carries_no_media_bytes(
    backup: BackupService, prepared_db: Database, tmp_path: Path
) -> None:
    marker = b"THIS-IS-MEDIA-CONTENT-NOT-METADATA"
    media = tmp_path / "clip.mp4"
    media.write_bytes(marker + b"\x00" * (4 * 1024 * 1024))

    await prepared_db.execute(
        "INSERT INTO assets (id, identity, media_type, added_at) VALUES ('01A', 'digest', 'video', 1)"
    )
    await prepared_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES ('01R', 'r', ?, 1)",
        (str(tmp_path),),
    )
    await prepared_db.execute(
        "INSERT INTO asset_locations "
        "(id, asset_id, root_id, rel_path, filename, first_seen_at, last_seen_at) "
        "VALUES ('01L', '01A', '01R', 'clip.mp4', 'clip.mp4', 1, 1)"
    )

    exported = tmp_path / "export.sqlite3"
    await backup.export_to(exported)

    assert marker not in exported.read_bytes()
    assert exported.stat().st_size < media.stat().st_size
    assert rows_in(database_in(exported), "SELECT filename FROM asset_locations") == [("clip.mp4",)]


async def test_the_export_says_what_wrote_it(backup: BackupService, tmp_path: Path) -> None:
    exported = tmp_path / "export.zip"
    await backup.export_to(exported)

    with zipfile.ZipFile(exported) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    assert manifest["format"] == 2
    assert manifest["app_version"]
    assert manifest["carried"] == ["faces/references", "covers"]
    stamped = rows_in(
        database_in(exported), "SELECT format_version, app_version FROM backup_manifest"
    )
    assert len(stamped) == 1
    assert stamped[0][0] == 2
    assert stamped[0][1]


async def test_the_export_carries_the_folders_nothing_can_rebuild(
    backup: BackupService,
    settings: Settings,
    tmp_path: Path,
    preferences: SettingsService,
    actors: Actors,
) -> None:
    reference = settings.data_dir / "faces" / "references" / "01P" / "01R.jpg"
    reference.parent.mkdir(parents=True)
    reference.write_bytes(b"REFERENCE-FACE")
    cover = settings.cache_dir / "covers" / "01U.jpg"
    cover.parent.mkdir(parents=True)
    cover.write_bytes(b"UPLOADED-COVER")
    detected = settings.data_dir / "faces" / "detected" / "01T.jpg"
    detected.parent.mkdir(parents=True)
    detected.write_bytes(b"DETECTED-FACE")

    exported = tmp_path / "export.zip"
    await backup.export_to(exported)
    with zipfile.ZipFile(exported) as archive:
        names = set(archive.namelist())
    assert "faces/references/01P/01R.jpg" in names
    assert "covers/01U.jpg" in names
    assert not any(name.startswith("faces/detected/") for name in names), "not unless asked"

    await preferences.apply(actors.admin, {INCLUDE_DETECTED_KEY: True})
    asked = tmp_path / "asked.zip"
    await backup.export_to(asked)
    with zipfile.ZipFile(asked) as archive:
        assert "faces/detected/01T.jpg" in set(archive.namelist())
    await backup.contents()
    await backup.sizes.settled()
    told = await backup.contents()
    assert [(one["name"], one["files"], one["included"]) for one in told] == [
        ("faces/references", 1, True),
        ("covers", 1, True),
        ("faces/detected", 1, True),
    ]


async def test_a_picture_taken_away_while_the_screen_measures_is_left_out_not_a_failure(
    backup: BackupService, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    detected = settings.data_dir / "faces" / "detected" / "01P"
    detected.mkdir(parents=True)
    (detected / "01K.jpg").write_bytes(b"KEPT-FACE")
    (detected / "01G.jpg").write_bytes(b"GONE")
    sized = carried_sizes._entry_size

    def sized_unless_taken(entry: os.DirEntry[str]) -> int:
        if entry.name == "01G.jpg":
            raise FileNotFoundError(entry.path)
        return sized(entry)

    monkeypatch.setattr(carried_sizes, "_entry_size", sized_unless_taken)

    backup.sizes.ask()
    await backup.sizes.settled()
    told = {one["name"]: (one["files"], one["bytes"]) for one in await backup.contents()}

    assert told["faces/detected"] == (1, len(b"KEPT-FACE"))


async def test_the_default_destination_is_a_folder_sift_owns(
    backup: BackupService, settings: Settings
) -> None:
    assert await backup.destination() == settings.data_dir / "backups"
    assert (settings.data_dir / "backups").is_dir()


async def test_a_chosen_folder_inside_the_media_area_is_used(
    backup: BackupService, preferences: SettingsService, elsewhere: Path, actors: Actors
) -> None:
    await preferences.apply(actors.admin, {FOLDER_KEY: str(elsewhere)})
    assert await backup.destination() == elsewhere.resolve()


async def test_a_chosen_folder_is_granted_on_its_first_use(
    backup: BackupService,
    preferences: SettingsService,
    prepared_db: Database,
    settings: Settings,
    tmp_path: Path,
    actors: Actors,
) -> None:
    outside = tmp_path / "not-media"
    outside.mkdir()
    await preferences.apply(actors.admin, {FOLDER_KEY: str(outside)})

    assert await backup.destination() == outside.resolve()
    granted = [Path(grant.abs_path) for grant in await LibraryStore(prepared_db, settings).grants()]
    assert any(outside.resolve() == one or one in outside.resolve().parents for one in granted)


async def test_the_check_on_a_folder_makes_no_grant(
    backup: BackupService, prepared_db: Database, settings: Settings, tmp_path: Path
) -> None:
    chosen = tmp_path / "drive-d" / "sift-backups"
    chosen.mkdir(parents=True)
    store = LibraryStore(prepared_db, settings)
    before = len(await store.grants())

    assert await backup.resolve_folder(str(chosen)) == chosen.resolve()
    assert len(await store.grants()) == before
    assert await backup.resolve_folder(str(chosen), ensuring=True) == chosen.resolve()
    assert len(await store.grants()) == before + 1


async def test_a_folder_inside_a_library_is_refused(
    backup: BackupService, prepared_db: Database, settings: Settings, tmp_path: Path
) -> None:
    given = tmp_path / "drive-d"
    library = given / "videos"
    (library / "sift-backups").mkdir(parents=True)
    store = LibraryStore(prepared_db, settings)
    await store.grant(given)
    await store.create_root(name="Videos", abs_path=library)

    with pytest.raises(DestinationRefused, match="part of your library"):
        await backup.resolve_folder(str(library / "sift-backups"))
    beside = given / "sift-backups"
    beside.mkdir()
    assert await backup.resolve_folder(str(beside)) == beside.resolve()


async def test_a_folder_reached_by_climbing_out_of_the_media_area_is_refused(
    backup: BackupService, settings: Settings
) -> None:
    with pytest.raises(DestinationRefused):
        await backup.resolve_folder(str(settings.data_dir.parent / "media" / ".." / "data"))


async def test_a_folder_that_is_not_there_is_refused(
    backup: BackupService, settings: Settings
) -> None:
    with pytest.raises(DestinationRefused):
        await backup.resolve_folder(str(settings.data_dir.parent / "media" / "unmounted"))


@POSIX_ONLY
async def test_a_folder_that_cannot_be_written_to_is_refused(
    backup: BackupService, elsewhere: Path
) -> None:
    elsewhere.chmod(0o500)
    try:
        with pytest.raises(DestinationRefused):
            await backup.resolve_folder(str(elsewhere))
    finally:
        elsewhere.chmod(0o700)


async def test_rotation_keeps_exactly_the_last_n(
    backup: BackupService,
    preferences: SettingsService,
    fake_clock: FakeClock,
    elsewhere: Path,
    actors: Actors,
) -> None:
    await preferences.apply(actors.admin, {FOLDER_KEY: str(elsewhere), KEEP_KEY: 3, **NO_PERIODS})

    written = []
    for _ in range(5):
        written.append(await backup.run_scheduled())
        fake_clock.advance(24 * 3600)

    survivors = sorted(entry.name for entry in elsewhere.iterdir())
    assert survivors == sorted(path.name for path in written[2:])


async def test_the_plan_names_what_the_run_writes_and_deletes_and_does_neither(
    backup: BackupService,
    preferences: SettingsService,
    fake_clock: FakeClock,
    elsewhere: Path,
    actors: Actors,
) -> None:
    await preferences.apply(actors.admin, {FOLDER_KEY: str(elsewhere), KEEP_KEY: 2, **NO_PERIODS})
    written = [await backup.run_scheduled()]
    fake_clock.advance(24 * 3600)
    written.append(await backup.run_scheduled())
    fake_clock.advance(24 * 3600)
    before = sorted(entry.name for entry in elsewhere.iterdir())

    planned = await backup.plan()
    assert sorted(entry.name for entry in elsewhere.iterdir()) == before
    assert planned.drop == (written[0],)

    assert await backup.run_scheduled() == planned.file
    assert sorted(entry.name for entry in elsewhere.iterdir()) == sorted(
        [written[1].name, planned.file.name]
    )


async def test_the_plan_of_the_default_folder_makes_no_folder(
    backup: BackupService, settings: Settings
) -> None:
    planned = await backup.plan()
    assert planned.drop == ()
    assert not (settings.data_dir / "backups").exists()


async def test_rotation_never_touches_a_file_this_feature_did_not_write(
    backup: BackupService,
    preferences: SettingsService,
    fake_clock: FakeClock,
    elsewhere: Path,
    actors: Actors,
) -> None:
    stranger = elsewhere / "holiday-photos.zip"
    stranger.write_bytes(b"not a backup")
    lookalike = elsewhere / "sift-backup-notes.txt"
    lookalike.write_text("also not a backup")

    await preferences.apply(actors.admin, {FOLDER_KEY: str(elsewhere), KEEP_KEY: 1, **NO_PERIODS})
    for _ in range(3):
        await backup.run_scheduled()
        fake_clock.advance(24 * 3600)

    assert stranger.is_file()
    assert lookalike.is_file()
    mine = await backup.library_mark()
    assert len([e for e in elsewhere.iterdir() if is_backup_filename(e.name, library=mine)]) == 1


_MINE = "0123456789ab"
_THEIRS = "ba9876543210"


def test_only_a_name_this_library_produces_is_ever_deletable() -> None:
    assert is_backup_filename(filename_for(1_700_000_000.0, library=_MINE), library=_MINE)
    assert filename_for(1_700_000_000.0, library=_MINE).endswith(".zip")
    assert not is_backup_filename(filename_for(1_700_000_000.0, library=_THEIRS), library=_MINE)
    assert not is_backup_filename("sift-backup-20260720-141500-1.0.0.zip", library=_MINE)
    assert not is_backup_filename("sift-backup-20260720-141500-1.0.0.sqlite3", library=_MINE)
    assert not is_backup_filename("sift-backup.sqlite3", library=_MINE)
    assert not is_backup_filename("holiday.mp4", library=_MINE)
    assert not is_backup_filename("sift-backup-notes.txt", library=_MINE)


def test_a_backup_is_named_on_the_machines_clock_with_its_offset(
    machine_zone: Callable[[str], None],
) -> None:
    machine_zone("EST5EDT")
    evening = 1_789_529_400
    name = filename_for(evening, library=_MINE)
    assert f"sift-backup-{_MINE}-20260915-233000-0400-" in name
    assert is_backup_filename(name, library=_MINE)
    assert moment_in_name(name) == evening
    older = f"sift-backup-{_MINE}-20260916-033000-0.1.203.zip"
    assert is_backup_filename(older, library=_MINE)
    assert moment_in_name(older) == evening
    assert moment_in_name("holiday.mp4") is None
    assert moment_in_name("sift-backup-ab12-20260230-030000-0.2.0.zip") is None
    assert the_backup_from(evening) == "the backup from 15 September 2026"


def test_rotation_orders_by_the_moment_not_the_spelling(
    machine_zone: Callable[[str], None],
) -> None:
    machine_zone("EST5EDT")
    first = Path(f"sift-backup-{_MINE}-20261101-013000-0400-0.1.211.zip")
    second = Path(f"sift-backup-{_MINE}-20261101-011000-0500-0.1.211.zip")
    assert sorted([second, first]) == [second, first]
    assert sorted([second, first], key=naming._taken_at) == [first, second]


def test_the_name_sorts_by_age() -> None:
    early = filename_for(1_700_000_000.0, library=_MINE)
    later = filename_for(1_700_086_400.0, library=_MINE)
    assert early < later


async def test_saving_while_only_a_press_runs_it_does_not_ask_where_the_backups_would_go(
    backup: BackupService, preferences: SettingsService, actors: Actors
) -> None:
    gone = a_full_path("somewhere", "unmounted")
    await backup.set_schedule(actors.admin, figures={"backup.keep": 3}, folder=gone, every_days=2)

    assert await preferences.get_app("backup.every_days") == 2
    assert await preferences.get_app("backup.folder") == gone


async def test_a_folder_the_filesystem_will_not_take_a_write_into_is_refused(
    backup: BackupService,
    preferences: SettingsService,
    elsewhere: Path,
    actors: Actors,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await preferences.apply(actors.admin, {FOLDER_KEY: str(elsewhere)})
    monkeypatch.setattr(backup_service, "is_writable", lambda _folder: False)

    with pytest.raises(
        DestinationRefused,
        match=(
            r"Sift can't save files in that folder. It's read-only or belongs to "
            r"another Windows user. Choose another folder."
        ),
    ):
        await backup.destination()


async def test_each_backup_the_rotation_deletes_is_on_history(
    backup: BackupService,
    prepared_db: Database,
    preferences: SettingsService,
    fake_clock: FakeClock,
    elsewhere: Path,
    actors: Actors,
) -> None:
    await preferences.apply(actors.admin, {FOLDER_KEY: str(elsewhere), KEEP_KEY: 2, **NO_PERIODS})
    for _ in range(3):
        await backup.run_scheduled()
        fake_clock.advance(24 * 3600)

    rows = await prepared_db.fetch_all(
        "SELECT d.actor_kind AS actor_kind, d.actor_id AS actor_id, s.kind AS kind,"
        " s.name AS name FROM workbench_decisions d"
        " JOIN workbench_decision_subjects s ON s.decision_id = d.id WHERE d.verb = 'deleted'"
    )
    assert [tuple(row) for row in rows] == [
        ("sift", "backup", "backup", "the backup from 14 November 2023")
    ]


def test_a_backup_being_packed_is_not_listed_until_it_is_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "backups"
    folder.mkdir()
    snapshot = tmp_path / "database.snapshot"
    snapshot.write_bytes(b"database")
    covers = tmp_path / "covers"
    covers.mkdir()
    (covers / "cover.jpg").write_bytes(b"cover")
    mark = "0123456789ab"
    destination = folder / f"sift-backup-{mark}-20261002-083558-0400-0.1.215-saved.zip"
    listed_while_packing: list[list[str]] = []
    add = backup_packing._add

    def watching(*args: Any) -> None:
        listed = naming._unmarked_in(folder, mark)
        listed_while_packing.append([one.name for one in listed])
        add(*args)

    monkeypatch.setattr(backup_packing, "_add", watching)
    carried = [backup_packing.Carried("covers", "Uploaded covers", covers, True)]

    backup_packing._pack(destination, snapshot, carried, {})

    assert listed_while_packing == [[], []]
    assert [one.name for one in naming._unmarked_in(folder, mark)] == [destination.name]
    assert sorted(entry.name for entry in folder.iterdir()) == [destination.name]


def test_a_carried_file_taken_away_while_packing_is_left_out_and_the_backup_is_made(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snapshot = tmp_path / "database.snapshot"
    snapshot.write_bytes(b"database")
    detected = tmp_path / "detected"
    detected.mkdir()
    (detected / "kept.jpg").write_bytes(b"face")
    files_under = backup_packing._files_under
    monkeypatch.setattr(
        backup_packing, "_files_under", lambda path: [*files_under(path), path / "gone.jpg"]
    )
    destination = tmp_path / "backup.zip"
    carried = [backup_packing.Carried("detected", "Detected faces", detected, False)]

    backup_packing._pack(destination, snapshot, carried, {})

    with zipfile.ZipFile(destination) as archive:
        packed = [name for name in archive.namelist() if name.startswith("detected/")]
    assert packed == ["detected/kept.jpg"]


def test_a_carried_file_gone_as_its_folder_is_listed_is_not_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "in").mkdir()
    for name in ("in/kept.jpg", "gone.jpg"):
        (tmp_path / name).write_bytes(b"face")

    def taken_meanwhile(folder: Path) -> list[Any]:
        found = list(listed(folder))
        (folder / "gone.jpg").unlink(missing_ok=True)
        return found

    monkeypatch.setattr(backup_packing, "listed", taken_meanwhile)
    assert backup_packing._files_under(tmp_path) == [tmp_path / "in" / "kept.jpg"]


async def test_another_backup_folder_gives_back_the_one_before(
    backup: BackupService, prepared_db: Database, settings: Settings, tmp_path: Path, actors: Actors
) -> None:
    store = LibraryStore(prepared_db, settings)
    first, second = tmp_path / "drive-d" / "one", tmp_path / "drive-e" / "two"
    for folder in (first, second):
        folder.mkdir(parents=True)
        await store.grant(folder)

    await backup.set_schedule(actors.admin, folder=str(second), every_days=1)

    held = [Path(grant.abs_path) for grant in await store.grants()]
    assert first.resolve() not in held
