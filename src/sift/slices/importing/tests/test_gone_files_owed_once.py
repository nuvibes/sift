# SPDX-License-Identifier: AGPL-3.0-or-later
"""A run that finds a file's only copy gone marks it missing, so the file is owed work once and no
later run starts a task for it."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, Lack, LocationStatus, identity_places
from sift.kernel.content.identity_counts import lacks_fingerprint
from sift.kernel.content.perceptual import FINGERPRINT_VERSION
from sift.kernel.db import Database
from sift.kernel.jobs import JobContext, JobQueue, WorkerPool, register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.worker_pool import SystemCapabilities
from sift.kernel.media_sources import resolve
from sift.kernel.tests.jobs_helpers import drain
from sift.slices.importing.jobs import GENERATE, GENERATE_FILE, build, build_file
from sift.slices.importing.products import Product, ProductRegistry, count_lacking
from sift.slices.importing.tests.test_build import a_probed_file
from sift.testing.eventually import until
from sift.testing.fixtures import LibraryRoot

pytestmark = [pytest.mark.usefixtures("clean_handlers"), pytest.mark.integration]


@pytest.fixture
def products(content_store: ContentStore, settings: Settings) -> ProductRegistry:
    """The fingerprints as Generate counts them, each task reading its file as a real one does."""

    async def on() -> bool:
        return True

    async def lack() -> Lack:
        return lacks_fingerprint()

    async def make(context: JobContext) -> None:
        await resolve(content_store, str(context.payload["asset_id"]))

    async def night() -> str:
        return "23:00"

    registry = ProductRegistry(night_start=night)
    registry.register(
        Product(
            key="fingerprints",
            family=Family.GENERATE,
            label="Fingerprints",
            help="",
            switched_on=on,
            lack=lack,
            lacking_among=content_store.unfingerprinted_among,
            build=make,
        )
    )

    async def page(context: JobContext) -> None:
        await build(
            context,
            content=content_store,
            products=registry,
            run_type=GENERATE,
            file_type=GENERATE_FILE,
        )

    async def one_file(context: JobContext) -> None:
        await build_file(context, products=registry)

    register_handler(GENERATE, page, name="Checking what to generate", family=Family.GENERATE)
    register_handler(
        GENERATE_FILE, one_file, name="Generating for one file", family=Family.GENERATE
    )
    return registry


async def _run_now(
    queue: JobQueue, database: Database, capabilities: SystemCapabilities
) -> Counter[str]:
    """One press run to its end: how its file tasks ended, by state."""
    before = {str(row["id"]) for row in await database.fetch_all("SELECT id FROM jobs")}
    await queue.enqueue(GENERATE, {"products": ["fingerprints"]})
    pool = WorkerPool(queue, concurrency=2, capabilities=capabilities)
    await pool.start()
    try:
        await drain(queue)
    finally:
        await pool.stop()
    rows = await database.fetch_all("SELECT id, state FROM jobs WHERE type = ?", (GENERATE_FILE,))
    return Counter(str(row["state"]) for row in rows if str(row["id"]) not in before)


async def _owed(products: ProductRegistry, content: ContentStore) -> int:
    counted = await count_lacking(products, content, ["fingerprints"], ["fingerprints"])
    return counted.each["fingerprints"]


async def test_files_gone_from_disk_are_owed_work_for_one_run_only(
    temp_db: Database,
    job_queue: JobQueue,
    content_store: ContentStore,
    capabilities: SystemCapabilities,
    library_root: LibraryRoot,
    settings: Settings,
    products: ProductRegistry,
) -> None:
    gone = [
        await a_probed_file(library_root, content_store, settings, f"{n}.mp4") for n in range(6)
    ]
    kept = await a_probed_file(library_root, content_store, settings, "kept.mp4")
    for n in range(6):
        (library_root.path / f"{n}.mp4").unlink()
    await temp_db.execute(
        "UPDATE assets SET phash = '0', videohash = '0', video_phash = '0', oshash = '0',"
        " fingerprint_version = ? WHERE id = ?",
        (FINGERPRINT_VERSION, kept),
    )
    assert await _owed(products, content_store) == 6

    first = await _run_now(job_queue, temp_db, capabilities)
    owed = await _owed(products, content_store)
    second = await _run_now(job_queue, temp_db, capabilities)

    assert (first, owed, second) == (Counter(done=6), 0, Counter())
    for asset_id in gone:
        (place,) = await content_store.locations(asset_id)
        assert place.status is LocationStatus.MISSING
    (place,) = await content_store.locations(kept)
    assert place.status is LocationStatus.PRESENT


@pytest.mark.parametrize("away", ["not there", "empty", "back between the looks"])
async def test_a_drive_that_is_away_marks_no_file_missing(
    temp_db: Database,
    job_queue: JobQueue,
    content_store: ContentStore,
    capabilities: SystemCapabilities,
    library_root: LibraryRoot,
    settings: Settings,
    products: ProductRegistry,
    monkeypatch: pytest.MonkeyPatch,
    away: str,
) -> None:
    """A drive taken off leaves no folder, or the empty one it was mounted on, and one put back
    while a task asks has the folder answer after the file did not."""
    asset_id = await a_probed_file(library_root, content_store, settings, "clip.mp4")
    aside = library_root.path.with_name("aside")
    library_root.path.rename(aside)
    if away != "not there":
        library_root.path.mkdir()
    looked: list[Path] = []
    holds = identity_places._holds_anything

    def back_first(folder: Path) -> bool:
        looked.append(folder)
        folder.rmdir()
        aside.rename(folder)
        return holds(folder)

    if away == "back between the looks":
        monkeypatch.setattr(identity_places, "_holds_anything", back_first)
    job_id = await job_queue.enqueue(
        GENERATE_FILE, {"asset_id": asset_id, "products": ["fingerprints"]}
    )
    pool = WorkerPool(job_queue, concurrency=1, capabilities=capabilities)
    await pool.start()
    try:
        await _tried(job_queue, job_id)
    finally:
        await pool.stop()

    assert bool(looked) == (away == "back between the looks")
    (place,) = await content_store.locations(asset_id)
    assert place.status is LocationStatus.PRESENT
    assert await _owed(products, content_store) == 1


async def _tried(queue: JobQueue, job_id: str) -> None:
    """Wait until the task has said why it could not read its file."""

    async def said() -> bool:
        job = await queue.get(job_id)
        return job is not None and job.error is not None

    await until(said, "the task saying why it could not read its file")


async def test_a_file_given_a_new_place_meanwhile_is_not_marked(
    content_store: ContentStore, library_root: LibraryRoot, settings: Settings
) -> None:
    """A scan can place the moved file between the task's look and its mark: the row is the same."""
    asset_id = await a_probed_file(library_root, content_store, settings, "before.mp4")
    await a_probed_file(library_root, content_store, settings, "other.mp4")
    (looked_for,) = await content_store.locations(asset_id)
    (library_root.path / "before.mp4").rename(library_root.path / "after.mp4")
    await content_store.relocate(
        looked_for.id, root_id=library_root.id, rel_path="after.mp4", folder_id=None
    )

    assert await content_store.mark_gone([looked_for]) == 0

    (place,) = await content_store.locations(asset_id)
    assert (place.rel_path, place.status) == ("after.mp4", LocationStatus.PRESENT)


async def test_a_mark_that_fails_leaves_the_task_its_own_end(
    job_queue: JobQueue,
    content_store: ContentStore,
    capabilities: SystemCapabilities,
    library_root: LibraryRoot,
    settings: Settings,
    products: ProductRegistry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asset_id = await a_probed_file(library_root, content_store, settings, "clip.mp4")
    await a_probed_file(library_root, content_store, settings, "other.mp4")
    (library_root.path / "clip.mp4").unlink()

    async def refused(_copies: object) -> int:
        raise RuntimeError("the database took no write")

    monkeypatch.setattr(content_store, "mark_gone", refused)
    job_id = await job_queue.enqueue(
        GENERATE_FILE, {"asset_id": asset_id, "products": ["fingerprints"]}
    )
    pool = WorkerPool(job_queue, concurrency=1, capabilities=capabilities)
    await pool.start()
    try:
        await drain(job_queue)
    finally:
        await pool.stop()

    job = await job_queue.get(job_id)
    assert job is not None and job.state == "failed"
    assert "couldn't find this file" in str(job.error)
