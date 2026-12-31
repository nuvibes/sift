# SPDX-License-Identifier: AGPL-3.0-or-later
"""A backup goes to a folder past Windows' limit, holds what lies past it, and comes back whole."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
import zipfile
from pathlib import Path

import pytest

from sift.kernel.config import Settings
from sift.kernel.db import Database
from sift.kernel.db_damage import QuickCheck
from sift.kernel.db_library import adopt_database
from sift.kernel.long_paths import listed, open_whole, read_bytes, system_path, system_tree
from sift.kernel.whole_file import write_json_whole
from sift.slices.backup import copying, keeping, naming, recycle, sizes, unpacking
from sift.slices.backup.service import BackupService
from sift.testing.short_paths import long_paths_really_off

DEEP = "d" * 110
INSIDE = f"{DEEP}/{DEEP}/01U.jpg"

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="the limit is Windows' own")


def _put(file: Path, body: bytes) -> Path:
    os.makedirs(system_tree(file.parent), exist_ok=True)
    with open_whole(file, "wb") as writing:
        writing.write(body)
    return file


async def test_a_backup_in_a_deep_folder_holds_a_deep_file_and_brings_it_back(
    backup: BackupService, prepared_db: Database, settings: Settings, tmp_path: Path
) -> None:
    cover = _put(settings.cache_dir / "covers" / INSIDE, b"UPLOADED-COVER")
    folder = tmp_path / DEEP / DEEP
    os.makedirs(system_tree(folder))
    with long_paths_really_off():
        assert await backup.resolve_folder(str(folder)) == folder
        saved = folder / "saved.zip"
        await backup.export_to(saved)
        assert [one.name for one, _entry in listed(folder)] == ["saved.zip"]
        with zipfile.ZipFile(system_path(saved)) as archive:
            assert archive.read(f"covers/{INSIDE}") == b"UPLOADED-COVER"

        _put(cover, b"CHANGED SINCE")
        await backup.restore(saved)
        assert read_bytes(cover) == b"UPLOADED-COVER"

        lone = folder / "lone.sqlite3"
        await asyncio.to_thread(unpacking._extract_database, saved, lone)
        assert (await backup.inspect(lone))["app_version"]
        assert QuickCheck(lone).run() == []
        assert adopt_database(lone, tmp_path / "new").is_file()
    said = await prepared_db.fetch_all("SELECT * FROM workbench_decisions")
    assert "?\\" not in str([dict(row) for row in said])


def test_the_backups_in_a_deep_folder_are_listed(tmp_path: Path) -> None:
    mark = naming.mark_of_library(tmp_path / DEEP / DEEP)
    assert naming.mark_of_library(tmp_path / DEEP / DEEP) == mark
    folder = tmp_path / DEEP / DEEP
    name = "sift-backup-20260102-030405-0.0.1.zip"
    assert naming.is_unmarked_backup(name)
    with long_paths_really_off():
        _put(folder / name, b"four")
        assert [one.size_bytes for one in naming._unmarked_in(folder, mark)] == [4]
        assert keeping.dated_in(folder, mark) == []
        write_json_whole(folder / "note.json", {"a": 1})
        assert json.loads(read_bytes(folder / "note.json")) == {"a": 1}


def test_a_deep_folder_is_measured_and_copied(tmp_path: Path) -> None:
    folder = tmp_path / "from"
    file = _put(folder / INSIDE, b"four")
    with long_paths_really_off():
        assert list(copying._walk(folder)) == [(file, 4)]
        assert sizes._measure(folder, threading.Event()) == (1, 4)
        assert copying._copy_files([(file, tmp_path / "to" / INSIDE)]) == 4
        assert read_bytes(tmp_path / "to" / INSIDE) == b"four"


def test_what_the_bin_cannot_take_is_known_before_it_is_asked(tmp_path: Path) -> None:
    near = tmp_path / "near"
    near.mkdir()
    (near / "a.jpg").write_bytes(b"four")
    assert not recycle.too_deep_for_the_bin(near)
    file = _put(tmp_path / "far" / INSIDE, b"four")
    with long_paths_really_off():
        assert recycle.too_deep_for_the_bin(tmp_path / "far")
        assert recycle.too_deep_for_the_bin(file)
