# SPDX-License-Identifier: AGPL-3.0-or-later
"""A pass whose sub-tasks and carrier were paused one by one: nothing of it will start, so it says
Paused, not that it waits for the passes running beside it."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from sift.kernel.db import Database
from sift.kernel.jobs import register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.holding import Holding, Pause
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.jobs.queue_rows import LiveWork
from sift.kernel.jobs.switchboard import Switchboard
from sift.slices.media_jobs.activity_families import _families
from sift.slices.media_jobs.router import KindOfWork
from sift.slices.media_jobs.router_controls import PAUSED

pytestmark = pytest.mark.integration


async def _kept(_pause: Pause) -> None:
    return None


@dataclass
class _Pool:
    concurrency: int = 5
    limits: dict[str, int] = field(default_factory=dict)
    holding: Holding = field(default_factory=lambda: Holding(lambda: None, keep=_kept))

    def found_nothing_within(self, seconds: float) -> bool:
        return False


async def _nothing(_context: object) -> None:
    return None


def _register() -> None:
    register_handler("spotting", _nothing, name="Spotting", family=Family.IDENTIFY)
    # A sub-task with nothing to do and not paused: the pass's own Pause was never pressed.
    register_handler("matching", _nothing, name="Matching", family=Family.IDENTIFY)
    register_handler(
        "spotting_file",
        _nothing,
        name="Spotting file",
        family=Family.IDENTIFY,
        carries_products=True,
    )
    register_handler(
        "making_file", _nothing, name="Making file", family=Family.GENERATE, carries_products=True
    )


WORK = {
    "spotting": KindOfWork(done=0, outstanding=1, failed=0, waiting=1, total=1),
    "spotting_file": KindOfWork(done=0, outstanding=50, failed=0),
}
LIVE = [
    LiveWork(
        type="spotting_file", pressed=False, products=("faces",), again=False, count=50, since=0
    )
]


async def _identify(temp_db: Database, pool: _Pool, **more: object) -> tuple[str | None, bool]:
    await temp_db.initialize_schema()
    book = Ledger(temp_db, families_of={})
    await book.start()
    rows = await _families(
        {**WORK, **more.pop("work", {})},  # type: ignore[dict-item]
        book,
        Switchboard(),
        pool=pool,  # type: ignore[arg-type]
        held={},
        queue=object(),  # type: ignore[arg-type]
        live=[*LIVE, *more.pop("live", [])],  # type: ignore[misc]
    )
    row = rows["identify"]
    return row.reason, row.paused


async def test_a_pass_whose_every_task_is_paused_one_by_one_says_paused(temp_db: Database) -> None:
    _register()
    pool = _Pool()
    pool.holding.held = frozenset({"spotting", "spotting_file"})

    assert await _identify(temp_db, pool) == (PAUSED, True)


async def test_a_pass_with_one_task_free_is_not_said_paused(temp_db: Database) -> None:
    _register()
    pool = _Pool()
    pool.holding.held = frozenset({"spotting"})
    reason, paused = await _identify(temp_db, pool)
    assert reason != PAUSED and not paused, "its carrier's tasks run"

    pool.holding.held = frozenset({"spotting_file"})
    reason, paused = await _identify(temp_db, pool)
    assert reason != PAUSED and not paused, "its own task runs"


async def test_a_pass_held_by_another_pass_s_carrier_is_not_said_paused(
    temp_db: Database,
) -> None:
    """Smart Search's files wait in Identify's carrier: its own Resume would not start that, so the
    pause is Identify's to say."""
    _register()
    register_handler("describing", _nothing, name="Describing", family=Family.SEMANTIC)
    register_handler("clearing", _nothing, name="Clearing", family=Family.SEMANTIC)
    pool = _Pool()
    pool.holding.held = frozenset({"describing", "spotting_file"})
    work = {**WORK, "describing": KindOfWork(done=0, outstanding=2, failed=0)}
    live = [
        LiveWork(
            type="spotting_file",
            pressed=False,
            products=("meaning",),
            again=False,
            count=9,
            since=0,
        )
    ]
    await temp_db.initialize_schema()
    book = Ledger(temp_db, families_of={})
    await book.start()

    rows = await _families(
        work,
        book,
        Switchboard(),
        pool=pool,  # type: ignore[arg-type]
        held={},
        queue=object(),  # type: ignore[arg-type]
        live=live,
    )

    assert rows["semantic"].outstanding == 11
    assert rows["semantic"].reason != PAUSED and not rows["semantic"].paused
