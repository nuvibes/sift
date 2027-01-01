# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from sift.kernel.access import Role, Viewer
from sift.kernel.config import LIBRARIES_HOME, Settings, libraries_folder, models_folder
from sift.kernel.content import LibraryStore
from sift.kernel.db import (
    DATABASE_FILENAME,
    Database,
    adopt_database,
    execute_blocking,
    fetch_blocking,
    too_old_to_bring_forward,
)
from sift.slices.backup import libraries
from sift.slices.backup.libraries import (
    HANDOFF_FILENAME,
    OPENS_AT_START,
    ORIGIN_FILENAME,
    REGISTRY_FILENAME,
    BadName,
    BadPlace,
    LibrariesService,
    NameTaken,
    NeedsUpgrade,
    NoSupervisor,
    NotALibrary,
    NotDeletable,
    UnknownLibrary,
    check_name,
    file_name_said,
    library_id,
)
from sift.slices.backup.recycle import NoRecycleBin
from sift.slices.backup.service import MANIFEST_TABLE, BackupService
from sift.testing.schema_versions import wind_below_a_baseline, wind_one_back

MAKER = Viewer(id="maker-1", role=Role.ADMIN)


@dataclass
class Supervisor:
    present: bool = True
    agrees: bool = True
    asked: list[bool] = field(default_factory=list)

    def can(self) -> bool:
        return self.present

    def ask(self) -> bool:
        self.asked.append(True)
        return self.present and self.agrees


@pytest.fixture
def supervisor() -> Supervisor:
    return Supervisor()


@pytest.fixture
async def service(
    prepared_db: Database, settings: Settings, backup: BackupService, supervisor: Supervisor
) -> LibrariesService:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    await prepared_db.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at) "
        "VALUES (?, 'ada', 'hash-of-a-password', 'admin', 1)",
        (MAKER.id,),
    )
    return LibrariesService(
        prepared_db, settings, backup, can_restart=supervisor.can, ask_to_restart=supervisor.ask
    )


def a_library(prepared_db: Database, data_dir: Path) -> Path:
    data_dir.mkdir(parents=True)
    return adopt_database(prepared_db.path, data_dir)


def shift_a_component(database: Path, by: int) -> None:
    execute_blocking(
        database,
        "UPDATE schema_version SET version = version + ? WHERE component = "
        "(SELECT component FROM schema_version WHERE version > 1 ORDER BY component LIMIT 1)",
        (by,),
    )


def recorded_versions(database: Path) -> dict[str, int]:
    rows = fetch_blocking(database, "SELECT component, version FROM schema_version")
    return {str(component): int(str(version)) for component, version in rows}


def wind_back(database: Path, *, below_baseline: bool = False) -> str:
    versions = recorded_versions(database)
    name = wind_below_a_baseline(versions) if below_baseline else wind_one_back(versions)
    execute_blocking(
        database,
        "UPDATE schema_version SET version = ? WHERE component = ?",
        (versions[name], name),
    )
    return name


def the_refusal_for(database: Path) -> str:
    versions = recorded_versions(database)
    said = too_old_to_bring_forward(versions)
    assert said is not None
    return said


def the_note(settings: Settings) -> dict[str, str]:
    written = json.loads((settings.data_dir / HANDOFF_FILENAME).read_text(encoding="utf-8"))
    assert isinstance(written, dict)
    return {str(key): str(value) for key, value in written.items()}


async def test_the_list_holds_the_running_library_first_then_the_folder(
    service: LibrariesService, settings: Settings, prepared_db: Database
) -> None:
    a_library(prepared_db, service.folder / "Work" / "data")
    listed = await service.listed()
    assert [one["name"] for one in listed][1:] == ["Work"]
    assert listed[0]["current"] is True
    assert listed[0]["data_dir"] == str(settings.data_dir)
    assert listed[1]["verdict"] == "current"
    assert listed[1]["in_folder"] is True


async def test_a_library_too_old_to_bring_forward_is_listed_with_the_reason(
    service: LibrariesService, prepared_db: Database
) -> None:
    database = a_library(prepared_db, service.folder / "Far" / "data")
    wind_back(database, below_baseline=True)
    stranger = service.folder / "Stranger" / "data"
    stranger.mkdir(parents=True)
    (stranger / DATABASE_FILENAME).write_bytes(b"this is not a database, it is a letter" * 100)

    listed = {one["name"]: one for one in await service.listed()}

    assert listed["Far"]["verdict"] == "unreadable"
    assert listed["Far"]["detail"] == the_refusal_for(database)
    assert (listed["Stranger"]["verdict"], listed["Stranger"]["detail"]) == ("unreadable", "")
    assert all(one["detail"] == "" for name, one in listed.items() if name != "Far")


async def test_create_makes_an_empty_library_with_its_maker_and_asks_to_restart(
    service: LibrariesService, settings: Settings, supervisor: Supervisor
) -> None:
    made = await service.create("Work", MAKER)

    database = service.folder / "Work" / "data" / DATABASE_FILENAME
    users = fetch_blocking(database, "SELECT id, username, role FROM users")
    components = int(str(fetch_blocking(database, "SELECT COUNT(*) FROM schema_version")[0][0]))
    sessions = int(str(fetch_blocking(database, "SELECT COUNT(*) FROM sessions")[0][0]))
    assert users == [(MAKER.id, "ada", "admin")]
    assert components > 0
    assert sessions == 0
    assert (service.folder / "Work" / "cache").is_dir()
    assert the_note(settings) == {
        "data_dir": str(service.folder / "Work" / "data"),
        "cache_dir": str(service.folder / "Work" / "cache"),
    }
    assert supervisor.asked == [True]
    assert made.id == library_id(service.folder / "Work" / "data")
    registry = json.loads((service.folder / REGISTRY_FILENAME).read_text(encoding="utf-8"))
    assert registry["elsewhere"] == [
        {"data_dir": str(settings.data_dir), "cache_dir": str(settings.cache_dir)}
    ]


async def test_a_library_is_made_in_a_chosen_folder_and_finds_its_way_back_from_there(
    service: LibrariesService, settings: Settings, tmp_path: Path
) -> None:
    place = tmp_path / "Elsewhere"
    place.mkdir()

    made = await service.create("Work", MAKER, place=str(place))

    data_dir, cache_dir = place / "Work" / "data", place / "Work" / "cache"
    assert (data_dir / DATABASE_FILENAME).is_file()
    assert cache_dir.is_dir()
    assert made.id == library_id(data_dir)
    assert made.in_folder is False
    assert the_note(settings) == {"data_dir": str(data_dir), "cache_dir": str(cache_dir)}
    registry = json.loads((service.folder / REGISTRY_FILENAME).read_text(encoding="utf-8"))
    assert {"data_dir": str(data_dir), "cache_dir": str(cache_dir)} in registry["elsewhere"]
    assert libraries_folder(data_dir) == service.folder
    assert models_folder(data_dir) == models_folder(settings.data_dir)
    assert "Work" in {one["name"] for one in await service.listed()}


async def test_the_libraries_folder_chosen_as_the_place_is_the_usual_library(
    service: LibrariesService,
) -> None:
    service.folder.mkdir(parents=True)
    made = await service.create("Work", MAKER, place=str(service.folder))
    assert made.in_folder is True
    assert not (service.folder / "Work" / LIBRARIES_HOME).exists()


@pytest.mark.parametrize("where", ["missing", "relative", "own data"])
async def test_a_place_that_is_no_folder_or_is_a_librarys_own_is_refused_and_nothing_is_made(
    service: LibrariesService, settings: Settings, tmp_path: Path, where: str
) -> None:
    place = {
        "missing": str(tmp_path / "nowhere"),
        "relative": "Elsewhere",
        "own data": str(settings.data_dir),
    }[where]
    with pytest.raises(BadPlace):
        await service.create("Work", MAKER, place=place)
    assert not (Path(place) / "Work").exists()
    assert not (settings.data_dir / HANDOFF_FILENAME).exists()


async def test_a_place_inside_a_library_folder_is_refused_and_nothing_is_made(
    service: LibrariesService, settings: Settings, prepared_db: Database, tmp_path: Path
) -> None:
    media = tmp_path / "media"
    (media / "trips").mkdir(parents=True)
    await LibraryStore(prepared_db, settings).create_root(name="Media", abs_path=media)

    for place in (media, media / "trips"):
        with pytest.raises(BadPlace, match="part of your library"):
            await service.create("Work", MAKER, place=str(place))
        assert not (place / "Work").exists()


async def test_a_place_sift_cannot_write_in_is_refused_and_nothing_is_made(
    service: LibrariesService, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    place = tmp_path / "locked"
    place.mkdir()
    monkeypatch.setattr(libraries, "is_writable", lambda folder, *, making: folder != place)

    with pytest.raises(BadPlace, match="can't save files"):
        await service.create("Work", MAKER, place=str(place))
    assert not (place / "Work").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows permissions")
async def test_a_place_that_takes_folders_but_no_files_takes_a_library(
    service: LibrariesService, tmp_path: Path
) -> None:
    place = tmp_path / "top"
    place.mkdir()
    everyone = "*S-1-1-0"
    subprocess.run(["icacls", place, "/deny", f"{everyone}:(WD)"], check=True, timeout=30)
    try:
        with pytest.raises(PermissionError):
            (place / "a file.txt").write_text("x")
        await service.create("Work", MAKER, place=str(place))
        assert (place / "Work" / "data" / DATABASE_FILENAME).is_file()
    finally:
        subprocess.run(["icacls", place, "/remove:d", everyone], check=True, timeout=30)


async def test_a_place_whose_name_is_taken_by_another_library_is_refused(
    service: LibrariesService, prepared_db: Database, tmp_path: Path
) -> None:
    a_library(prepared_db, service.folder / "Work" / "data")
    (tmp_path / "Elsewhere").mkdir()
    with pytest.raises(NameTaken):
        await service.create("work", MAKER, place=str(tmp_path / "Elsewhere"))


async def test_a_place_that_already_holds_a_folder_by_that_name_is_refused_and_left_alone(
    service: LibrariesService, settings: Settings, tmp_path: Path
) -> None:
    place = tmp_path / "Elsewhere"
    (place / "Work").mkdir(parents=True)
    (place / "Work" / "notes.txt").write_text("somebody's own", encoding="utf-8")

    with pytest.raises(
        NameTaken, match=r"A folder with that name already exists. Choose another one."
    ):
        await service.create("Work", MAKER, place=str(place))

    assert [one.name for one in (place / "Work").iterdir()] == ["notes.txt"]
    assert not (settings.data_dir / HANDOFF_FILENAME).exists()


async def test_a_library_that_fails_in_a_chosen_place_is_not_listed(
    service: LibrariesService, tmp_path: Path
) -> None:
    place = tmp_path / "Elsewhere"
    place.mkdir()

    async def broken(_database: Path, _data_dir: Path) -> None:
        raise RuntimeError("the seed failed")

    with pytest.raises(RuntimeError):
        await service.create("Work", MAKER, place=str(place), seed=broken)
    assert not (place / "Work").exists()
    assert "Work" not in {one["name"] for one in await service.listed()}


async def test_a_member_finds_the_same_folder_from_inside_it(service: LibrariesService) -> None:
    await service.create("Work", MAKER)
    assert libraries_folder(service.folder / "Work" / "data") == service.folder


async def test_nothing_is_made_where_nothing_would_start_it_again(
    service: LibrariesService, settings: Settings, supervisor: Supervisor
) -> None:
    supervisor.present = False
    with pytest.raises(NoSupervisor):
        await service.create("Work", MAKER)
    assert not service.folder.exists()
    assert not (settings.data_dir / HANDOFF_FILENAME).exists()


async def test_a_name_already_taken_is_refused_whatever_its_case(
    service: LibrariesService, prepared_db: Database
) -> None:
    a_library(prepared_db, service.folder / "Work" / "data")
    with pytest.raises(NameTaken):
        await service.create("work", MAKER)


@pytest.mark.parametrize("name", ["", "../up", "a/b", "C:x", ".hidden", "con", "Nul.txt", "x" * 65])
def test_a_name_that_is_not_one_folder_name_is_refused(name: str) -> None:
    with pytest.raises(BadName):
        check_name(name)


async def test_a_newer_library_is_refused_and_nothing_is_written(
    service: LibrariesService, settings: Settings, prepared_db: Database, supervisor: Supervisor
) -> None:
    database = a_library(prepared_db, service.folder / "Later" / "data")
    shift_a_component(database, +1)
    with pytest.raises(
        NotALibrary,
        match=(
            r"That library is from a newer version of Sift. Update Sift, then open the "
            r"library again."
        ),
    ):
        await service.open(library_id(database.parent), upgrade=True)
    assert not (settings.data_dir / HANDOFF_FILENAME).exists()
    assert supervisor.asked == []


async def test_an_older_library_is_asked_about_then_backed_up_before_the_switch(
    service: LibrariesService, settings: Settings, prepared_db: Database
) -> None:
    database = a_library(prepared_db, service.folder / "Earlier" / "data")
    current = a_library(prepared_db, service.folder / "Now" / "data")
    wind_back(database)
    with pytest.raises(NeedsUpgrade):
        await service.open(library_id(database.parent))
    assert not (settings.data_dir / HANDOFF_FILENAME).exists()
    assert await service.brought_forward(library_id(database.parent)) is True
    assert await service.brought_forward(library_id(current.parent)) is False
    assert await service.brought_forward("0123456789abcdef0123") is False

    assert await service.open(library_id(database.parent), upgrade=True) is True
    copies = list(database.parent.glob("sift-before-upgrade-*.sqlite3"))
    assert len(copies) == 1
    assert the_note(settings)["data_dir"] == str(database.parent)


async def test_an_id_that_is_not_on_the_list_is_refused(service: LibrariesService) -> None:
    with pytest.raises(UnknownLibrary):
        await service.open("0123456789abcdef0123")


async def test_opening_the_running_library_asks_for_nothing(
    service: LibrariesService, settings: Settings, supervisor: Supervisor
) -> None:
    assert await service.open(library_id(settings.data_dir)) is False
    assert supervisor.asked == []


async def test_a_refused_ask_takes_its_note_back(
    service: LibrariesService, settings: Settings, prepared_db: Database, supervisor: Supervisor
) -> None:
    database = a_library(prepared_db, service.folder / "Work" / "data")
    supervisor.agrees = False
    with pytest.raises(NoSupervisor):
        await service.open(library_id(database.parent))
    assert not (settings.data_dir / HANDOFF_FILENAME).exists()


async def test_an_imported_backup_becomes_a_new_library_without_its_stamp(
    service: LibrariesService, backup: BackupService, settings: Settings, tmp_path: Path
) -> None:
    exported = tmp_path / "exported.zip"
    await backup.export_to(exported)
    await service.import_file(exported, "Restored")

    database = service.folder / "Restored" / "data" / DATABASE_FILENAME
    stamped = fetch_blocking(
        database, "SELECT COUNT(*) FROM sqlite_master WHERE name = ?", (MANIFEST_TABLE,)
    )[0][0]
    assert stamped == 0
    assert the_note(settings)["data_dir"] == str(database.parent)


async def test_an_imported_bare_database_is_copied_in(
    service: LibrariesService, settings: Settings, prepared_db: Database, tmp_path: Path
) -> None:
    source = a_library(prepared_db, tmp_path / "given")
    before = source.read_bytes()
    await service.import_file(source, "Given")
    assert (service.folder / "Given" / "data" / DATABASE_FILENAME).is_file()
    assert source.read_bytes() == before


async def test_an_imported_file_that_is_not_sift_leaves_no_folder(
    service: LibrariesService, tmp_path: Path
) -> None:
    stranger = tmp_path / "stranger.sqlite3"
    execute_blocking(stranger, "CREATE TABLE t (x)")
    with pytest.raises(NotALibrary):
        await service.import_file(stranger, "Stranger")
    assert not (service.folder / "Stranger").exists()


async def first_lines(folder: Path, name: str, backup: BackupService) -> list[tuple[object, ...]]:
    data_dir = folder / name / "data"
    made = Database(data_dir / DATABASE_FILENAME)
    await made.connect()
    try:
        await made.initialize_schema()
        opened = LibrariesService(
            made, Settings(data_dir=data_dir, cache_dir=folder / name / "cache"), backup
        )
        await opened.record_origin()
        assert not (data_dir / ORIGIN_FILENAME).exists()
        await opened.record_origin()
        rows = await made.fetch_all(
            "SELECT d.verb, d.actor_kind, d.actor_id, s.kind, s.name FROM workbench_decisions d"
            " JOIN workbench_decision_subjects s ON s.decision_id = d.id"
            " WHERE d.verb IN ('restored', 'adopted') ORDER BY d.id"
        )
        newest = await made.fetch_one("SELECT verb FROM workbench_decisions ORDER BY id DESC")
    finally:
        await made.close()
    assert newest is not None
    assert rows == [] or newest["verb"] == rows[-1][0]
    return [tuple(row) for row in rows]


async def test_an_imported_backup_says_it_was_restored_from_that_day(
    service: LibrariesService, backup: BackupService, tmp_path: Path
) -> None:
    exported = tmp_path / "exported.zip"
    await backup.export_to(exported)
    await service.import_file(exported, "Restored", chosen="exported.zip")

    assert await first_lines(service.folder, "Restored", backup) == [
        ("restored", "sift", "backup", "backup", "the backup from 14 November 2023")
    ]


async def test_an_imported_database_file_says_it_was_created_from_that_file(
    service: LibrariesService, backup: BackupService, prepared_db: Database, tmp_path: Path
) -> None:
    source = a_library(prepared_db, tmp_path / "given")
    await service.import_file(source, "Given", chosen="C:\\fakepath\\old-library.sqlite3")

    assert await first_lines(service.folder, "Given", backup) == [
        ("adopted", "sift", "backup", "database_file", "the database file old-library.sqlite3")
    ]


async def test_a_database_file_with_no_name_is_still_said(
    service: LibrariesService, backup: BackupService, prepared_db: Database, tmp_path: Path
) -> None:
    source = a_library(prepared_db, tmp_path / "given")
    await service.import_file(source, "Unnamed")

    assert await first_lines(service.folder, "Unnamed", backup) == [
        ("adopted", "sift", "backup", "database_file", "a database file")
    ]


@pytest.mark.parametrize(
    "written",
    [
        '{"from": "elsewhere"}',
        "not json at all",
        '["backup"]',
        '{"from": "backup", "created_at": "yesterday", "app_version": "1", "carried": []}',
        '{"from": "backup", "created_at": 1, "app_version": "1", "carried": [7]}',
        '{"from": "database_file", "name": 7}',
    ],
)
async def test_an_origin_note_that_cannot_be_read_is_removed_and_says_nothing(
    service: LibrariesService, settings: Settings, prepared_db: Database, written: str
) -> None:
    (settings.data_dir / ORIGIN_FILENAME).write_text(written, encoding="utf-8")
    await service.record_origin()
    assert not (settings.data_dir / ORIGIN_FILENAME).exists()
    assert await prepared_db.fetch_all("SELECT id FROM workbench_decisions") == []


@pytest.mark.parametrize(
    ("chosen", "said"),
    [
        (None, None),
        ("", None),
        ("   ", None),
        ("old.sqlite3", "old.sqlite3"),
        ("folder/inner/old.sqlite3", "old.sqlite3"),
        ("C:\\fakepath\\old.sqlite3", "old.sqlite3"),
        ("old\x00\x1b.sqlite3", "old.sqlite3"),
        ("a" * 400, "a" * 255),
    ],
)
def test_a_chosen_file_is_said_by_its_last_name(chosen: str | None, said: str | None) -> None:
    assert file_name_said(chosen) == said


async def test_a_note_nothing_acted_on_is_removed_at_start(
    service: LibrariesService, settings: Settings
) -> None:
    (settings.data_dir / HANDOFF_FILENAME).write_text("{}", encoding="utf-8")
    await service.forget_stale_note()
    assert not (settings.data_dir / HANDOFF_FILENAME).exists()


async def test_a_library_kept_elsewhere_is_listed_from_the_folders_note(
    service: LibrariesService, tmp_path: Path
) -> None:
    away = tmp_path / "away" / "data"
    service.folder.mkdir(parents=True)
    (service.folder / REGISTRY_FILENAME).write_text(
        json.dumps({"format": 1, "elsewhere": [{"data_dir": str(away), "cache_dir": "c"}]}),
        encoding="utf-8",
    )

    listed = await service.listed()

    assert [(one["data_dir"], one["in_folder"]) for one in listed[1:]] == [(str(away), False)]


@pytest.mark.parametrize("written", [{"format": 1, "elsewhere": 5}, [1, 2], {"format": 1}])
async def test_a_note_that_does_not_hold_a_list_lists_nothing_from_it(
    service: LibrariesService, written: object
) -> None:
    service.folder.mkdir(parents=True)
    (service.folder / REGISTRY_FILENAME).write_text(json.dumps(written), encoding="utf-8")

    assert len(await service.listed()) == 1


async def test_a_library_running_from_inside_the_folder_is_listed_once_and_left_off_the_note(
    prepared_db: Database, backup: BackupService, supervisor: Supervisor, tmp_path: Path
) -> None:
    folder = tmp_path / "libraries"
    folder.mkdir()
    (folder / REGISTRY_FILENAME).write_text(
        json.dumps({"format": 1, "elsewhere": []}), encoding="utf-8"
    )
    home = folder / "Home"
    a_library(prepared_db, home / "data")
    await prepared_db.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at) "
        "VALUES (?, 'ada', 'hash-of-a-password', 'admin', 1)",
        (MAKER.id,),
    )
    inside = LibrariesService(
        prepared_db,
        Settings(data_dir=home / "data", cache_dir=home / "cache"),
        backup,
        can_restart=supervisor.can,
        ask_to_restart=supervisor.ask,
    )
    assert inside.folder == folder

    assert [one["name"] for one in await inside.listed()] == ["Home"]

    await inside.create("Work", MAKER)
    registry = json.loads((folder / REGISTRY_FILENAME).read_text(encoding="utf-8"))
    assert registry["elsewhere"] == []


async def test_a_second_library_made_keeps_the_note_the_first_wrote(
    service: LibrariesService, settings: Settings
) -> None:
    await service.create("Work", MAKER)
    await service.create("Play", MAKER)

    registry = json.loads((service.folder / REGISTRY_FILENAME).read_text(encoding="utf-8"))
    assert registry["elsewhere"] == [
        {"data_dir": str(settings.data_dir), "cache_dir": str(settings.cache_dir)}
    ]


async def test_a_library_whose_database_has_gone_is_refused_as_not_there(
    service: LibrariesService, supervisor: Supervisor
) -> None:
    (service.folder / "Unplugged" / "data").mkdir(parents=True)

    with pytest.raises(
        NotALibrary,
        match=(
            r"Sift can't find that library. If it's on another drive or a network "
            r"share, check that it's connected."
        ),
    ):
        await service.open(library_id(service.folder / "Unplugged" / "data"))
    assert supervisor.asked == []


async def test_a_folder_holding_a_file_that_is_no_database_is_refused(
    service: LibrariesService, supervisor: Supervisor
) -> None:
    data_dir = service.folder / "Stranger" / "data"
    data_dir.mkdir(parents=True)
    (data_dir / DATABASE_FILENAME).write_bytes(b"this is not a database, it is a letter" * 100)

    with pytest.raises(
        NotALibrary, match=r"That folder doesn't contain a library this version of Sift can open."
    ):
        await service.open(library_id(data_dir))
    assert supervisor.asked == []


async def test_a_library_too_old_to_bring_forward_is_refused_with_the_reason(
    service: LibrariesService, prepared_db: Database, supervisor: Supervisor
) -> None:
    database = a_library(prepared_db, service.folder / "Far" / "data")
    wind_back(database, below_baseline=True)

    with pytest.raises(NotALibrary) as refused:
        await service.open(library_id(database.parent), upgrade=True)
    assert str(refused.value) == the_refusal_for(database)
    assert supervisor.asked == []


async def test_a_library_sift_cannot_write_to_is_refused_before_anything_is_asked(
    service: LibrariesService,
    prepared_db: Database,
    supervisor: Supervisor,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sift.slices.backup import libraries

    database = a_library(prepared_db, service.folder / "ReadOnly" / "data")
    monkeypatch.setattr(libraries, "is_writable", lambda _path: False)

    with pytest.raises(NotALibrary, match="permission to change"):
        await service.open(library_id(database.parent))
    assert supervisor.asked == []


async def test_an_older_library_whose_backup_copy_cannot_be_made_is_not_opened(
    service: LibrariesService,
    settings: Settings,
    prepared_db: Database,
    supervisor: Supervisor,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sift.slices.backup import libraries

    database = a_library(prepared_db, service.folder / "Earlier" / "data")
    wind_back(database)

    def no_room(_database: Path) -> Path:
        raise OSError("no space left on the drive")

    monkeypatch.setattr(libraries, "copy_database_aside", no_room)

    with pytest.raises(
        NotALibrary,
        match=r"Sift didn't open that library, because it couldn't save a backup first.",
    ):
        await service.open(library_id(database.parent), upgrade=True)
    assert not (settings.data_dir / HANDOFF_FILENAME).exists()
    assert supervisor.asked == []


async def test_only_an_admin_of_this_library_can_make_another(service: LibrariesService) -> None:
    with pytest.raises(NotALibrary, match="Only an admin"):
        await service.create("Work", Viewer(id="nobody-here", role=Role.ADMIN))
    assert not (service.folder / "Work").exists()


async def test_a_library_that_fails_part_way_through_being_made_leaves_no_folder(
    service: LibrariesService,
    settings: Settings,
    supervisor: Supervisor,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sift.slices.backup import libraries

    def fails(_database: Path, _row: tuple[object, ...]) -> None:
        raise OSError("the drive went away")

    monkeypatch.setattr(libraries, "_write_maker", fails)

    with pytest.raises(OSError, match="went away"):
        await service.create("Work", MAKER)
    assert not (service.folder / "Work").exists()
    assert supervisor.asked == []


async def test_a_seed_fills_the_new_library_before_it_is_opened(
    service: LibrariesService, settings: Settings, supervisor: Supervisor
) -> None:
    seen: list[tuple[Path, Path, bool]] = []

    async def seed(database: Path, data_dir: Path) -> None:
        seen.append((database, data_dir, (settings.data_dir / HANDOFF_FILENAME).exists()))
        execute_blocking(database, "CREATE TABLE seeded (x)")

    made = await service.create("Work", MAKER, seed=seed)

    database = made.data_dir / DATABASE_FILENAME
    assert seen == [(database, made.data_dir, False)]
    assert fetch_blocking(database, _HAS_SEEDED) == [("seeded",)]
    assert supervisor.asked == [True]


_HAS_SEEDED = "SELECT name FROM sqlite_master WHERE name = 'seeded'"


async def test_an_imported_database_from_a_newer_sift_is_refused_and_leaves_no_folder(
    service: LibrariesService, prepared_db: Database, tmp_path: Path
) -> None:
    source = a_library(prepared_db, tmp_path / "given")
    shift_a_component(source, +1)

    with pytest.raises(
        NotALibrary,
        match=(
            r"That library is from a newer version of Sift. Update Sift, then open the "
            r"library again."
        ),
    ):
        await service.import_file(source, "Later")
    assert not (service.folder / "Later").exists()


async def test_an_imported_database_too_old_to_bring_forward_says_so_and_leaves_no_folder(
    service: LibrariesService, prepared_db: Database, tmp_path: Path
) -> None:
    source = a_library(prepared_db, tmp_path / "given")
    wind_back(source, below_baseline=True)

    with pytest.raises(NotALibrary) as refused:
        await service.import_file(source, "Far")
    assert str(refused.value) == the_refusal_for(source)
    assert not (service.folder / "Far").exists()
    assert not (service.folder / REGISTRY_FILENAME).exists()


async def test_a_name_that_answers_to_a_folder_the_listing_does_not_show_is_refused(
    service: LibrariesService, monkeypatch: pytest.MonkeyPatch
) -> None:
    (service.folder / "Work").mkdir(parents=True)

    async def shows_nothing(_folder: Path) -> list[Path]:
        return []

    monkeypatch.setattr(LibrariesService, "_listing", staticmethod(shows_nothing))

    with pytest.raises(
        NameTaken, match=r"A folder with that name already exists. Choose another one."
    ):
        await service.create("Work", MAKER)


async def test_an_imported_backup_arrives_with_the_work_it_had_waiting_canceled(
    service: LibrariesService, backup: BackupService, prepared_db: Database, tmp_path: Path
) -> None:
    from sift.kernel.jobs import JobQueue
    from sift.slices.backup.libraries import COPIED_NOTE

    waiting = await JobQueue(prepared_db).enqueue("a_job_nobody_runs", require_handler=False)
    exported = tmp_path / "exported.zip"
    await backup.export_to(exported)
    await service.import_file(exported, "Restored")

    database = service.folder / "Restored" / "data" / DATABASE_FILENAME
    assert fetch_blocking(database, "SELECT state, note FROM jobs WHERE id = ?", (waiting,)) == [
        ("canceled", COPIED_NOTE)
    ]


async def test_a_database_the_desktop_app_adopts_is_settled_like_every_other_copy(
    service: LibrariesService, prepared_db: Database, tmp_path: Path
) -> None:
    from sift.kernel.jobs import JobQueue
    from sift.main import ADOPT_LIBRARY, answer_about_a_library
    from sift.slices.backup.libraries import COPIED_NOTE

    waiting = await JobQueue(prepared_db).enqueue("a_job_nobody_runs", require_handler=False)
    await prepared_db.execute(
        "INSERT INTO sessions (id, user_id, token_hash, created_at, last_seen_at, expires_at)"
        " VALUES ('s', ?, 'h', 1, 1, 2)",
        (MAKER.id,),
    )
    source = a_library(prepared_db, tmp_path / "given")
    said: list[str] = []
    assert (
        answer_about_a_library([ADOPT_LIBRARY, str(source), str(tmp_path / "made")], said.append)
        == 0
    )
    database = tmp_path / "made" / DATABASE_FILENAME
    assert json.loads(said[-1])["ok"] is True
    assert fetch_blocking(database, "SELECT COUNT(*) FROM sessions") == [(0,)]
    assert fetch_blocking(database, "SELECT state, note FROM jobs WHERE id = ?", (waiting,)) == [
        ("canceled", COPIED_NOTE)
    ]


async def test_a_backup_too_old_to_bring_forward_is_refused_before_anything_is_unpacked(
    service: LibrariesService, backup: BackupService, tmp_path: Path
) -> None:
    import zipfile

    from sift.slices.backup.packing import DATABASE_MEMBER
    from sift.slices.backup.service import BackupTooOld

    exported = tmp_path / "exported.zip"
    await backup.export_to(exported)
    inner = tmp_path / "inner.sqlite3"
    with zipfile.ZipFile(exported) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    inner.write_bytes(members[DATABASE_MEMBER])
    wind_back(inner, below_baseline=True)
    members[DATABASE_MEMBER] = inner.read_bytes()
    aged = tmp_path / "aged.zip"
    with zipfile.ZipFile(aged, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)

    with pytest.raises(BackupTooOld) as refused:
        await backup.inspect(aged)
    assert str(refused.value) == the_refusal_for(inner)
    with pytest.raises(BackupTooOld):
        await service.import_file(aged, "Aged")
    assert not (service.folder / "Aged").exists()


def test_an_imported_database_from_before_sign_ins_is_already_signed_out(tmp_path: Path) -> None:
    from sift.slices.backup.libraries import sign_everyone_out

    database = tmp_path / "old.sqlite3"
    execute_blocking(database, "CREATE TABLE t (x)")

    sign_everyone_out(database)

    assert fetch_blocking(database, "SELECT name FROM sqlite_master") == [("t",)]


def test_a_copied_database_with_no_jobs_table_has_no_work_to_cancel(tmp_path: Path) -> None:
    from sift.slices.backup.libraries import COPIED_NOTE, make_its_own_library

    database = tmp_path / "old.sqlite3"
    execute_blocking(database, "CREATE TABLE t (x)")

    make_its_own_library(database, now=1, note=COPIED_NOTE)

    assert fetch_blocking(database, "SELECT name FROM sqlite_master") == [("t",)]


def test_a_walk_counts_every_file_in_nested_folders_and_never_follows_a_link(
    tmp_path: Path,
) -> None:
    from sift.slices.backup.copying import _walk
    from sift.testing.tools import ON_WINDOWS, junction

    root = tmp_path / "cache"
    (root / "a" / "b").mkdir(parents=True)
    (root / "top.jpg").write_bytes(b"12")
    (root / "a" / "b" / "deep.jpg").write_bytes(b"1234")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "not-ours.jpg").write_bytes(b"x" * 100)
    if ON_WINDOWS:
        junction(root / "pointed", elsewhere)
    else:
        (root / "pointed").symlink_to(elsewhere, target_is_directory=True)

    walked = {path.relative_to(root).as_posix(): size for path, size in _walk(root)}

    assert walked == {"top.jpg": 2, "a/b/deep.jpg": 4}
    assert list(_walk(tmp_path / "nothing-here")) == []


def test_a_folder_the_walk_cannot_read_is_passed_over(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.slices.backup import copying

    root = tmp_path / "cache"
    (root / "locked").mkdir(parents=True)
    (root / "kept.jpg").write_bytes(b"123")
    (root / "locked" / "hidden.jpg").write_bytes(b"1")
    real = os.scandir

    def refusing(path: object) -> object:
        if Path(str(path)).name == "locked":
            raise PermissionError("access is denied")
        return real(path)  # type: ignore[call-overload]

    monkeypatch.setattr(os, "scandir", refusing)

    assert [(path.name, size) for path, size in copying._walk(root)] == [("kept.jpg", 3)]


class Bin:
    def __init__(self) -> None:
        self.took: list[Path] = []

    def __call__(self, folder: Path) -> None:
        self.took.append(folder)
        shutil.rmtree(folder)


def _member(service: LibrariesService, prepared_db: Database, name: str) -> str:
    a_library(prepared_db, service.folder / name / "data")
    return library_id(service.folder / name / "data")


async def test_a_library_in_the_folder_goes_to_the_bin_by_its_typed_name(
    service: LibrariesService, prepared_db: Database
) -> None:
    other = _member(service, prepared_db, "Holiday")
    recycle = Bin()

    await service.delete(other, "Holiday", recycle=recycle)

    assert recycle.took == [service.folder / "Holiday"]
    assert [one["id"] for one in await service.listed()][1:] == []


async def test_a_name_typed_wrong_moves_nothing(
    service: LibrariesService, prepared_db: Database
) -> None:
    other = _member(service, prepared_db, "Holiday")
    recycle = Bin()

    with pytest.raises(NotDeletable, match="enter Holiday exactly"):
        await service.delete(other, "holiday", recycle=recycle)

    assert recycle.took == []
    assert (service.folder / "Holiday" / "data").is_dir()


async def test_the_open_library_and_one_kept_elsewhere_are_never_deleted(
    service: LibrariesService, prepared_db: Database, tmp_path: Path
) -> None:
    listed = await service.listed()
    away = tmp_path / "away" / "data"
    service.folder.mkdir(parents=True, exist_ok=True)
    (service.folder / REGISTRY_FILENAME).write_text(
        json.dumps({"format": 1, "elsewhere": [{"data_dir": str(away), "cache_dir": "c"}]}),
        encoding="utf-8",
    )
    recycle = Bin()

    with pytest.raises(
        NotDeletable, match=r"You can't delete the library that's open. Open another library first."
    ):
        await service.delete(listed[0]["id"], listed[0]["name"], recycle=recycle)
    with pytest.raises(
        NotDeletable,
        match=r"Sift can't delete a library outside its own libraries folder\. Remove it from the list instead\.",
    ):
        await service.delete(library_id(away), "away", recycle=recycle)
    assert recycle.took == []


async def test_a_machine_without_a_bin_deletes_nothing_and_says_so(
    service: LibrariesService, prepared_db: Database
) -> None:
    other = _member(service, prepared_db, "Holiday")

    def no_bin(_folder: Path) -> None:
        raise NoRecycleBin("no bin here")

    with pytest.raises(NotDeletable, match="no bin here"):
        await service.delete(other, "Holiday", recycle=no_bin)
    assert (service.folder / "Holiday" / "data").is_dir()


async def test_the_library_chosen_to_open_at_start_is_marked_and_kept_through_a_switch(
    service: LibrariesService, prepared_db: Database
) -> None:
    other = _member(service, prepared_db, "Holiday")

    await service.choose_opening(other)

    marked = {one["id"]: one["opens_at_start"] for one in await service.listed()}
    assert marked[other] is True
    assert sum(marked.values()) == 1
    written = json.loads((service.folder / REGISTRY_FILENAME).read_text(encoding="utf-8"))
    assert written[OPENS_AT_START]["data_dir"] == str(service.folder / "Holiday" / "data")
    service._remember_current()
    assert (
        json.loads((service.folder / REGISTRY_FILENAME).read_text(encoding="utf-8"))[OPENS_AT_START]
        == written[OPENS_AT_START]
    )


async def test_deleting_the_library_that_opens_at_start_leaves_whichever_opened_last(
    service: LibrariesService, prepared_db: Database
) -> None:
    other = _member(service, prepared_db, "Holiday")
    await service.choose_opening(other)

    await service.delete(other, "Holiday", recycle=Bin())

    written = json.loads((service.folder / REGISTRY_FILENAME).read_text(encoding="utf-8"))
    assert OPENS_AT_START not in written


async def test_a_library_kept_elsewhere_is_taken_off_the_list_and_left_alone(
    service: LibrariesService, tmp_path: Path
) -> None:
    away = tmp_path / "away" / "data"
    away.mkdir(parents=True)
    service.folder.mkdir(parents=True)
    (service.folder / REGISTRY_FILENAME).write_text(
        json.dumps({"format": 1, "elsewhere": [{"data_dir": str(away), "cache_dir": "c"}]}),
        encoding="utf-8",
    )

    await service.forget(library_id(away))

    assert len(await service.listed()) == 1
    assert away.is_dir()


def _kept_elsewhere(service: LibrariesService, tmp_path: Path) -> str:
    away = tmp_path / "away" / "data"
    away.mkdir(parents=True)
    service.folder.mkdir(parents=True, exist_ok=True)
    (service.folder / REGISTRY_FILENAME).write_text(
        json.dumps({"format": 1, "elsewhere": [{"data_dir": str(away), "cache_dir": "c"}]}),
        encoding="utf-8",
    )
    return library_id(away)


async def test_forgetting_the_library_that_opens_at_start_leaves_whichever_opened_last(
    service: LibrariesService, tmp_path: Path
) -> None:
    away = _kept_elsewhere(service, tmp_path)
    await service.choose_opening(away)

    await service.forget(away)

    written = json.loads((service.folder / REGISTRY_FILENAME).read_text(encoding="utf-8"))
    assert written == {"format": 1, "elsewhere": []}


async def test_forgetting_another_library_keeps_the_choice_of_which_opens_at_start(
    service: LibrariesService, prepared_db: Database, tmp_path: Path
) -> None:
    away = _kept_elsewhere(service, tmp_path)
    other = _member(service, prepared_db, "Holiday")
    await service.choose_opening(other)

    await service.forget(away)

    marked = {one["id"]: one["opens_at_start"] for one in await service.listed()}
    assert away not in marked
    assert marked[other] is True


async def test_only_a_library_kept_elsewhere_can_be_taken_off_the_list(
    service: LibrariesService, prepared_db: Database
) -> None:
    running = (await service.listed())[0]["id"]
    other = _member(service, prepared_db, "Holiday")

    for library in (running, other):
        with pytest.raises(NotDeletable, match="outside Sift's libraries folder"):
            await service.forget(library)

    assert {one["id"] for one in await service.listed()} == {running, other}


async def test_an_id_on_no_list_is_refused_by_each_door_and_changes_nothing(
    service: LibrariesService,
) -> None:
    gone = "0123456789abcdef0123"
    recycle = Bin()

    with pytest.raises(
        UnknownLibrary, match=r"That library isn't on the list anymore. Reload the page."
    ):
        await service.choose_opening(gone)
    with pytest.raises(
        UnknownLibrary, match=r"That library isn't on the list anymore. Reload the page."
    ):
        await service.delete(gone, "Holiday", recycle=recycle)
    with pytest.raises(
        UnknownLibrary, match=r"That library isn't on the list anymore. Reload the page."
    ):
        await service.forget(gone)

    assert recycle.took == []
    assert not (service.folder / REGISTRY_FILENAME).exists()
