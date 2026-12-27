# SPDX-License-Identifier: AGPL-3.0-or-later
"""The made disk gives up quickly on the hang it plants and on nothing else."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from sift.kernel import lanes
from sift.kernel.tests.silent_disk import ALLOWED, Patience, Released, SilentDisk

#: Longer than the made disk waits for a planted hang, and far inside the product's own waits.
_SLOW = ALLOWED * 3


def _slow_and_honest(path: Path) -> bool:
    time.sleep(_SLOW)
    return path.is_dir()


async def test_a_slow_honest_call_is_not_a_hang_before_one_is_planted_or_after_it_answers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "library"
    folder.mkdir()
    disks = SilentDisk(monkeypatch, library=folder)
    own = (lanes.FIRST_ANSWER_SECONDS, lanes.NO_PROGRESS_SECONDS)
    assert min(own) > _SLOW * 10

    assert await lanes.read(folder, lambda: _slow_and_honest(folder))

    disks.hangs(os, "stat", about=folder)
    started = time.monotonic()
    with pytest.raises(lanes.StoppedAnswering):
        await lanes.read(folder, lambda: os.stat(folder))
    assert time.monotonic() - started < _SLOW * 4, "the planted hang is given up quickly"

    await disks.answers()
    assert own == (lanes.FIRST_ANSWER_SECONDS, lanes.NO_PROGRESS_SECONDS)
    assert await lanes.read(folder, lambda: _slow_and_honest(folder))


def test_the_waits_are_short_only_while_what_a_test_planted_blocks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    own = (lanes.FIRST_ANSWER_SECONDS, lanes.NO_PROGRESS_SECONDS)
    released = Released(Patience(monkeypatch))
    assert own == (lanes.FIRST_ANSWER_SECONDS, lanes.NO_PROGRESS_SECONDS), "short before a hang"

    released.patience.short()
    assert (lanes.FIRST_ANSWER_SECONDS, lanes.NO_PROGRESS_SECONDS) == (ALLOWED, ALLOWED)
    released.set()
    released.patience.own()
    assert own == (lanes.FIRST_ANSWER_SECONDS, lanes.NO_PROGRESS_SECONDS)

    released.clear()
    assert (lanes.FIRST_ANSWER_SECONDS, lanes.NO_PROGRESS_SECONDS) == (ALLOWED, ALLOWED)
