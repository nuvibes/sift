# SPDX-License-Identifier: AGPL-3.0-or-later
"""A task set to Only when you press Run now is on: Activity never reads it as switched off.

Read through the switches the app itself declares, so a retired on/off key read from a When is
the case under test, not a stand-in for it.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

import sift.main  # noqa: F401 (every retired switch is declared by it)
from sift.kernel.jobs import Switch, Switchboard, register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.quiet_hours import WHEN_PRESS
from sift.kernel.settings_registry import get_registered, get_retired
from sift.slices import dedup, library_roots, stash_boxes, suggestions
from sift.slices.media_jobs.activity_families import _families
from sift.wiring.imports import _declare_switches

PRESS_ONLY = (
    library_roots.SCAN,
    dedup.DEDUP_SCAN,
    suggestions.SUGGESTION_SCAN,
    stash_boxes.STASH_SWEEP,
)


class _EveryTaskOnPress:
    """Settings where every task's When is Only when you press Run now."""

    async def get_app(self, key: str) -> Any:
        retired = get_retired(key)
        if retired is not None:
            return retired.read(tuple(WHEN_PRESS for _ in retired.into))
        declared = get_registered(key)
        return WHEN_PRESS if key.endswith(".when") else getattr(declared, "default", None)


def _board() -> Switchboard:
    board = Switchboard()
    _declare_switches(SimpleNamespace(switchboard=board), _EveryTaskOnPress())  # type: ignore[arg-type]
    return board


@pytest.mark.parametrize("job_type", PRESS_ONLY)
async def test_work_only_a_press_starts_is_refused_unpressed_and_never_read_as_off(
    job_type: str,
) -> None:
    board = _board()

    assert await board.refusal(job_type) is not None, "nothing starts it on its own"
    assert await board.refusal(job_type, pressed=True) is None, "a press still runs it"
    assert await board.shown_off(job_type) is False


async def test_scan_set_to_run_only_on_a_press_reads_as_on() -> None:
    async def nothing(_context: object) -> None:
        return None

    register_handler(library_roots.SCAN, nothing, name="Scanning folder", family=Family.SCAN)

    families = await _families({}, None, _board())

    assert families["scan"].on is True


async def test_a_switch_that_is_not_a_when_still_reads_as_off() -> None:
    async def off() -> bool:
        return False

    async def nothing(_context: object) -> None:
        return None

    register_handler("walking", nothing, name="Walking", family=Family.SCAN)
    board = Switchboard()
    board.declare(Switch(key="feature.enabled", refusal="Off.", on=off), "walking")

    assert await board.shown_off("walking") is True
    assert (await _families({}, None, board))["scan"].on is False
