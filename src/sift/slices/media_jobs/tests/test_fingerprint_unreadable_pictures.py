# SPDX-License-Identifier: AGPL-3.0-or-later
"""A picture no decoder can read: its fingerprint job fails for good and says why, and the file
carries the verdict the rest of the tree reads."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from sift.kernel import subprocess as tools
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, VerdictProduct
from sift.kernel.jobs import JobFailedPermanently, JobQueue, JobState, WorkerPool
from sift.kernel.jobs.failure_words import why_left_out
from sift.kernel.media import FFmpegError
from sift.slices.media_jobs import jobs
from sift.slices.media_jobs.tests.conftest import draw, take_in
from sift.slices.media_jobs.tests.support import Context
from sift.testing.fixtures import LibraryRoot

pytestmark = [pytest.mark.integration]


def _truncated(good: bytes) -> bytes:
    return good[:200]


def _nothing(_good: bytes) -> bytes:
    return b""


def _text(_good: bytes) -> bytes:
    return b"this is a note somebody saved as a picture\n" * 40


@pytest.mark.parametrize(
    ("name", "spoil"),
    [("cut.jpg", _truncated), ("empty.jpg", _nothing), ("words.png", _text)],
)
async def test_a_picture_no_decoder_reads_fails_its_fingerprint_job_saying_why(
    name: str,
    spoil: Callable[[bytes], bytes],
    library_root: LibraryRoot,
    content_store: ContentStore,
    context_for: Context,
    job_queue: JobQueue,
    settings: Settings,
) -> None:
    good = draw(library_root.path / name.replace(".png", ".jpg"), "testsrc2=size=320x240:rate=1")
    path = library_root.path / name
    if path != good:
        good.rename(path)
    ingested = await take_in(content_store, library_root, path, settings)
    path.write_bytes(spoil(path.read_bytes()))

    context = await context_for(jobs.FINGERPRINT_FILE, {"asset_id": ingested.asset.id})
    with pytest.raises(JobFailedPermanently) as refused:
        await jobs.fingerprint_arrival(context, settings=settings)

    verdict = await content_store.verdict_of(ingested.asset.id, VerdictProduct.FINGERPRINTS)
    assert verdict is not None, "nothing says why this picture has no fingerprint"
    assert str(refused.value) == why_left_out(verdict.code, verdict.reason)
    pool = WorkerPool(job_queue, concurrency=1)
    assert await pool._record(context.job, context.worker_id, refused.value) == "failed"
    row = await job_queue.get(context.job.id)
    assert row is not None and row.state is JobState.FAILED
    assert row.error == str(refused.value)


@pytest.mark.parametrize(
    "error",
    [
        tools.TookTooLong("'ffmpeg' did not finish in 120 seconds"),
        tools.ToolFailed(
            "'ffmpeg' failed: Input/output error", returncode=251, said="Input/output error"
        ),
    ],
    ids=["timeout", "read-error"],
)
async def test_a_good_picture_whose_read_failed_once_keeps_its_next_attempt(
    error: Exception,
    library_root: LibraryRoot,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = draw(library_root.path / "good.jpg", "testsrc2=size=320x240:rate=1")
    asset_id = (await take_in(content_store, library_root, path, settings)).asset.id
    context = await context_for(jobs.FINGERPRINT_FILE, {"asset_id": asset_id})

    async def refused(*_args: Any, **_kwargs: Any) -> bytes:
        raise error

    with monkeypatch.context() as patched:
        patched.setattr(tools, "capture", refused)
        with pytest.raises(FFmpegError):
            await jobs.fingerprint_arrival(context, settings=settings)
    assert await content_store.verdict_of(asset_id, VerdictProduct.FINGERPRINTS) is None

    await jobs.fingerprint_arrival(context, settings=settings)
    asset = await content_store.get(asset_id)
    assert asset is not None and asset.phash
