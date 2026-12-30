# SPDX-License-Identifier: AGPL-3.0-or-later
"""The steps of a scan whose folder is removed while it runs end as the scan does: nothing failed."""

from __future__ import annotations

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, Ingested, LibraryStore, Location
from sift.kernel.ids import new_id
from sift.kernel.jobs import JobQueue, JobState, SystemCapabilities, WorkerPool
from sift.kernel.jobs.file_gone import NOT_IN_THE_LIBRARY
from sift.kernel.ledger import Actor
from sift.kernel.media import MissingAsset, resolve
from sift.kernel.tests.jobs_helpers import drain
from sift.slices.media_jobs import corrections
from sift.testing.fixtures import LibraryRoot

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("handlers")]


async def test_a_file_read_after_its_folder_was_removed_ends_with_it_and_does_not_fail(
    job_queue: JobQueue,
    capabilities: SystemCapabilities,
    library_store: LibraryStore,
    library_root: LibraryRoot,
    ingested_video: Ingested,
) -> None:
    asset_id = ingested_video.asset.id
    step = await job_queue.enqueue("probe", {"asset_id": asset_id})
    assert await library_store.delete_root(library_root.id, actor=Actor.sift("folder"))

    pool = WorkerPool(job_queue, capabilities=capabilities, concurrency=1, poll_interval=0.01)
    await pool.start()
    try:
        await drain(job_queue)
    finally:
        await pool.stop()

    ended = await job_queue.get(step)
    assert ended is not None
    assert (ended.state, ended.attempts, ended.error) == (JobState.DONE, 1, None)
    assert (ended.ending, ended.note) == ("no_longer_applies", NOT_IN_THE_LIBRARY)
    assert (await job_queue.counts()).get("failed", 0) == 0


async def test_a_folder_removed_while_its_file_is_looked_for_says_the_same(
    content_store: ContentStore,
    library_store: LibraryStore,
    library_root: LibraryRoot,
    ingested_video: Ingested,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Its copy was listed, and its library folder had gone when the path was asked for."""
    asked = content_store.path_of

    async def gone_by_then(location: Location) -> object:
        await library_store.delete_root(library_root.id, actor=Actor.sift("folder"))
        return await asked(location)

    monkeypatch.setattr(content_store, "path_of", gone_by_then)
    with pytest.raises(MissingAsset):
        await resolve(content_store, ingested_video.asset.id)


async def test_a_row_kept_for_a_folder_added_again_is_not_owed_a_new_identity_for_ever(
    content_store: ContentStore,
    library_store: LibraryStore,
    library_root: LibraryRoot,
    ingested_video: Ingested,
    settings: Settings,
) -> None:
    """Its row stays, so it is written down as having no copy; one deleted leaves nothing to say."""
    asset_id = ingested_video.asset.id
    await library_store.delete_root(library_root.id, actor=Actor.sift("folder"))
    assert await corrections._reidentify_one(content_store, asset_id, settings=settings) is None
    assert await corrections._reidentify_one(content_store, new_id(), settings=settings) == 0
