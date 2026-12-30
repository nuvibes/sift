# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pages behind a press rest for a share of what they hold the writer for, whatever a sleep
runs over: a clock that wakes late does not slow a guest's files and counts."""

from __future__ import annotations

import math
from types import SimpleNamespace
from typing import cast

import pytest

from sift.kernel.access import visibility_refill
from sift.kernel.db import Database
from sift.kernel.db_writer import PAGE_PAUSE_SHARE

PAGES = 200
HELD = 0.027
#: A clock that wakes a sleeper only on its next tick.
TICK = 1 / 64


class _Library:
    """Stands for the database, which these pages never read."""


async def _rested(monkeypatch: pytest.MonkeyPatch, late: float = 0.0) -> float:
    """The seconds slept over a run of `PAGES` pages, each woken on a tick and `late` past it."""
    now, slept, left = 1000.0, 0.0, PAGES

    async def sleep(seconds: float) -> None:
        nonlocal now, slept
        over = math.ceil((now + seconds) / TICK) * TICK + late - now
        now, slept = now + over, slept + over

    async def page(_database: Database, paced: visibility_refill.Paced) -> bool:
        nonlocal now, left
        began, left = now, left - 1
        now += HELD
        paced.held(paced.fold, began)
        return left > 0

    clock = SimpleNamespace(monotonic=lambda: now)
    monkeypatch.setattr(visibility_refill, "time", clock)
    monkeypatch.setattr(visibility_refill, "asyncio", SimpleNamespace(sleep=sleep))
    monkeypatch.setattr(visibility_refill, "next_page", page)
    library = cast(Database, _Library())
    visibility_refill._ASKED.add(library)
    await visibility_refill._run(library)
    assert left == 0
    return slept


async def test_pages_rest_for_their_share_on_a_clock_that_wakes_late(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    due = PAGES * HELD * PAGE_PAUSE_SHARE
    assert due - 2 * TICK <= await _rested(monkeypatch) <= due + 2 * TICK


async def test_one_long_sleep_does_not_end_the_rests(monkeypatch: pytest.MonkeyPatch) -> None:
    # Woken a second late each time, the pages still rest again soon after.
    due = PAGES * HELD * PAGE_PAUSE_SHARE
    rests = await _rested(monkeypatch, late=1.0)
    each = visibility_refill.MOST_AHEAD + visibility_refill.LEAST_REST + HELD * PAGE_PAUSE_SHARE
    assert rests >= due / each
