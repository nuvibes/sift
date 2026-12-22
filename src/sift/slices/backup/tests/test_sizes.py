# SPDX-License-Identifier: AGPL-3.0-or-later
"""The carried folders' sizes are walked off every request: one walk at a time, never side by side,
ended by the library's close, and walked again when old, asked again or replaced."""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path

import pytest

from sift.kernel.db import Database
from sift.slices.backup import sizes
from sift.slices.backup.service import BackupService
from sift.testing.eventually import EVENTUALLY_SECONDS
from sift.testing.fixtures import FakeClock
from sift.testing.tools import ON_WINDOWS, junction

pytestmark = pytest.mark.anyio


class HeldWalk:
    """`_measure` held until released, counting the folders it was asked to walk."""

    def __init__(self) -> None:
        self.released = threading.Event()
        self.started = threading.Event()
        self.walked: list[Path] = []
        self.stopped: list[threading.Event] = []

    def __call__(self, folder: Path, stop: threading.Event) -> tuple[int, int]:
        self.walked.append(folder)
        self.stopped.append(stop)
        self.started.set()
        self.released.wait(timeout=30)
        return 1, 2


@pytest.fixture
def held(monkeypatch: pytest.MonkeyPatch) -> HeldWalk:
    walk = HeldWalk()
    monkeypatch.setattr(sizes, "_measure", walk)
    return walk


async def test_two_asks_while_a_walk_runs_start_one_walk(
    backup: BackupService, held: HeldWalk
) -> None:
    """Every open Backup pane asks as it draws; the folders are walked once, never side by side."""
    first = await backup.contents()
    second = await backup.contents()
    await asyncio.to_thread(held.started.wait, EVENTUALLY_SECONDS)
    assert [backup.sizes.measuring] == [True]
    assert [one["files"] for one in first] == [None] * 3
    assert [one["files"] for one in second] == [None] * 3
    held.released.set()
    await backup.sizes.settled()
    assert held.walked == [one.path for one in backup.carried()], "each folder once, in turn"
    assert not backup.sizes.measuring
    assert [(one["files"], one["bytes"]) for one in await backup.contents()] == [(1, 2)] * 3
    assert len(held.walked) == 3, "figures that stand are not walked again"


async def test_figures_that_have_stood_too_long_are_measured_again(
    backup: BackupService, held: HeldWalk, fake_clock: FakeClock
) -> None:
    held.released.set()
    backup.sizes.ask()
    await backup.sizes.settled()
    assert await backup.contents() and len(held.walked) == 3
    fake_clock.advance(sizes.SIZES_STAND_SECONDS)
    told = await backup.contents()
    assert [one["files"] for one in told] == [1] * 3, "the old figures stand while it walks"
    await backup.sizes.settled()
    assert len(held.walked) == 6


async def test_an_ask_to_measure_again_during_a_walk_walks_once_more_after_it(
    backup: BackupService, held: HeldWalk
) -> None:
    """A backup taken while the folders are walked asks again, so its figures are not the walk's."""
    backup.sizes.ask()
    await asyncio.to_thread(held.started.wait, EVENTUALLY_SECONDS)
    backup.sizes.ask(again=True)
    held.released.set()
    await backup.sizes.settled()
    assert len(held.walked) == 6


async def test_the_library_closing_ends_the_walk(
    backup: BackupService, prepared_db: Database, held: HeldWalk
) -> None:
    """Left running, the walk would hold a thread past the close; the close stops it."""
    backup.sizes.ask()
    await asyncio.to_thread(held.started.wait, EVENTUALLY_SECONDS)
    await prepared_db.close()
    assert held.stopped[0].is_set()
    assert not backup.sizes.measuring
    held.released.set()
    await prepared_db.connect()


async def test_a_walk_begun_before_a_restore_goes_round_again(
    backup: BackupService, held: HeldWalk
) -> None:
    backup.sizes.ask()
    await asyncio.to_thread(held.started.wait, EVENTUALLY_SECONDS)
    backup.sizes.forget()
    held.released.set()
    await backup.sizes.settled()
    assert len(held.walked) == 6, "the folder in hand is dropped and the walk goes round again"
    assert [one["files"] for one in await backup.contents()] == [1] * 3


async def test_a_walk_that_fails_is_logged_and_the_next_ask_walks_again(
    backup: BackupService, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_folder: Path, _stop: threading.Event) -> tuple[int, int]:
        raise RuntimeError("unreadable")

    monkeypatch.setattr(sizes, "_measure", broken)
    backup.sizes.ask()
    await backup.sizes.settled()
    await asyncio.sleep(0)
    assert not backup.sizes.measuring
    assert [one["files"] for one in await backup.contents()] == [None] * 3


def test_a_set_stop_ends_the_walk_before_it_lists_anything(tmp_path: Path) -> None:
    (tmp_path / "one.jpg").write_bytes(b"FACE")
    stop = threading.Event()
    assert sizes._measure(tmp_path, stop) == (1, 4)
    stop.set()
    assert sizes._measure(tmp_path, stop) == (0, 0)


def test_a_junction_or_a_link_is_never_followed(tmp_path: Path) -> None:
    """One pointing elsewhere would count what is not the library's; one back up, for ever."""
    root = tmp_path / "faces"
    root.mkdir()
    (root / "one.jpg").write_bytes(b"FACE")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "not-ours.jpg").write_bytes(b"x" * 100)
    if ON_WINDOWS:
        junction(root / "pointed", elsewhere)
    else:
        (root / "pointed").symlink_to(elsewhere, target_is_directory=True)
    assert sizes._measure(root, threading.Event()) == (1, 4)
