# SPDX-License-Identifier: AGPL-3.0-or-later
"""A folder made, renamed or moved in a library folder that stops answering: refused in a sentence
instead of waited for without end, and what the disk does late is undone, since the person was told
nothing changed."""

from __future__ import annotations

import errno
import os
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import lanes, library_write
from sift.kernel.library_write import (
    FOLDER_TOO_LONG,
    LibraryWriteRefused,
    because,
    check_folder_may_change,
    check_may_change,
    create_directory,
    deletes_anyway,
    move_directory,
    those_kept,
)
from sift.kernel.storage_waits import NOT_ANSWERING
from sift.kernel.tests.silent_disk import SilentDisk

pytestmark = [pytest.mark.unit, pytest.mark.anyio]


@pytest.fixture
def base(tmp_path: Path) -> Path:
    (tmp_path / "library" / "Holidays").mkdir(parents=True)
    return tmp_path / "library"


@pytest.fixture
def disk(monkeypatch: pytest.MonkeyPatch, base: Path) -> Iterator[SilentDisk]:
    silent = SilentDisk(monkeypatch, library=base)
    yield silent
    silent.release()


def _making(base: Path) -> Awaitable[Any]:
    return create_directory(base, "Trips")


def _moving(base: Path) -> Awaitable[Any]:
    return move_directory(base / "Holidays", base / "Trips")


#: What hangs, whose call it is, and what is asked; `after`, the disk does it and then says nothing.
STEPS: dict[str, tuple[Any, str, Callable[[Path], Awaitable[Any]], bool]] = {
    "whether Sift may write": (library_write, "check_folder_writable", check_may_change, False),
    "a new folder, if the name is taken": (os.path, "exists", _making, False),
    "a new folder": (os, "mkdir", _making, False),
    "a new folder, made late": (os, "mkdir", _making, True),
    "a move, if the name is taken": (os.path, "exists", _moving, False),
    "a move": (os, "rename", _moving, False),
    "a move, made late": (os, "rename", _moving, True),
}


@pytest.mark.parametrize("step", STEPS)
async def test_a_folder_change_nobody_answers_is_refused_and_leaves_nothing_changed(
    disk: SilentDisk, base: Path, step: str
) -> None:
    module, name, asks, after = STEPS[step]
    disk.hangs(module, name, about=base, after=after)
    with pytest.raises(LibraryWriteRefused) as refused:
        await asks(base)
    assert str(refused.value) == NOT_ANSWERING
    assert lanes.stuck() == {"library": 1}

    await disk.answers()
    assert [one.name for one in base.iterdir()] == ["Holidays"], "the late change was undone"


async def test_a_task_is_told_the_folder_stopped_answering_so_it_can_wait(
    disk: SilentDisk, base: Path
) -> None:
    disk.hangs(library_write, "check_folder_writable", about=base)
    with pytest.raises(lanes.StoppedAnswering):
        await check_folder_may_change(base)
    assert lanes.stuck() == {"library": 1}


async def test_a_file_on_a_silent_disk_is_not_said_to_be_free_to_go(
    disk: SilentDisk, base: Path
) -> None:
    disk.hangs(library_write, "may_delete", about=base)
    assert not await deletes_anyway(base / "Holidays")
    assert lanes.stuck() == {"library": 1}


async def test_every_file_of_a_folder_that_stops_answering_stays(
    disk: SilentDisk, base: Path
) -> None:
    targets = [base / "one.mp4", base / "two.mp4"]
    disk.hangs(library_write, "may_delete", about=base)
    assert await those_kept(base, targets, seconds=60) == set(targets)
    # None is asked about once the time is up.
    assert await those_kept(base, targets, seconds=0) == set()


async def test_a_path_too_long_is_said_so_before_the_folder_is_made_and_after_a_refusal(
    base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    refused = OSError(errno.ENAMETOOLONG, "too long")
    assert because(refused) == " because its full path is too long for Windows"

    monkeypatch.setattr(library_write, "too_long", lambda _path: True)
    with pytest.raises(LibraryWriteRefused, match=FOLDER_TOO_LONG):
        await create_directory(base, "Trips")
    assert not (base / "Trips").exists()
