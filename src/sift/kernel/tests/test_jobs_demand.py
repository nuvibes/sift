# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the pool divides its workers on: the rows a claim would take now and those running, so work
that cannot run takes no room, with the background's rows counted apart."""

from __future__ import annotations

import time

import pytest

from sift.kernel.jobs import JobQueue, queue_claim, queue_switchboard
from sift.kernel.jobs.holding import Pause
from sift.kernel.jobs.switchboard import QuietHold
from sift.kernel.tests.jobs_helpers import WORKER, noop_handler

pytestmark = [pytest.mark.usefixtures("clean_handlers"), pytest.mark.integration]

KINDS = ("a", "b", "c")
EVERY_ROW = 100_000

#: Every kind, timing, storage, wait, urgency and set of products together, each waiting once.
_EVERY_WAIT = """
WITH kinds(k) AS (VALUES ('a'), ('b'), ('c')),
     timings(m) AS (VALUES (NULL), ('now'), ('quiet')),
     storages(s) AS (VALUES (NULL), ('near'), ('far')),
     waits(w) AS (VALUES (NULL), (500), (9999999999)),
     urgencies(u) AS (VALUES (100), (200)),
     payloads(p) AS (VALUES ('{}'), ('{"products": ["faces"]}'), ('{"products": ["faces", "x"]}'))
INSERT INTO jobs (id, type, state, payload, priority, created_at, updated_at, timing, storage, run_after)
SELECT printf('%s-%s-%s-%s-%s-%s', k, m, s, w, u, p), k, 'queued', p, u, 1, 1, m, s, w
  FROM kinds, timings, storages, waits, urgencies, payloads
"""

_WAITING = """
WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < ?1)
INSERT INTO jobs (id, type, state, payload, priority, created_at, updated_at, storage)
SELECT printf('%s-%s-%s-%06d', ?2, ?3, ?5, i), ?2, ?3, '{}', ?4, 1, 1, ?5 FROM n
"""


async def _add(
    queue: JobQueue,
    kind: str,
    count: int,
    *,
    state: str = "queued",
    priority: int = 100,
    storage: str | None = None,
) -> None:
    async with queue._db.write() as connection:
        await connection.execute(_WAITING, (count, kind, state, priority, storage))


@pytest.mark.parametrize(
    ("open_now", "full", "pause", "not_ready"),
    [
        (True, set(), Pause(), set()),
        (False, {"far"}, Pause(), set()),
        (True, {"far"}, Pause(products=frozenset({"faces"})), set()),
        (False, {"near", "far"}, Pause(types=frozenset({"b"})), {"c"}),
    ],
    ids=["everything may run", "quiet and one storage full", "a product paused", "little may run"],
)
async def test_the_rows_counted_are_the_rows_the_claim_takes(
    job_queue: JobQueue,
    monkeypatch: pytest.MonkeyPatch,
    open_now: bool,
    full: set[str],
    pause: Pause,
    not_ready: set[str],
) -> None:
    for kind in KINDS:
        noop_handler(kind)

    async def held() -> QuietHold:
        return QuietHold(open=open_now, types=frozenset({"a"}))

    async def cannot_run() -> set[str]:
        return not_ready

    monkeypatch.setattr(job_queue, "_held", held)
    monkeypatch.setattr(job_queue, "_not_ready_types", cannot_run)
    monkeypatch.setattr(queue_claim, "full_storages", lambda: full)
    monkeypatch.setattr(queue_switchboard, "full_storages", lambda: full)
    monkeypatch.setattr(job_queue, "_clock", time.time)
    # One kind reads its file and the other does not: only the first waits for a full storage.
    job_queue.reads_its_file = {"a"}
    async with job_queue._db.write() as connection:
        await connection.execute(_EVERY_WAIT)

    counted = await job_queue.demand_by_type(KINDS, most=EVERY_ROW, pause=pause)

    taken: tuple[dict[str, int], dict[str, int]] = ({}, {})
    limits = dict.fromkeys(pause.types, 0)
    while job := await job_queue.claim(WORKER, limits=limits, pause=pause):
        behind = taken[job.priority >= 200]
        behind[job.type] = behind.get(job.type, 0) + 1
    assert taken[0] and taken[1]
    assert counted == taken

    # Running now, the same rows still count.
    assert await job_queue.demand_by_type(KINDS, most=EVERY_ROW, pause=pause) == taken


async def test_work_that_no_worker_can_take_asks_for_nothing(job_queue: JobQueue) -> None:
    await _add(job_queue, "a", 3, state="blocked")
    await _add(job_queue, "b", 3, state="paused")
    await _add(job_queue, "c", 3, state="done")

    assert await job_queue.demand_by_type(KINDS, most=8, pause=Pause()) == ({}, {})


async def test_a_paused_kind_still_counts_what_it_is_running(job_queue: JobQueue) -> None:
    await _add(job_queue, "a", 3)
    await _add(job_queue, "a", 2, state="running")
    paused = Pause(types=frozenset({"a"}))

    assert await job_queue.demand_by_type(KINDS, most=8, pause=paused) == ({"a": 2}, {})


async def test_only_the_kinds_asked_for_are_counted(job_queue: JobQueue) -> None:
    await _add(job_queue, "a", 2)
    await _add(job_queue, "b", 2, state="running")
    await _add(job_queue, "c", 2, state="running")

    assert await job_queue.demand_by_type(["a", "b"], most=8, pause=Pause()) == (
        {"a": 2, "b": 2},
        {},
    )


async def test_a_long_queue_is_counted_no_further_than_the_workers_need(
    job_queue: JobQueue,
) -> None:
    await _add(job_queue, "a", 3000)
    await _add(job_queue, "a", 3000, storage="near")
    await _add(job_queue, "b", 3000, priority=200)
    await _add(job_queue, "b", 5, priority=200, state="running")

    # Eight unmarked and eight on the storage; eight waiting and the five that run.
    assert await job_queue.demand_by_type(KINDS, most=8, pause=Pause()) == ({"a": 16}, {"b": 13})


@pytest.mark.parametrize("analysed", [True, False])
async def test_the_count_never_walks_the_queue(job_queue: JobQueue, analysed: bool) -> None:
    await _add(job_queue, "a", 3000)
    await _add(job_queue, "a", 3000, storage="near")
    await _add(job_queue, "b", 3000, state="done")
    if analysed:
        async with job_queue._db.write() as connection:
            await connection.execute("ANALYZE")
    demand = queue_switchboard._DEMAND_BY_TYPE
    explained = "EXPLAIN QUERY PLAN " + demand  # nosemgrep: sift-no-string-built-sql
    plan = await job_queue._db.fetch_all(
        explained,  # nosemgrep: sift-no-string-built-sql
        {
            "types": '["a", "b"]',
            "kinds": '["a", "b"]',
            "highest": 0,
            "background": 200,
            "lowest": 1000,
            "open": True,
            "quiet": "[]",
            "products": None,
            "unnamed": "[]",
            "full": "[]",
            "reads": "[]",
            "now": 1,
            "most": 8,
        },
    )
    steps = [str(row["detail"]) for row in plan]
    seeks = [step for step in steps if " USING " in step and "ix_jobs" in step]
    assert not [step for step in steps if step.startswith("SCAN") and "ix_jobs" in step], steps
    for index, key in (
        ("ix_jobs_claim_heads", "(type=? AND timing=? AND priority>? AND priority<?)"),
        ("ix_jobs_given_way", "(storage=? AND type=? AND timing=? AND priority>? AND priority<?)"),
        ("ix_jobs_queued_later", "(run_after>? AND run_after<?)"),
        ("ix_jobs_by_type", "(type=? AND state=?)"),
    ):
        assert [step for step in seeks if index in step and step.endswith(key)], (index, steps)
