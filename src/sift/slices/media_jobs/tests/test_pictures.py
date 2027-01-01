# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import replace
from pathlib import Path

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel import media
from sift.kernel.config import Settings
from sift.kernel.content import (
    ContentStore,
    DerivativeKind,
    Ingested,
    VerdictProduct,
    hashing,
)
from sift.kernel.hardware import HardwareReport
from sift.kernel.ingress import Reason
from sift.kernel.jobs import (
    JobContext,
    JobFailedPermanently,
)
from sift.kernel.jobs.retrying import backoff
from sift.slices.media_jobs import (
    jobs,
    pictures,
)
from sift.slices.media_jobs.shared import NotReadYet
from sift.slices.media_jobs.tests.conftest import VIDEO_SECONDS
from sift.slices.media_jobs.tests.support import Context

pytestmark = [pytest.mark.integration]


async def _yes(_job: str, _asset: str | None) -> bool:
    return True


async def _no(_job: str, _asset: str | None) -> bool:
    return False


async def _only_thumbnails(job: str, _asset: str | None) -> bool:
    return job == jobs.THUMBNAIL


async def _anywhere(_job: str) -> bool:
    return True


async def _nowhere(_job: str) -> bool:
    return False


async def _thumbnails_somewhere(job: str) -> bool:
    return job == jobs.THUMBNAIL


async def test_the_pictures_a_page_lacks_are_the_ones_the_switches_want(
    ingested_video: Ingested, content_store: ContentStore
) -> None:
    asset_id = ingested_video.asset.id
    await content_store.record_probe(asset_id, width=320, height=240, duration_ms=1000)
    thumbnails, previews, _sprites = jobs.PICTURES

    for picture in jobs.PICTURES:
        assert await jobs.picture_lacking_among(
            content_store, [asset_id], picture=picture, anywhere=_anywhere
        ) == {asset_id}
        assert (
            await jobs.picture_lacking_among(
                content_store, [asset_id], picture=picture, anywhere=_nowhere
            )
            == set()
        )
    assert await jobs.picture_switched_on(picture=thumbnails, allowed=_only_thumbnails) is True
    assert await jobs.picture_switched_on(picture=previews, allowed=_only_thumbnails) is False

    await content_store.add_derivative(
        asset_id, DerivativeKind.THUMB, extension="jpg", params={}, size_bytes=1
    )
    assert (
        await jobs.picture_lacking_among(
            content_store, [asset_id], picture=thumbnails, anywhere=_thumbnails_somewhere
        )
        == set()
    ), "the one picture wanted is there, so nothing is lacking"
    assert (
        await jobs.picture_lacking_among(
            content_store, [asset_id], picture=previews, anywhere=_thumbnails_somewhere
        )
        == set()
    ), "a picture that is switched off is not lacking"


async def test_the_build_makes_every_picture_the_file_lacks_and_only_those(
    ingested_video: Ingested,
    context_for: Context,
    content_store: ContentStore,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    asset_id = ingested_video.asset.id
    await content_store.record_probe(
        asset_id, width=320, height=240, duration_ms=VIDEO_SECONDS * 1000
    )
    kinds = [picture.kind for picture in jobs.PICTURES]

    async def lacking() -> set[DerivativeKind]:
        return {kind for kind in kinds if await content_store.lacking_derivative(kind, [asset_id])}

    async def build(allowed: jobs.ShouldGenerate) -> None:
        for picture in jobs.PICTURES:
            await jobs.build_picture(
                await context_for(jobs.THUMBNAIL, {"asset_id": asset_id}),
                picture=picture,
                settings=settings,
                hardware=hardware,
                allowed=allowed,
            )

    await build(_no)
    assert await lacking() == set(kinds), "switched off is nothing made"

    await build(_yes)
    assert await lacking() == set()
    made = {one.id for one in await content_store.derivatives(asset_id)}

    await build(_yes)
    assert {one.id for one in await content_store.derivatives(asset_id)} == made, (
        "a picture already there is not made again"
    )


async def test_a_picture_already_there_is_made_again_only_when_a_press_says_again(
    ingested_video: Ingested,
    context_for: Context,
    content_store: ContentStore,
    settings: Settings,
    hardware: HardwareReport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sift.kernel.jobs.families import AGAIN

    asset_id = ingested_video.asset.id
    await content_store.add_derivative(
        asset_id, DerivativeKind.THUMB, extension="jpg", params={}, size_bytes=1
    )
    made: list[str] = []

    async def cut(context: JobContext, **_: object) -> None:
        made.append(str(context.payload["asset_id"]))

    monkeypatch.setattr(pictures, "thumbnail", cut)
    thumbnails = next(one for one in jobs.PICTURES if one.job_type == jobs.THUMBNAIL)

    async def build(payload: dict[str, object]) -> None:
        await jobs.build_picture(
            await context_for(jobs.THUMBNAIL, payload),
            picture=thumbnails,
            settings=settings,
            hardware=hardware,
            allowed=_yes,
        )

    await build({"asset_id": asset_id})
    assert made == [], "no press: the picture is there, so nothing is made"

    await build({"asset_id": asset_id, AGAIN: True})
    assert made == [asset_id], "a press said again, so it is made again"


async def _raising(error: Exception) -> Callable[[JobContext], Awaitable[None]]:
    async def handler(_: JobContext) -> None:
        raise error

    return handler


async def test_a_truncated_video_stream_is_refused_on_the_first_attempt(
    ingested_video: Ingested,
    context_for: Context,
    content_store: ContentStore,
) -> None:
    context = await context_for(jobs.PROBE, {"asset_id": ingested_video.asset.id})
    wrapped = jobs.recording_verdicts(
        await _raising(
            media.FFmpegError(
                "ffmpeg.exe failed: [h264 @ 0000] Invalid NAL unit size (1088342112 > 21767)."
            )
        ),
        VerdictProduct.PROBE,
    )

    with pytest.raises(jobs.Unusable) as raised:
        await wrapped(context)

    assert isinstance(raised.value, JobFailedPermanently)
    verdict = await content_store.verdict_of(ingested_video.asset.id, VerdictProduct.PROBE)
    assert verdict is not None and verdict.transient is False


async def test_a_corrupt_still_is_refused_on_the_first_attempt(
    ingested_video: Ingested,
    context_for: Context,
    content_store: ContentStore,
) -> None:
    context = await context_for(jobs.THUMBNAIL, {"asset_id": ingested_video.asset.id})
    wrapped = jobs.recording_verdicts(
        await _raising(
            media.FFmpegError(
                "ffmpeg.exe failed: [png @ 0000] Decoding error: Invalid data found when "
                "processing input"
            )
        ),
        VerdictProduct.THUMBNAILS,
    )

    with pytest.raises(jobs.Unusable):
        await wrapped(context)

    verdict = await content_store.verdict_of(ingested_video.asset.id, VerdictProduct.THUMBNAILS)
    assert verdict is not None and verdict.transient is False


@pytest.mark.parametrize(
    "cut_short",
    [
        media.FFmpegError(
            "ffmpeg.exe failed: Decoding error: Invalid data found when processing input"
        ),
        jobs.Unusable("Sift couldn't decode any frame of the file."),
    ],
)
@pytest.mark.parametrize("product", [VerdictProduct.THUMBNAILS, VerdictProduct.SPRITES])
async def test_one_refusal_is_looked_at_again_before_the_file_is_written_off(
    ingested_video: Ingested,
    context_for: Context,
    content_store: ContentStore,
    product: VerdictProduct,
    cut_short: Exception,
) -> None:
    looks: list[bool] = []

    async def refused_once(_: JobContext) -> None:
        looks.append(media.prepared_now() is None)
        if len(looks) == 1:
            raise cut_short

    context = await context_for(jobs.THUMBNAIL, {"asset_id": ingested_video.asset.id})
    await jobs.recording_verdicts(refused_once, product)(context)

    assert len(looks) == 2
    assert await content_store.verdict_of(ingested_video.asset.id, product) is None


async def test_a_refusal_no_short_read_is_given_is_believed_the_first_time(
    ingested_video: Ingested, context_for: Context, content_store: ContentStore
) -> None:
    looks: list[None] = []

    async def refused(_: JobContext) -> None:
        looks.append(None)
        raise jobs.Unusable("Sift left this file out.", reason=Reason.PIXELS_EXCEEDED)

    context = await context_for(jobs.THUMBNAIL, {"asset_id": ingested_video.asset.id})
    with pytest.raises(jobs.Unusable):
        await jobs.recording_verdicts(refused, VerdictProduct.THUMBNAILS)(context)

    assert len(looks) == 1
    verdict = await content_store.verdict_of(ingested_video.asset.id, VerdictProduct.THUMBNAILS)
    assert verdict is not None
    assert (verdict.code, verdict.transient) == (Reason.PIXELS_EXCEEDED.value, False)


@pytest.mark.parametrize("reason", [Reason.TIMED_OUT, Reason.UNREADABLE])
async def test_a_file_not_read_for_a_moment_is_tried_again_before_it_is_written_off(
    ingested_video: Ingested, context_for: Context, content_store: ContentStore, reason: Reason
) -> None:
    looks: list[None] = []

    async def refused(_: JobContext) -> None:
        looks.append(None)
        raise jobs.Unusable("Reading the file took too long.", reason=reason)

    context = await context_for(jobs.PROBE, {"asset_id": ingested_video.asset.id})
    read = jobs.recording_verdicts(refused, VerdictProduct.PROBE)
    assert (context.job.attempts, context.job.max_attempts) == (1, 3)
    with pytest.raises(NotReadYet, match="took too long") as put_off:
        await read(context)
    assert len(looks) == 1, "not asked twice in a row"
    assert backoff(jobs.PROBE, 1, put_off.value) == 30
    assert await content_store.verdict_of(ingested_video.asset.id, VerdictProduct.PROBE) is None

    context.job = replace(context.job, attempts=3)
    with pytest.raises(jobs.Unusable):
        await read(context)
    verdict = await content_store.verdict_of(ingested_video.asset.id, VerdictProduct.PROBE)
    assert verdict is not None
    assert (verdict.code, verdict.transient) == (reason.value, True)


async def test_a_picture_is_read_to_its_end_before_its_second_look(
    ingested_picture: Ingested,
    context_for: Context,
    content_store: ContentStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:

    async def dropped(_path: Path, _size: int) -> str:
        raise OSError("the share dropped")

    monkeypatch.setattr(hashing, "whole_digest_of", dropped)
    context = await context_for(jobs.THUMBNAIL, {"asset_id": ingested_picture.asset.id})
    wrapped = jobs.recording_verdicts(
        await _raising(jobs.Unusable("no frame")), VerdictProduct.THUMBNAILS
    )
    with pytest.raises(OSError, match="the share dropped"):
        await wrapped(context)

    verdict = await content_store.verdict_of(ingested_picture.asset.id, VerdictProduct.THUMBNAILS)
    assert verdict is None


async def test_a_share_that_blinked_keeps_its_retries_and_leaves_no_verdict(
    ingested_video: Ingested,
    context_for: Context,
    content_store: ContentStore,
) -> None:
    context = await context_for(jobs.PROBE, {"asset_id": ingested_video.asset.id})
    wrapped = jobs.recording_verdicts(
        await _raising(media.FFmpegError("ffmpeg.exe failed: Input/output error")),
        VerdictProduct.PROBE,
    )

    with pytest.raises(media.FFmpegError) as raised:
        await wrapped(context)

    assert not isinstance(raised.value, JobFailedPermanently)
    assert await content_store.verdict_of(ingested_video.asset.id, VerdictProduct.PROBE) is None
