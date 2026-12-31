# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file's task over three products writes each product's result and little else: the products
write no progress of their own inside it, and the task checks for a cancel only between them."""

from __future__ import annotations

from contextlib import nullcontext
from functools import partial
from typing import Any

import pytest

from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.jobs import JobBlocked, JobContext, JobQueue, register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.log import JobCost, costing
from sift.slices import faces, semantic, watermarks
from sift.slices.faces.models import ScanStatus
from sift.slices.importing import IDENTIFY_FILE, Product, ProductRegistry
from sift.slices.importing.jobs import build_file
from sift.slices.semantic.records import LibrarySet

#: The products' three results, the task's progress after each (the bar a running row draws), and
#: the two cancel checks between products. Before: thirteen, the products marking their own
#: progress, the task marking 1.0 twice, and a cancel check ahead of the first product too.
MOST_WRITES = 8


class _Results:
    """Each product's service as far as a file's task reaches it: one write for its result."""

    def __init__(self, database: Database, refusing: str | None = None) -> None:
        self._database = database
        self._refusing = refusing
        self.made: list[str] = []

    async def _write(self, product: str) -> None:
        if product == self._refusing:
            raise JobBlocked(f"{product} waits")
        async with self._database.write() as connection:
            await connection.execute("SELECT 1")
        self.made.append(product)

    async def enabled(self) -> bool:
        return True

    async def weights_problem(self, **_kwargs: Any) -> None:
        return None

    async def wants_a_look(self, _asset_id: str, **_kwargs: Any) -> bool:
        return True

    async def scan(self, _asset_id: str, **_kwargs: Any) -> ScanStatus:
        await self._write("faces")
        return ScanStatus.NO_FACES

    async def fingerprints_match_file(self, _asset_id: str) -> bool:
        return False

    async def library_set(self) -> LibrarySet:
        return LibrarySet(reading="standard")

    async def describe_asset(self, _asset_id: str, **_kwargs: Any) -> int:
        await self._write("meaning")
        return 0

    async def read_asset(self, _asset_id: str) -> None:
        await self._write("watermarks")


def _registry(results: _Results) -> ProductRegistry:
    service: Any = results

    async def night() -> str:
        return "23:00"

    async def nothing(*_args: Any) -> Any:
        return None

    registry = ProductRegistry(night_start=night)
    for key, build in (
        ("faces", partial(faces.scan_file, service=service)),
        ("meaning", partial(semantic.describe_file, service=service)),
        ("watermarks", partial(watermarks.read_one, service=service)),
    ):
        registry.register(
            Product(
                key=key, family=Family.IDENTIFY, label=key, help=key, switched_on=nothing,
                lack=nothing, lacking_among=nothing, build=build,
            )
        )  # fmt: skip
    return registry


async def _claimed(job_queue: JobQueue) -> JobContext:
    async def nothing(_context: JobContext) -> None:
        return None

    register_handler(IDENTIFY_FILE, nothing, name="Making what one file lacks")
    payload = {
        "asset_id": "01JAA000000000000000000000",
        "products": ["faces", "meaning", "watermarks"],
    }
    job_id = await job_queue.enqueue(IDENTIFY_FILE, payload)
    worker = new_id()
    job = await job_queue.claim(worker)
    assert job is not None and job.id == job_id
    return JobContext(job=job, worker_id=worker, queue=job_queue)


@pytest.mark.parametrize("refusing", [None, "meaning"])
async def test_a_three_product_file_task_makes_at_most_its_results_writes_and_a_few_more(
    job_queue: JobQueue, temp_db: Database, clean_handlers: None, refusing: str | None
) -> None:
    results = _Results(temp_db, refusing)
    context = await _claimed(job_queue)
    cost = JobCost()
    with costing(cost), pytest.raises(JobBlocked) if refusing else nullcontext():
        await build_file(context, products=_registry(results))
    # A product that must wait parks only itself.
    assert results.made == [one for one in ("faces", "meaning", "watermarks") if one != refusing]
    assert cost.writes <= MOST_WRITES, f"{cost.writes} writes for one file's three products"
    job = await job_queue.get(context.job.id)
    assert job is not None and job.progress == 1.0
