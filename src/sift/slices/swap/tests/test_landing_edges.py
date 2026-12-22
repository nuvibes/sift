# SPDX-License-Identifier: AGPL-3.0-or-later
"""The edges of adding what a swap received: a full disk while a file waits its turn, and an end
that finds nothing left to start."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from sift.slices.swap.receiving import _Receiving
from sift.testing.eventually import EVENTUALLY_SECONDS


def _half(**fields: Any) -> Any:
    """A receiving half with only what the landing loop reads."""

    async def say(_words: str) -> None:
        return None

    half: Any = object.__new__(_Receiving)
    half.__dict__.update(
        {
            "live": SimpleNamespace(short_id="s1", context=SimpleNamespace(), say=say),
            "landing": asyncio.Queue(),
            "landing_tasks": set(),
            "landing_session": object(),
            "done_files": set(),
            "disk_full": False,
            "_gate": asyncio.Semaphore(1),
        }
        | fields
    )
    return half


async def test_a_full_disk_stops_the_adding_before_the_next_file_is_taken() -> None:
    half = _half(disk_full=True)
    half.landing.put_nowait((0, Path("a.part"), "d", 1))
    await asyncio.wait_for(half.land_each(), EVENTUALLY_SECONDS)
    assert half.landing.qsize() == 1, "the file waits staged for a later swap"
    assert half._gate._value == 1, "its place is given back"


async def test_an_end_cut_short_while_it_waits_for_a_place_starts_nothing() -> None:
    half = _half()
    half.landing.put_nowait((0, Path("a.part"), "d", 1))
    asked = iter([False, True])
    half._stop_adding = lambda _deadline: next(asked)
    started: list[int] = []
    half._start_landing = lambda _gate, index, _path, _digest: started.append(index)
    await asyncio.wait_for(half.land_the_rest(), EVENTUALLY_SECONDS)
    assert started == [] and half.landing.qsize() == 1
    assert half._gate._value == 1
