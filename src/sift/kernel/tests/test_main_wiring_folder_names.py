# SPDX-License-Identifier: AGPL-3.0-or-later
"""The console step that takes back names a folder named for somebody else gave its files.

It says what it would do and changes nothing unless told to apply; applying wants a backup from
the last hour or the flag that says there is one; it writes History as the one admin, or the one
named; and it will not touch a library this version has not opened yet.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from sift.kernel.access import Role, attribute_assets_on
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.jobs import JobQueue
from sift.slices.backup import BACKUP_RUN
from sift.slices.suggestions.misfiled import FolderToPutRight
from sift.testing.fixtures import create_user
from sift.wiring import folder_names

pytestmark = pytest.mark.integration

NOW = 2_000_000_000.0


@pytest.fixture
async def library(temp_db: Database) -> tuple[str, str]:
    """One file in a folder named for somebody else, filed under Nadia Vance by a folder pass."""
    import sift.main  # noqa: F401  every component registered, as a start does

    await temp_db.initialize_schema()
    root_id, asset_id, person_id = new_id(), new_id(), new_id()
    top, folder = new_id(), new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'media', 'C:/media', 0)",
        (root_id,),
    )
    await temp_db.execute(
        "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
        " VALUES (?, 'd-one', 1, 'image', 0)",
        (asset_id,),
    )
    await temp_db.execute(
        "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename, status,"
        " first_seen_at, last_seen_at)"
        " VALUES (?, ?, ?, 'Orla Fennimore/one.jpg', 'one.jpg', 'present', 0, 0)",
        (new_id(), asset_id, root_id),
    )
    await temp_db.execute(
        "INSERT INTO folders (id, root_id, rel_path, name) VALUES (?, ?, '', 'media')",
        (top, root_id),
    )
    await temp_db.execute(
        "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
        " VALUES (?, ?, ?, 'Orla Fennimore', 'Orla Fennimore')",
        (folder, root_id, top),
    )
    await temp_db.execute(
        "UPDATE asset_locations SET folder_id = ? WHERE asset_id = ?", (folder, asset_id)
    )
    await temp_db.execute(
        "INSERT INTO people (id, name, created_at) VALUES (?, 'Nadia Vance', 0)", (person_id,)
    )
    async with temp_db.write() as connection:
        await attribute_assets_on(
            connection, asset_ids=[asset_id], person_id=person_id, source="folder"
        )
    return asset_id, person_id


async def _on(database: Database, asset_id: str) -> int:
    row = await database.fetch_one(
        "SELECT COUNT(*) AS n FROM asset_people WHERE asset_id = ?", (asset_id,)
    )
    assert row is not None
    return int(row["n"])


async def _run(database: Database, tmp_path: Path, **flags: object) -> tuple[int, list[str]]:
    lines: list[str] = []
    options: dict[str, object] = {"apply": False, "have_a_backup": False, "username": None}
    options.update(flags)
    removed = await folder_names.run(
        database,
        apply=bool(options["apply"]),
        have_a_backup=bool(options["have_a_backup"]),
        username=options["username"],  # type: ignore[arg-type]
        say=lines.append,
        data_dir=tmp_path,
        clock=lambda: NOW,
    )
    return removed, lines


async def test_it_says_what_it_would_do_and_changes_nothing(
    temp_db: Database, library: tuple[str, str], tmp_path: Path
) -> None:
    await create_user(temp_db, Role.ADMIN)
    removed, lines = await _run(temp_db, tmp_path)
    assert removed == 0 and await _on(temp_db, library[0]) == 1
    assert any("Orla Fennimore -> Nadia Vance" in line for line in lines)
    assert "Names to remove: 1." in lines[-2]
    assert "--apply" in lines[-1]


async def test_applying_wants_a_backup_from_the_last_hour(
    temp_db: Database, library: tuple[str, str], tmp_path: Path
) -> None:
    await create_user(temp_db, Role.ADMIN)
    with pytest.raises(folder_names.Refused, match="No backup"):
        await _run(temp_db, tmp_path, apply=True)
    queue = JobQueue(temp_db)
    job = await queue.enqueue(BACKUP_RUN, {}, require_handler=False)
    await temp_db.execute(
        "UPDATE jobs SET state = 'done', updated_at = ? WHERE id = ?", (int(NOW) - 4000, job)
    )
    with pytest.raises(folder_names.Refused, match="No backup"):
        await _run(temp_db, tmp_path, apply=True)
    await temp_db.execute("UPDATE jobs SET updated_at = ? WHERE id = ?", (int(NOW) - 60, job))
    removed, lines = await _run(temp_db, tmp_path, apply=True)
    assert removed == 1 and await _on(temp_db, library[0]) == 0
    assert lines[-1].startswith("Done: 1 names removed from 1 folders")


async def test_the_flag_stands_in_for_the_backup(
    temp_db: Database, library: tuple[str, str], tmp_path: Path
) -> None:
    await create_user(temp_db, Role.ADMIN)
    removed, _ = await _run(temp_db, tmp_path, apply=True, have_a_backup=True)
    assert removed == 1


async def test_history_is_written_as_the_admin_named_when_there_are_several(
    temp_db: Database, library: tuple[str, str], tmp_path: Path
) -> None:
    with pytest.raises(folder_names.Refused, match="admins are: none"):
        await _run(temp_db, tmp_path)
    first = await create_user(temp_db, Role.ADMIN)
    await create_user(temp_db, Role.ADMIN)
    with pytest.raises(folder_names.Refused, match="Add --username"):
        await _run(temp_db, tmp_path)
    with pytest.raises(folder_names.Refused, match="no admin called"):
        await _run(temp_db, tmp_path, username="nobody")
    named = await temp_db.fetch_one("SELECT username FROM users WHERE id = ?", (first.id,))
    assert named is not None
    await _run(temp_db, tmp_path, apply=True, have_a_backup=True, username=named["username"])
    row = await temp_db.fetch_one("SELECT user_id FROM workbench_decisions WHERE queue = 'filed'")
    assert row is not None and row["user_id"] == first.id


async def test_a_library_this_version_has_not_opened_is_refused(
    temp_db: Database, library: tuple[str, str], tmp_path: Path
) -> None:
    await temp_db.execute(
        "UPDATE schema_version SET version = version - 1 WHERE component = 'suggestions'"
    )
    with pytest.raises(folder_names.Refused, match="open this library"):
        await _run(temp_db, tmp_path)


def test_the_command_line_says_a_refusal_as_a_sentence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A fresh data folder has no tables of this version, so the step stops with its sentence."""
    seen: list[object] = []

    async def refuse(database: Database, **_: object) -> int:
        seen.append(database)
        raise folder_names.Refused("open this library in this version of Sift once")

    monkeypatch.setattr(folder_names, "run", refuse)
    with pytest.raises(SystemExit, match="open this library"):
        folder_names.main(["--data-dir", str(tmp_path)])
    assert len(seen) == 1


def test_the_command_line_runs_and_prints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def plan(database: Database, *, say: object, **flags: object) -> int:
        assert flags["apply"] is True and flags["have_a_backup"] is True
        folder_names._print("planned")
        return 0

    monkeypatch.setattr(folder_names, "run", plan)
    monkeypatch.setattr(
        folder_names, "get_settings", lambda: type("S", (), {"data_dir": tmp_path})()
    )
    folder_names.main(["--apply", "--i-have-a-backup"])
    assert "planned" in capsys.readouterr().out


def test_a_library_open_in_a_running_sift_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Checked on the library's file before anything opens it (`held_open` has its own test)."""
    asked: list[Path] = []

    def held(database: Path) -> bool:
        asked.append(database)
        return True

    monkeypatch.setattr(folder_names, "held_open", held)
    with pytest.raises(SystemExit, match="open in a running Sift"):
        folder_names.main(["--data-dir", str(tmp_path)])
    assert asked == [tmp_path / "sift.sqlite3"]


def test_folders_with_nothing_to_take_back_are_summed_up_not_listed() -> None:
    quiet = FolderToPutRight(
        folder_id="f",
        place="Orla Fennimore",
        shown="media/Orla Fennimore",
        held_under="f",
        person_id="p",
        person="Nadia Vance",
        remove=(),
        face_on_file=3,
        face_in_archive=2,
        kept_elsewhere=1,
        standing=False,
        resuming=False,
    )
    lines = folder_names.said([quiet])
    assert not any("Orla Fennimore" in line for line in lines)
    assert lines[-1].startswith("1 more folders hold such names")
    assert "3 for a face on the file" in lines[-1] and "1 for a right copy" in lines[-1]
