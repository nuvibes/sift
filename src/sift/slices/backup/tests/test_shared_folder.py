# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

import pytest

from sift.slices.backup.naming import LIBRARY_MARK_FILENAME, filename_for, mark_of_library
from sift.slices.backup.service import FOLDER_KEY, KEEP_KEY, BackupService
from sift.slices.backup.tests.test_export import NO_PERIODS
from sift.slices.settings_hub import SettingsService
from sift.testing.fixtures import Actors, FakeClock

pytestmark = pytest.mark.anyio


async def test_rotation_never_deletes_another_librarys_backups_in_a_shared_folder(
    backup: BackupService,
    preferences: SettingsService,
    fake_clock: FakeClock,
    elsewhere: Path,
    actors: Actors,
) -> None:
    theirs = "ba9876543210"
    assert await backup.library_mark() != theirs
    other = [
        elsewhere / filename_for(fake_clock.now() - days * 86400, library=theirs)
        for days in (3, 2, 1)
    ]
    for one in other:
        one.write_bytes(b"the other library's backup")

    await preferences.apply(actors.admin, {FOLDER_KEY: str(elsewhere), KEEP_KEY: 1, **NO_PERIODS})
    written = []
    for _ in range(3):
        written.append(await backup.run_scheduled())
        fake_clock.advance(24 * 3600)

    assert all(one.is_file() for one in other)
    assert sorted(entry.name for entry in elsewhere.iterdir()) == sorted(
        [one.name for one in other] + [written[-1].name]
    )


def test_a_library_keeps_its_mark_and_a_second_library_gets_its_own(tmp_path: Path) -> None:
    first = tmp_path / "first" / "data"
    second = tmp_path / "second" / "data"
    mark = mark_of_library(first)
    assert mark == mark_of_library(first)
    assert mark_of_library(second) != mark


def test_a_library_copied_by_hand_stops_sharing_its_originals_mark(tmp_path: Path) -> None:
    original = tmp_path / "original" / "data"
    mark = mark_of_library(original)
    copied = tmp_path / "copied" / "data"
    shutil.copytree(original, copied)
    assert json.loads((copied / LIBRARY_MARK_FILENAME).read_text(encoding="utf-8"))["mark"] == mark
    assert mark_of_library(copied) != mark
    assert mark_of_library(original) == mark


def test_a_mark_that_is_not_one_is_made_again(tmp_path: Path) -> None:
    data_dir = tmp_path / "library" / "data"
    data_dir.mkdir(parents=True)
    here = os.path.normcase(os.path.abspath(data_dir))
    record = data_dir / LIBRARY_MARK_FILENAME
    record.write_text(json.dumps({"mark": "../not-a-mark", "for": here}), encoding="utf-8")

    mark = mark_of_library(data_dir)

    assert mark != "../not-a-mark"
    assert re.fullmatch(r"[0-9a-f]+", mark)
    assert json.loads(record.read_text(encoding="utf-8")) == {"mark": mark, "for": here}
