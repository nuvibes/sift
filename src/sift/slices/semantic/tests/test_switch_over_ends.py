# SPDX-License-Identifier: AGPL-3.0-or-later
"""A switch-over ends by itself: on the real queue, from an import, a check, a start and a press.

Every job runs through the worker pool with the handlers the app registers, on a clock the test
moves past each settle, so what follows what is the queue's own answer.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, VerdictProduct
from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue, WorkerPool
from sift.kernel.jobs.tuning import BACKGROUND_PRIORITY
from sift.slices.semantic import jobs, weights
from sift.slices.semantic.records import LibrarySet, Records
from sift.slices.semantic.service import Readiness, SmartSearchWhy
from sift.slices.semantic.tests.test_switch_over import COMPACT, STANDARD, Wired, files, wired
from sift.slices.semantic.whole_picture import WholePicture
from sift.testing.fixtures import FakeClock

__all__ = ["wired"]

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_handlers")]

SWITCHED = LibrarySet(reading=weights.STANDARD)
UNDER_WAY = LibrarySet(reading=weights.COMPACT, beside=weights.STANDARD)
DAY = 24 * 3600


class Library:
    """A library part way through a switch-over, with the queue and the workers of the app."""

    def __init__(
        self, wired: Wired, database: Database, content: ContentStore, clock: FakeClock
    ) -> None:
        self.service = wired.service
        self.records = Records(database)
        self.database = database
        self.content = content
        self.clock = clock
        self.queue = JobQueue(database, clock=clock.now)
        self.refusing: set[str] = set()
        read = wired.reader.read

        async def reads(path: Path, **asked: Any) -> Any:
            if path.name in self.refusing:
                raise RuntimeError("the reader stopped")
            return await read(path, **asked)

        wired.reader.read = reads  # type: ignore[method-assign]
        jobs.register_handlers(
            service=self.service, tiles=WholePicture(content=content, records=self.records)
        )

    async def described(self, *asset_ids: str) -> None:
        for asset_id in asset_ids:
            await self.service.describe_asset(asset_id)

    async def gone(self, asset_id: str) -> None:
        await self.database.execute(
            "UPDATE asset_locations SET status = 'missing' WHERE asset_id = ?", (asset_id,)
        )

    async def finished_long_ago(self, *job_types: str) -> None:
        """Rows of tasks that ran days ago, as a pass that ended leaves them."""
        for job_type in job_types:
            job_id = await self.queue.enqueue(job_type, {})
            await self.database.execute(
                "UPDATE jobs SET state = 'done', created_at = ?, started_at = ?, updated_at = ?"
                " WHERE id = ?",
                (*[int(self.clock.now()) - 8 * DAY] * 3, job_id),
            )

    async def run(self) -> None:
        """Every job that comes due, until none is left."""
        pool = WorkerPool(self.queue, concurrency=2, poll_interval=0.01, watchdog=False)
        await pool.start()
        try:
            for _ in range(3000):
                counts = await self.queue.counts()
                if not counts.get("queued") and not counts.get("running"):
                    return
                if not counts.get("running"):
                    self.clock.advance(5)
                await asyncio.sleep(0.01)
        finally:
            await pool.stop()
        raise AssertionError(f"never at rest: {counts}")

    async def ran(self, job_type: str) -> list[dict[str, Any]]:
        rows = await self.database.fetch_all(
            "SELECT state, note, priority, payload FROM jobs WHERE type = ? ORDER BY id",
            (job_type,),
        )
        return [dict(row) for row in rows]

    async def note(self) -> str:
        return str((await self.ran(jobs.SEMANTIC_SWITCH_CHECK))[-1]["note"])

    async def has(self, asset_id: str) -> tuple[bool, bool]:
        """Whether the old and the new set have described this file."""
        old = await self.records.described(asset_id, COMPACT)
        return old is not None, await self.records.described(asset_id, STANDARD) is not None


@pytest.fixture
async def library(
    wired: Wired,
    temp_db: Database,
    content_store: ContentStore,
    monkeypatch: pytest.MonkeyPatch,
) -> Library:
    # The new models are on this device already: no walk downloads anything.
    monkeypatch.setattr(weights, "download_bytes", lambda *_: 0)
    return Library(wired, temp_db, content_store, FakeClock())


@pytest.fixture
async def ids(
    library: Library, content_store: ContentStore, settings: Settings, tmp_path: Path
) -> list[str]:
    """Five files the old set described, `still.jpg` then `still1.jpg` and on, and the switch-over
    begun."""
    made = await files(content_store, settings, tmp_path, 5)
    await library.described(*made)
    await library.service.begin_switch()
    return made


@pytest.mark.regression
async def test_a_library_left_part_way_is_finished_by_its_next_start(
    library: Library, ids: list[str]
) -> None:
    """Records of files that are gone, files lacking the new set, every task finished days ago
    and nothing of the pass remembered: the start queues the walk, each file that is there is
    described, and the switch happens with the gone ones counted apart."""
    for asset_id in ids[:2]:
        await library.gone(asset_id)
    walk, beside, check = (
        jobs.SEMANTIC_SWITCH,
        jobs.SEMANTIC_DESCRIBE_BESIDE,
        jobs.SEMANTIC_SWITCH_CHECK,
    )
    await library.finished_long_ago(walk, walk, check)

    assert await jobs.resume(library.queue, library.service)
    assert await library.queue.outstanding(walk) == 1
    assert (await library.ran(walk))[-1]["priority"] == BACKGROUND_PRIORITY
    assert not await jobs.resume(library.queue, library.service), "queued already"
    await library.run()

    assert [one["state"] for one in await library.ran(beside)] == ["done"] * 3
    assert await library.service.library_set() == SWITCHED
    assert await library.records.described_count(STANDARD) == 3
    assert await library.note() == (
        "Sift changed to the new models, without waiting for 2 files that are no "
        "longer in your library folders."
    )
    assert [one["state"] for one in await library.ran(jobs.SEMANTIC_CLEAR)] == ["done"]
    assert not await jobs.resume(library.queue, library.service), "nothing left to move"


@pytest.mark.regression
async def test_files_imported_during_the_switch_over_are_described_once_with_the_new_set(
    library: Library,
    ids: list[str],
    content_store: ContentStore,
    settings: Settings,
    tmp_path: Path,
) -> None:
    """The import describes with the new set alone, and asks for the look that ends the switch-over:
    one look for the batch, and no task of the switch-over's own for any of them."""
    await library.finished_long_ago(jobs.SEMANTIC_SWITCH)
    library.refusing.add("still1.jpg")
    new = await files(content_store, settings, tmp_path, 4, first=10)

    for asset_id in new:
        await library.queue.enqueue(jobs.SEMANTIC_DESCRIBE, {"asset_id": asset_id})
    await library.run()

    assert [await library.has(one) for one in new] == [(False, True)] * 4
    assert len(await library.ran(jobs.SEMANTIC_DESCRIBE_BESIDE)) == len(ids)
    # One look for the four imports and one for the files it handed out.
    assert len(await library.ran(jobs.SEMANTIC_SWITCH_CHECK)) == 2
    assert await library.service.library_set() == UNDER_WAY, "one file is still to describe"


async def test_an_import_asks_for_nothing_with_no_switch_over_under_way(
    library: Library, content_store: ContentStore, settings: Settings, tmp_path: Path
) -> None:
    (one,) = await files(content_store, settings, tmp_path, 1)

    await library.queue.enqueue(jobs.SEMANTIC_DESCRIBE, {"asset_id": one})
    await library.run()

    assert await library.has(one) == (True, False)
    assert await library.ran(jobs.SEMANTIC_SWITCH_CHECK) == []


@pytest.mark.regression
async def test_a_switch_describes_a_library_no_set_described(
    library: Library, content_store: ContentStore, settings: Settings, tmp_path: Path
) -> None:
    """It switched at once, with every file described by neither set, and said they all were."""
    made = await files(content_store, settings, tmp_path, 3)
    await library.service.begin_switch()

    await jobs.ask_for_walk(library.queue, library.service, requested_by="somebody")
    await library.run()

    assert [await library.has(one) for one in made] == [(False, True)] * 3
    assert await library.service.library_set() == SWITCHED
    assert await library.note() == jobs.SWITCHED


async def test_a_switch_with_no_file_to_describe_claims_none(library: Library) -> None:
    await library.service.begin_switch()

    await jobs.ask_for_walk(library.queue, library.service, requested_by="somebody")
    await library.run()

    assert await library.service.library_set() == SWITCHED
    (walk,) = await library.ran(jobs.SEMANTIC_SWITCH)
    assert walk["note"] == jobs.SWITCHED_WITH_NOTHING


@pytest.mark.regression
async def test_no_number_of_walks_strands_a_file_that_can_be_described(
    library: Library,
    ids: list[str],
    content_store: ContentStore,
    settings: Settings,
    tmp_path: Path,
) -> None:
    """However often the library was walked for a file that would not open, a file that came
    after is described all the same."""
    library.refusing.add("still1.jpg")
    for _ in range(4):
        await jobs.ask_for_walk(library.queue, library.service, requested_by="somebody")
        await library.run()
    (late,) = await files(content_store, settings, tmp_path, 1, first=10)
    await library.described(late)

    await library.queue.enqueue_when_settled(jobs.SEMANTIC_SWITCH_CHECK)
    await library.run()
    assert await library.has(late) == (False, True)

    library.refusing.clear()
    await jobs.ask_for_walk(library.queue, library.service, requested_by="somebody")
    await library.run()
    assert await library.service.library_set() == SWITCHED
    assert await library.note() == jobs.SWITCHED


async def test_a_file_read_again_since_the_old_set_described_it_is_handed_out(
    library: Library, ids: list[str]
) -> None:
    """Its old description is out of date and it lacks the new set: waiting for the old set to
    describe it first would leave the switch-over behind a press."""
    await library.database.execute(
        "UPDATE assets SET probed_at = probed_at + 3600 WHERE id = ?", (ids[0],)
    )

    page, _, done = await library.service.beside_page(after="", limit=10)

    assert sorted(page) == sorted(ids) and done


@pytest.mark.regression
async def test_a_file_that_fails_every_time_is_tried_once_a_walk_and_again_at_a_start(
    library: Library, ids: list[str]
) -> None:
    """It holds the switch, as its description would leave search; no walk follows for it alone."""
    library.refusing.add("still1.jpg")
    await jobs.ask_for_walk(library.queue, library.service, requested_by=None)
    await library.run()

    tried = [one["state"] for one in await library.ran(jobs.SEMANTIC_DESCRIBE_BESIDE)]
    assert sorted(tried) == ["done"] * 4 + ["failed"]
    assert await library.service.library_set() == UNDER_WAY
    assert (await library.note()).startswith("1 file couldn't be processed with the new models.")
    reach = await library.content.reach_of(ids, VerdictProduct.MEANING)
    assert sorted(reach.values()) == ["open"] * 4 + ["tried"]

    # Another look finds nothing untried and walks nothing.
    walks = len(await library.ran(jobs.SEMANTIC_SWITCH))
    await library.queue.enqueue_when_settled(jobs.SEMANTIC_SWITCH_CHECK)
    await library.run()
    assert len(await library.ran(jobs.SEMANTIC_SWITCH)) == walks

    # The next start tries it once more, and this time it opens.
    library.refusing.clear()
    assert await jobs.resume(library.queue, library.service)
    await library.run()
    assert await library.service.library_set() == SWITCHED


@pytest.mark.parametrize("still_gone", [True, False])
async def test_a_file_given_up_on_for_good_does_not_hold_the_switch(
    library: Library, ids: list[str], still_gone: bool
) -> None:
    await library.content.record_verdict(
        ids[0], VerdictProduct.MEANING, code="no_frame", reason="damaged", transient=False
    )
    if still_gone:
        await library.gone(ids[1])
    await jobs.ask_for_walk(library.queue, library.service, requested_by=None)
    await library.run()

    assert await library.service.library_set() == SWITCHED
    unreadable = "1 file that it can't read."
    gone = "1 file that is no longer in your library folders or "
    assert await library.note() == (
        "Sift changed to the new models, without waiting for "
        + (gone if still_gone else "")
        + unreadable
    )


@pytest.mark.regression
async def test_a_cancel_holds_the_switch_over_until_a_press_however_long_ago(
    library: Library,
    ids: list[str],
    content_store: ContentStore,
    settings: Settings,
    tmp_path: Path,
) -> None:
    """No start, import or check walks over it, also once the canceled tasks have left the
    queue's records, and a file imported meanwhile is found by a search; Run now ends it."""
    walk = await library.queue.enqueue(jobs.SEMANTIC_SWITCH, {})
    await library.database.execute(
        "UPDATE jobs SET state = 'done', started_at = created_at WHERE id = ?", (walk,)
    )
    await library.queue.enqueue(jobs.SEMANTIC_DESCRIBE_BESIDE, {"asset_id": ids[0]})
    await library.queue.cancel_types([jobs.SEMANTIC_DESCRIBE_BESIDE])

    assert not await jobs.resume(library.queue, library.service)
    await library.run()
    assert await library.note() == jobs.SWITCH_ON_HOLD

    await library.database.execute(
        "DELETE FROM jobs WHERE type = ?", (jobs.SEMANTIC_DESCRIBE_BESIDE,)
    )
    assert await jobs.on_hold(library.queue, library.service)
    assert not await jobs.resume(library.queue, library.service)
    (new,) = await files(content_store, settings, tmp_path, 1, first=10)
    await library.queue.enqueue(jobs.SEMANTIC_DESCRIBE, {"asset_id": new})
    await library.run()
    assert await library.has(new) == (True, False)
    assert len(await library.ran(jobs.SEMANTIC_SWITCH)) == 1

    assert await jobs.carry_on(library.queue, library.service, requested_by=None)
    await library.run()
    assert await library.service.library_set() == SWITCHED


@pytest.mark.regression
async def test_run_now_walks_a_switch_over_nothing_is_queued_for(
    library: Library, ids: list[str]
) -> None:
    await library.finished_long_ago(jobs.SEMANTIC_SWITCH, jobs.SEMANTIC_SWITCH_CHECK)

    (walk,) = await jobs.carry_on(library.queue, library.service, requested_by=None)
    assert await jobs.carry_on(library.queue, library.service, requested_by=None) == []
    queued = await library.queue.get(walk)
    assert queued is not None and queued.type == jobs.SEMANTIC_SWITCH
    await library.run()

    assert await library.service.library_set() == SWITCHED


async def test_a_switch_over_nobody_pressed_for_describes_nothing_by_itself(
    library: Library, ids: list[str]
) -> None:
    """A library brought forward with both sets on record has no walk behind it: describing all
    of it again is a person's to start."""
    assert not await jobs.resume(library.queue, library.service)
    await library.queue.enqueue_when_settled(jobs.SEMANTIC_SWITCH_CHECK)
    await library.run()

    assert await library.ran(jobs.SEMANTIC_SWITCH) == []
    assert await library.service.library_set() == UNDER_WAY


async def test_nothing_is_walked_while_smart_search_cannot_run(
    library: Library, ids: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each file's task would describe nothing and say so to nobody, and the look after them
    would walk the library again."""

    async def stopped() -> Readiness:
        return Readiness(
            supported=True,
            enabled=True,
            ready=False,
            family="compact",
            device="cpu",
            why=SmartSearchWhy.GPU_STOPPED,
        )

    monkeypatch.setattr(library.service, "readiness", stopped)
    await jobs.ask_for_walk(library.queue, library.service, requested_by=None)
    await library.queue.enqueue_when_settled(jobs.SEMANTIC_SWITCH_CHECK)
    await library.run()

    assert await library.ran(jobs.SEMANTIC_DESCRIBE_BESIDE) == []
    assert len(await library.ran(jobs.SEMANTIC_SWITCH)) == 1
    assert await library.note() == jobs.SWITCH_CANNOT_RUN


async def test_what_keeps_a_file_from_a_pass_is_told_apart(
    library: Library, ids: list[str]
) -> None:
    gone, refused, unread, tried, fine = ids
    meaning = VerdictProduct.MEANING
    await library.gone(gone)
    for asset_id, transient in ((refused, False), (tried, True)):
        await library.content.record_verdict(
            asset_id, meaning, code="x", reason="y", transient=transient
        )
    await library.database.execute("UPDATE assets SET probed_at = NULL WHERE id = ?", (unread,))

    assert await library.content.reach_of([*ids, "nobody"], meaning) == {
        gone: "gone",
        refused: "refused",
        unread: "unread",
        tried: "tried",
        fine: "open",
    }
    assert await library.content.reach_of([], meaning) == {}
    # Handed out: the tried one only when a start or a person asks, the unread one once read.
    page = await library.service.beside_page(after="", limit=10)
    assert sorted(page[0]) == sorted([tried, fine])
    page = await library.service.beside_page(after="", limit=10, again=False)
    assert page[0] == [fine]
