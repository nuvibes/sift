# SPDX-License-Identifier: AGPL-3.0-or-later
"""Deleting older backups by a person's press: what the screen lists is what goes, and nothing goes
while other work holds the library or the folder cannot be read whole.

Every file here is written under the test's own temporary folder.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from structlog.testing import capture_logs

from sift.kernel.db import Database
from sift.kernel.settings_registry import SettingError
from sift.slices.backup import recycle
from sift.slices.backup import service as service_module
from sift.slices.backup.naming import filename_for
from sift.slices.backup.retention import Reason, Tiers
from sift.slices.backup.service import (
    BACKING_UP,
    DAILY_KEY,
    FOLDER_KEY,
    KEEP_KEY,
    MONTHLY_KEY,
    RESTORING,
    WEEKLY_KEY,
    BackupService,
    Busy,
    NotThere,
)
from sift.slices.settings_hub import SettingsService
from sift.testing.fixtures import Actors, FakeClock
from sift.testing.logs import uncached_log

pytestmark = pytest.mark.anyio

DAY = 24 * 3600
ONE_DAY_ONLY = Tiers(daily=1, weekly=0, monthly=0, newest=1)


@pytest.fixture(autouse=True)
def no_real_bin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(recycle, "has_recycle_bin", lambda _place: False)


async def _five_days(
    backup: BackupService, fake_clock: FakeClock, elsewhere: Path
) -> tuple[list[Path], Path]:
    """Five automatic backups a day apart and one saved by hand, written as files of known sizes."""
    mine = await backup.library_mark()
    automatic = []
    for back in range(5, 0, -1):
        entry = elsewhere / filename_for(fake_clock.now() - back * DAY, library=mine)
        entry.write_bytes(b"x" * 100 * back)
        automatic.append(entry)
    by_hand = elsewhere / filename_for(fake_clock.now() - 9 * DAY, library=mine, saved=True)
    by_hand.write_bytes(b"saved")
    return automatic, by_hand


@pytest.fixture
async def folder(preferences: SettingsService, elsewhere: Path, actors: Actors) -> Path:
    await preferences.apply(actors.admin, {FOLDER_KEY: str(elsewhere)})
    return elsewhere


async def test_what_the_preview_lists_is_exactly_what_the_press_deletes(
    backup: BackupService,
    preferences: SettingsService,
    prepared_db: Database,
    fake_clock: FakeClock,
    folder: Path,
    actors: Actors,
) -> None:
    automatic, by_hand = await _five_days(backup, fake_clock, folder)

    shown = await backup.keeping(ONE_DAY_ONLY)
    assert shown.readable
    assert [one.name for one in shown.going] == [entry.name for entry in reversed(automatic[:-1])]
    assert shown.going_bytes == 200 + 300 + 400 + 500
    assert [(one.name, reason) for one, reason in shown.kept] == [
        (automatic[-1].name, Reason.DAY),
        (by_hand.name, Reason.BY_HAND),
    ]
    # Asking deleted nothing and saved nothing.
    assert all(entry.is_file() for entry in automatic)
    assert await preferences.get_app(DAILY_KEY) == 7

    after = await backup.prune(actors.admin, ONE_DAY_ONLY, [one.name for one in shown.going])

    assert sorted(entry.name for entry in folder.iterdir()) == sorted(
        [automatic[-1].name, by_hand.name]
    )
    assert after.going == ()
    saved = [
        await preferences.get_app(key) for key in (DAILY_KEY, WEEKLY_KEY, MONTHLY_KEY, KEEP_KEY)
    ]
    assert saved == [1, 0, 0, 1]
    rows = await prepared_db.fetch_all(
        "SELECT d.actor_kind AS actor_kind FROM workbench_decisions d WHERE d.verb = 'deleted'"
    )
    assert [str(row["actor_kind"]) for row in rows] == ["user"] * 4


async def test_a_press_on_a_list_that_has_changed_deletes_nothing(
    backup: BackupService, fake_clock: FakeClock, folder: Path, actors: Actors
) -> None:
    automatic, _ = await _five_days(backup, fake_clock, folder)
    shown = [one.name for one in (await backup.keeping(ONE_DAY_ONLY)).going]
    # A backup saved since the list was drawn makes yesterday's one go too.
    mine = await backup.library_mark()
    (folder / filename_for(fake_clock.now(), library=mine)).write_bytes(b"new")

    with pytest.raises(
        Busy,
        match=r"The list of backups changed, so Sift didn't delete anything\. Check the list again\.",
    ):
        await backup.prune(actors.admin, ONE_DAY_ONLY, shown)
    assert all(entry.is_file() for entry in automatic)


@pytest.mark.parametrize("running", [BACKING_UP, RESTORING])
async def test_nothing_is_deleted_while_a_backup_or_a_restore_runs(
    backup: BackupService, fake_clock: FakeClock, folder: Path, actors: Actors, running: str
) -> None:
    automatic, _ = await _five_days(backup, fake_clock, folder)
    shown = [one.name for one in (await backup.keeping(ONE_DAY_ONLY)).going]

    async with backup.exclusively(running):
        with pytest.raises(Busy):
            await backup.prune(actors.admin, ONE_DAY_ONLY, shown)

    assert all(entry.is_file() for entry in automatic)


async def test_a_folder_that_cannot_be_read_whole_loses_nothing_and_says_so(
    backup: BackupService,
    preferences: SettingsService,
    fake_clock: FakeClock,
    folder: Path,
    actors: Actors,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await preferences.apply(actors.admin, {DAILY_KEY: 1, WEEKLY_KEY: 0, MONTHLY_KEY: 0})
    automatic, _ = await _five_days(backup, fake_clock, folder)

    def unreadable(_folder: Path, _library: str) -> list[object]:
        raise PermissionError("denied")

    monkeypatch.setattr(service_module, "dated_in", unreadable)
    uncached_log(monkeypatch, service_module)
    with capture_logs() as logs:
        saved = await backup.run_scheduled()

    assert saved.is_file()
    assert all(entry.is_file() for entry in automatic)
    assert {"event": "backup.rotation_skipped", "reason": "PermissionError"}.items() <= next(
        line for line in logs if line["event"] == "backup.rotation_skipped"
    ).items()
    assert (await backup.keeping(ONE_DAY_ONLY)).readable is False
    with pytest.raises(NotThere):
        await backup.prune(actors.admin, ONE_DAY_ONLY, [])
    assert all(entry.is_file() for entry in automatic)


async def test_a_backup_folder_that_has_gone_keeps_and_deletes_nothing(
    backup: BackupService, folder: Path, actors: Actors, preferences: SettingsService
) -> None:
    folder.rmdir()

    shown = await backup.keeping(ONE_DAY_ONLY)

    assert (shown.folder, shown.readable, shown.kept, shown.going) == ("", False, (), ())
    with pytest.raises(
        NotThere, match=r"Sift couldn't open the backup folder, so it didn't delete anything\."
    ):
        await backup.prune(actors.admin, ONE_DAY_ONLY, [])
    assert await preferences.get_app(DAILY_KEY) == 7, "the figures were saved on a refusal"


async def test_only_files_still_there_are_counted_as_backups(
    backup: BackupService, fake_clock: FakeClock, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A folder by a backup's name is not one, and neither is a file taken away mid-listing."""
    automatic, by_hand = await _five_days(backup, fake_clock, folder)
    mine = await backup.library_mark()
    (folder / filename_for(fake_clock.now(), library=mine)).mkdir()
    taken_away = automatic[0]
    is_file = os.path.isfile

    def then_taken(entry: str) -> bool:
        there = is_file(entry)
        if Path(entry).name == taken_away.name:
            Path(entry).unlink(missing_ok=True)
        return there

    monkeypatch.setattr(os.path, "isfile", then_taken)

    shown = await backup.keeping(ONE_DAY_ONLY)

    assert shown.readable
    listed = [one.name for one, _ in shown.kept] + [one.name for one in shown.going]
    assert sorted(listed) == sorted(one.name for one in (*automatic[1:], by_hand))


async def test_a_backup_already_gone_when_its_turn_comes_frees_nothing_and_stops_nothing(
    backup: BackupService,
    preferences: SettingsService,
    fake_clock: FakeClock,
    folder: Path,
    actors: Actors,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Somebody deletes the oldest one while the new backup is being written."""
    await preferences.apply(actors.admin, {DAILY_KEY: 1, WEEKLY_KEY: 0, MONTHLY_KEY: 0})
    automatic, by_hand = await _five_days(backup, fake_clock, folder)
    uncached_log(monkeypatch, service_module)

    def meanwhile() -> bool:
        automatic[0].unlink(missing_ok=True)
        return False

    with capture_logs() as logs:
        saved = await backup.run_scheduled(stopped=meanwhile)

    assert sorted(entry.name for entry in folder.iterdir()) == sorted([saved.name, by_hand.name])
    rotated = next(line for line in logs if line["event"] == "backup.rotated")
    assert rotated["bytes"] == 100 + 200 + 300 + 400


async def test_the_schedules_rotation_logs_the_count_and_the_bytes(
    backup: BackupService,
    preferences: SettingsService,
    fake_clock: FakeClock,
    folder: Path,
    actors: Actors,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await preferences.apply(actors.admin, {DAILY_KEY: 1, WEEKLY_KEY: 0, MONTHLY_KEY: 0})
    automatic, by_hand = await _five_days(backup, fake_clock, folder)
    uncached_log(monkeypatch, service_module)

    with capture_logs() as logs:
        saved = await backup.run_scheduled()

    assert sorted(entry.name for entry in folder.iterdir()) == sorted([saved.name, by_hand.name])
    rotated = next(line for line in logs if line["event"] == "backup.rotated")
    assert (rotated["removed"], rotated["bytes"]) == (5, 1500)
    assert not any(entry.exists() for entry in automatic)


async def test_the_retired_age_rule_reads_and_writes_the_days_kept(
    preferences: SettingsService, actors: Actors
) -> None:
    """An older screen or script that still names the age rule moves the days kept; its "never"
    changes nothing, since the days kept cannot be none."""
    await preferences.apply(actors.admin, {"backup.keep_days": 14})
    assert await preferences.get_app(DAILY_KEY) == 14
    assert await preferences.get_app("backup.keep_days") == 14
    await preferences.apply(actors.admin, {"backup.keep_days": 0})
    assert await preferences.get_app(DAILY_KEY) == 14


@pytest.mark.parametrize("typed", ["soon", None])
async def test_the_retired_age_rule_refuses_what_is_no_number_of_days(
    preferences: SettingsService, actors: Actors, typed: object
) -> None:
    with pytest.raises(SettingError, match="Enter a number of days"):
        await preferences.apply(actors.admin, {"backup.keep_days": typed})
    assert await preferences.get_app(DAILY_KEY) == 7
