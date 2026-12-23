# SPDX-License-Identifier: AGPL-3.0-or-later
"""The stage tally runs on the event loop for every timed stage: what one costs does not grow with
how many the run has had, so it cannot hold the loop however long a pass goes on."""

from __future__ import annotations

import sys
from typing import Any, cast

from sift.kernel.jobs.families import Family
from sift.kernel.jobs.ledger import CURRENT_FAMILY, Ledger

_EVENTS = 300_000
_STAGES = tuple(f"probe.stage_{n}" for n in range(12))


def _calls_of_one(ledger: Ledger) -> int:
    calls = 0

    def counted(_frame: Any, event: str, _arg: Any) -> None:
        nonlocal calls
        calls += event in {"call", "c_call"}

    sys.setprofile(counted)
    try:
        ledger.stage(_STAGES[0], 1.0)
    finally:
        sys.setprofile(None)
    return calls


def test_the_stage_tally_costs_the_same_at_three_hundred_thousand_stages() -> None:
    ledger = Ledger(cast(Any, None), families_of={"probe": Family.GENERATE})
    token = CURRENT_FAMILY.set(Family.GENERATE)
    try:
        run = ledger.started("probe")
        for stage in _STAGES:
            ledger.stage(stage, 1.0)
        before = _calls_of_one(ledger)
        for n in range(_EVENTS):
            ledger.stage(_STAGES[n % len(_STAGES)], 1.0)
        after = _calls_of_one(ledger)
    finally:
        CURRENT_FAMILY.reset(token)

    assert after == before > 0
    assert set(run.stages) == set(_STAGES), "one tally a stage, none an event"
    assert sum(one.n for one in run.stages.values()) == _EVENTS + len(_STAGES) + 2
