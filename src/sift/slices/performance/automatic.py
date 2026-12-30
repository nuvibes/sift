# SPDX-License-Identifier: AGPL-3.0-or-later
"""The numbers an earlier version's benchmark wrote into the settings, put back on Automatic.

It wrote what it measured where a person types a number, so the two read alike. Once per library,
each stored number that was the benchmark's becomes Automatic, which now uses what was measured;
any other is a person's and stays."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Final

from sift.kernel.db import Database
from sift.kernel.log import get_logger
from sift.kernel.vocabulary import VIA_BENCHMARK
from sift.slices.performance.benchmark import RECEIPTS, Changed, label_of, receipt_title
from sift.slices.performance.rates import RatesStore
from sift.slices.performance.runner import SelfTestRunner
from sift.slices.performance.selftest_advice import AS_MEASURED

log = get_logger(__name__)

#: Under the History line, whose Undo puts each number back as one set by hand.
SETTLED_DETAIL: Final = (
    "These numbers came from the benchmark. Automatic uses the newest number the benchmark "
    "measured, so running the benchmark again now updates each one. Undo puts the earlier numbers "
    "back, unless a setting was changed since."
)

#: The last change made to one setting, whoever made it.
_LAST_CHANGE = """
SELECT d.actor_kind, d.actor_id, d.payload
FROM workbench_decision_subjects s JOIN workbench_decisions d ON d.id = s.decision_id
WHERE s.kind = 'setting' AND s.subject_id = ?
ORDER BY d.decided_at DESC, d.rowid DESC LIMIT 1
"""


async def settle_stored_numbers(
    database: Database,
    rates: RatesStore,
    runner: SelfTestRunner,
    *,
    current: Callable[[], Awaitable[dict[str, int]]],
    save: Callable[..., Awaitable[str | None]],
) -> dict[str, int]:
    """The numbers that became Automatic, by setting. The benchmark's are those it was the last to
    write, by History, and those equal to what it recommends, which a press of its Apply stored.
    `save` writes them as Sift, with one History line. Safe to run twice."""
    if await rates.numbers_settled():
        return {}
    stored = await current()
    advised = await runner.advised(stored)
    moving = [
        Changed(key=key, label=label_of(key), before=number, after=AS_MEASURED)
        for key, number in stored.items()
        if number != AS_MEASURED
        and (number == advised.get(key) or await _benchmark_wrote(database, key, number))
    ]
    if moving:
        for one in moving:
            await runner.keep_number(one.key, one.before)
        await save(
            {one.key: AS_MEASURED for one in moving},
            via=VIA_BENCHMARK,
            queue=RECEIPTS,
            title=receipt_title(moving),
            detail=SETTLED_DETAIL,
        )
    await rates.keep_numbers_settled()
    log.info(
        "performance.automatic.settled",
        automatic=[one.key for one in moving],
    )
    return {one.key: one.before for one in moving}


async def _benchmark_wrote(database: Database, key: str, number: int) -> bool:
    row = await database.fetch_one(_LAST_CHANGE, (key,))
    if row is None or (row["actor_kind"], row["actor_id"]) != ("sift", VIA_BENCHMARK):
        return False
    changes = json.loads(str(row["payload"])).get("changes", ())
    return any(one["key"] == key and json.loads(one["after"]) == number for one in changes)
