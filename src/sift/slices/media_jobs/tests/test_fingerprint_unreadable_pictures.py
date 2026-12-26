# SPDX-License-Identifier: AGPL-3.0-or-later
"""A picture no decoder can read: its fingerprint job fails for good and says why, and the file
carries the verdict the rest of the tree reads."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import subprocess as tools
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, VerdictProduct, hashing
from sift.kernel.hardware import HardwareReport
from sift.kernel.jobs import JobFailedPermanently, JobQueue, JobState, WorkerPool
from sift.kernel.jobs.failure_words import why_left_out
from sift.kernel.lanes import StoppedAnswering
from sift.kernel.media import FFmpegError
from sift.slices.media_jobs import fingerprints, jobs, tuning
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


def _said(words: str) -> tools.ToolFailed:
    return tools.ToolFailed(f"'ffmpeg' failed: {words}", returncode=1, said=words)


#: Every way a read fails that is not the decoder refusing the bytes, and what the file then says.
FAILED_READS = [
    pytest.param(tools.TookTooLong("'ffmpeg' took too long"), "timed_out", id="timeout"),
    pytest.param(_said("Error opening input: I/O error"), "unreadable", id="read-error"),
    pytest.param(_said("No such file or directory"), "unreadable", id="share-away"),
    pytest.param(
        tools.SubprocessError("'ffmpeg' used too much memory"), "unreadable", id="over-its-memory"
    ),
    pytest.param(_said("Cannot allocate memory"), "unreadable", id="computer-out-of-memory"),
    pytest.param(_said("Invalid argument"), "unreadable", id="words-nobody-knows"),
]


async def _a_picture(content: ContentStore, root: LibraryRoot, settings: Settings) -> str:
    path = draw(root.path / "good.jpg", "testsrc2=size=320x240:rate=1")
    return await _read(content, root, path, settings)


async def _read(content: ContentStore, root: LibraryRoot, path: Path, settings: Settings) -> str:
    asset_id = (await take_in(content, root, path, settings)).asset.id
    await content.record_probe(asset_id, width=320, height=240)
    return asset_id


def _refusing(monkeypatch: pytest.MonkeyPatch, error: Exception, *, times: int = 1000) -> None:
    real, left = tools.capture, [times]

    async def capture(*args: Any, **kwargs: Any) -> bytes:
        if left[0]:
            left[0] -= 1
            raise error
        return await real(*args, **kwargs)

    monkeypatch.setattr(tools, "capture", capture)


@pytest.mark.parametrize(("error", "code"), FAILED_READS)
async def test_the_library_pass_never_marks_a_good_picture_for_a_read_that_failed(
    error: Exception,
    code: str,
    library_root: LibraryRoot,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asset_id = await _a_picture(content_store, library_root, settings)
    context = await context_for("fingerprint_stash_box", {})
    with monkeypatch.context() as patched:
        _refusing(patched, error)
        await jobs.fingerprint_stash_box(context, settings=settings, hardware=hardware)
    await context.queue.complete(context.job.id, context.worker_id)

    said = await content_store.verdict_of(asset_id, VerdictProduct.FINGERPRINTS)
    assert said is not None and (said.code, said.transient) == (code, True)
    asset = await content_store.get(asset_id)
    assert asset is not None and asset.phash is None
    assert await content_store.unfingerprinted(10) == [asset_id]

    await jobs.fingerprint_stash_box(
        await context_for("fingerprint_stash_box", {}), settings=settings, hardware=hardware
    )
    asset = await content_store.get(asset_id)
    assert asset is not None and asset.phash
    assert await content_store.verdict_of(asset_id, VerdictProduct.FINGERPRINTS) is None


@pytest.mark.parametrize(("error", "_code"), FAILED_READS)
async def test_a_pressed_generate_keeps_its_next_attempt_when_a_read_failed(
    error: Exception,
    _code: str,
    library_root: LibraryRoot,
    content_store: ContentStore,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asset_id = await _a_picture(content_store, library_root, settings)
    with monkeypatch.context() as patched:
        _refusing(patched, error)
        with pytest.raises(FFmpegError):
            await jobs.fingerprint_one(content_store, asset_id, settings=settings, has_retries=True)
    asset = await content_store.get(asset_id)
    assert asset is not None and asset.phash is None
    assert await content_store.verdict_of(asset_id, VerdictProduct.FINGERPRINTS) is None

    await jobs.fingerprint_one(content_store, asset_id, settings=settings, has_retries=True)
    asset = await content_store.get(asset_id)
    assert asset is not None and asset.phash


@pytest.mark.parametrize("has_retries", [False, True], ids=["pass", "generate"])
async def test_a_share_that_stopped_answering_holds_the_task_and_marks_nothing(
    has_retries: bool,
    library_root: LibraryRoot,
    content_store: ContentStore,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asset_id = await _a_picture(content_store, library_root, settings)
    _refusing(monkeypatch, StoppedAnswering(library_root.path, "share"))
    with pytest.raises(StoppedAnswering):
        await jobs.fingerprint_one(
            content_store, asset_id, settings=settings, has_retries=has_retries
        )
    assert await content_store.verdict_of(asset_id, VerdictProduct.FINGERPRINTS) is None
    assert await content_store.unfingerprinted(10) == [asset_id]


@pytest.mark.parametrize("has_retries", [False, True], ids=["pass", "generate"])
async def test_a_read_cut_short_once_is_looked_at_again_and_fingerprinted(
    has_retries: bool,
    library_root: LibraryRoot,
    content_store: ContentStore,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asset_id = await _a_picture(content_store, library_root, settings)
    _refusing(
        monkeypatch, _said("Decoding error: Invalid data found when processing input"), times=1
    )
    await jobs.fingerprint_one(content_store, asset_id, settings=settings, has_retries=has_retries)
    asset = await content_store.get(asset_id)
    assert asset is not None and asset.phash
    assert await content_store.verdict_of(asset_id, VerdictProduct.FINGERPRINTS) is None


async def test_a_picture_that_cannot_be_read_to_its_end_is_not_called_damaged(
    library_root: LibraryRoot,
    content_store: ContentStore,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asset_id = await _a_picture(content_store, library_root, settings)
    _refusing(monkeypatch, _said("Invalid data found when processing input"))

    async def fails(*_args: object) -> str:
        raise OSError("the network name is no longer available")

    monkeypatch.setattr(hashing, "whole_digest_of", fails)
    assert await jobs.fingerprint_one(content_store, asset_id, settings=settings) is None
    said = await content_store.verdict_of(asset_id, VerdictProduct.FINGERPRINTS)
    assert said is not None and said.transient


@pytest.mark.parametrize("pressed", [False, True], ids=["pass", "generate"])
@pytest.mark.parametrize("spoil", [_truncated, _nothing, _text], ids=["cut", "empty", "text"])
async def test_a_damaged_picture_is_still_marked_for_good_and_fails_a_pressed_file(
    spoil: Callable[[bytes], bytes],
    pressed: bool,
    library_root: LibraryRoot,
    content_store: ContentStore,
    settings: Settings,
) -> None:
    asset_id = await _a_picture(content_store, library_root, settings)
    path = library_root.path / "good.jpg"
    path.write_bytes(spoil(path.read_bytes()))
    refused: JobFailedPermanently | None = None
    if pressed:
        with pytest.raises(JobFailedPermanently) as raised:
            await jobs.fingerprint_one(content_store, asset_id, settings=settings, has_retries=True)
        refused = raised.value
    else:
        assert await jobs.fingerprint_one(content_store, asset_id, settings=settings) is False
    said = await content_store.verdict_of(asset_id, VerdictProduct.FINGERPRINTS)
    assert said is not None and not said.transient
    assert refused is None or str(refused) == why_left_out(said.code, said.reason)
    assert await content_store.unfingerprinted(10) == []


@pytest.mark.parametrize("told", [True, False], ids=["marked", "empty-and-unmarked"])
async def test_a_picture_wrongly_marked_before_comes_back_when_a_person_tries_again(
    told: bool,
    library_root: LibraryRoot,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    asset_id = await _a_picture(content_store, library_root, settings)
    await content_store.record_fingerprints(
        asset_id, phash="", videohash=None, oshash=None, video_phash=None
    )
    if told:
        await content_store.record_verdict(
            asset_id, VerdictProduct.FINGERPRINTS, code="no_frame", reason="no frame"
        )
    assert await content_store.unfingerprinted(10) == [], "nothing offers it on its own"

    await content_store.clear_verdicts(VerdictProduct.FINGERPRINTS)
    assert await content_store.unfingerprinted(10) == [asset_id]
    await jobs.fingerprint_stash_box(
        await context_for("fingerprint_stash_box", {}), settings=settings, hardware=hardware
    )
    asset = await content_store.get(asset_id)
    assert asset is not None and asset.phash


async def test_generate_pressed_on_a_wrongly_marked_picture_takes_the_mark_off(
    library_root: LibraryRoot, content_store: ContentStore, settings: Settings
) -> None:
    asset_id = await _a_picture(content_store, library_root, settings)
    await content_store.record_verdict(
        asset_id, VerdictProduct.FINGERPRINTS, code="no_frame", reason="no frame"
    )
    await jobs.fingerprint_one(content_store, asset_id, settings=settings, has_retries=True)
    assert await content_store.verdict_of(asset_id, VerdictProduct.FINGERPRINTS) is None


async def test_one_chain_reads_a_failing_picture_once_and_still_asks_for_what_reads_the_rest(
    library_root: LibraryRoot,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ids = []
    for at in range(3):
        path = draw(library_root.path / f"{at}.jpg", f"testsrc2=size={320 + 2 * at}x240:rate=1")
        ids.append(await _read(content_store, library_root, path, settings))
    failing = (await content_store.unfingerprinted(1))[0]
    monkeypatch.setattr(tuning, "FINGERPRINT_BATCH", 2)
    read: list[str] = []
    real = fingerprints._grey_frame

    async def one_fails(path: Any, *args: Any, **kwargs: Any) -> bytes | None:
        read.append(path.name)
        if path.name == f"{ids.index(failing)}.jpg":
            raise FFmpegError("I/O error")
        return await real(path, *args, **kwargs)

    monkeypatch.setattr(fingerprints, "_grey_frame", one_fails)
    payload: dict[str, object] = {}
    asked: list[str] = []
    for _page in range(3):
        context = await context_for("fingerprint_stash_box", payload)
        following: list[Any] = []

        async def noting(
            job_type: str, given: Any = None, *, into: list[Any] = following, **_how: object
        ) -> str:
            into.append((job_type, given))
            return "asked"

        monkeypatch.setattr(context.queue, "enqueue_when_settled", noting)
        await jobs.fingerprint_stash_box(
            context, settings=settings, hardware=hardware, settles_into=("dedup_scan",)
        )
        await context.queue.complete(context.job.id, context.worker_id)
        ((job_type, given),) = following
        asked.append(job_type)
        if job_type == "dedup_scan":
            break
        payload = given
        assert payload["skip"] == 1
    assert asked[-1] == "dedup_scan", "nothing asked for the duplicates once the chain ended"
    assert sorted(read) == ["0.jpg", "1.jpg", "2.jpg"], "a picture was read twice by one chain"
    assert await content_store.unfingerprinted(10) == [failing]


async def test_a_chain_whose_last_page_is_empty_still_asks_for_what_reads_the_rest(
    context_for: Context, settings: Settings, hardware: HardwareReport
) -> None:
    context = await context_for("fingerprint_stash_box", {"wrote": True})
    asked: list[str] = []

    async def noting(job_type: str, *_args: object, **_how: object) -> str:
        asked.append(job_type)
        return "asked"

    context.queue.enqueue_when_settled = noting  # type: ignore[method-assign]
    await jobs.fingerprint_stash_box(
        context, settings=settings, hardware=hardware, settles_into=("dedup_scan",)
    )
    assert asked == ["dedup_scan"]


async def test_a_video_whose_grid_ran_out_of_time_is_not_recorded_as_having_none(
    video: Any,
    library_root: LibraryRoot,
    content_store: ContentStore,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asset_id = (await take_in(content_store, library_root, video, settings)).asset.id
    asked: list[bool] = []

    async def out_of_time(*_args: object, raise_unread: bool, **_kwargs: object) -> list[None]:
        asked.append(raise_unread)
        raise FFmpegError("took too long") from tools.TookTooLong("took too long")

    monkeypatch.setattr(fingerprints, "moments_to_files", out_of_time)
    assert await jobs.fingerprint_one(content_store, asset_id, settings=settings) is None
    asset = await content_store.get(asset_id)
    assert asked == [True]
    assert asset is not None and asset.video_phash is None and asset.phash is None
