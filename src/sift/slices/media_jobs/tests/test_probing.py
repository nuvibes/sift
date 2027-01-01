# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from structlog.testing import capture_logs

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel import media
from sift.kernel.config import Settings
from sift.kernel.content import (
    ContentStore,
    Ingested,
    VerdictProduct,
)
from sift.kernel.content.identity import PROBE_VERSION
from sift.kernel.db import Database
from sift.kernel.hardware import HardwareReport
from sift.kernel.ids import new_id
from sift.kernel.ingress import CLASSIFIER_VERSION, Kind, MediaType, Origin, verify_ingress
from sift.kernel.jobs import (
    JobContext,
    JobFailedPermanently,
    JobQueue,
    SystemCapabilities,
)
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.switchboard import JobSwitchedOff
from sift.kernel.jobs.tuning import BACKGROUND_PRIORITY, DEFAULT_PRIORITY, WAITED_ON_PRIORITY
from sift.kernel.jobs.worker_pool import registered_families, registered_handlers
from sift.kernel.media import Source
from sift.kernel.ml.steps import WORKER_MODULE
from sift.slices.importing.service import ImportPolicy
from sift.slices.importing.store import RootPreferences
from sift.slices.media_jobs import (
    ffmpeg,
    jobs,
    probing,
    tuning,
)
from sift.slices.media_jobs.tests.conftest import VIDEO_SECONDS, webp_tools
from sift.slices.media_jobs.tests.support import (
    Context,
    force_the_gap,
    probe_and_fingerprint,
    watch_enqueues,
)
from sift.testing.fixtures import LibraryRoot
from sift.testing.logs import uncached_log

pytestmark = [pytest.mark.integration]


async def test_probe_records_what_the_file_actually_is(
    ingested_video: Ingested,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    asset_id = ingested_video.asset.id
    assert ingested_video.asset.probed_at is None

    await jobs.probe(
        await context_for("probe", {"asset_id": asset_id}), settings=settings, hardware=hardware
    )

    asset = await content_store.get(asset_id)
    assert asset is not None
    assert (asset.width, asset.height) == (320, 240)
    assert asset.duration_ms == pytest.approx(VIDEO_SECONDS * 1000, abs=200)
    assert asset.vcodec == "h264"
    assert asset.probed_at is not None
    assert asset.fps == pytest.approx(15.0, abs=0.1)
    assert asset.container == "mp4"


async def test_an_animated_webp_is_probed_through_a_readable_copy(
    animated_webp: Path,
    content_store: ContentStore,
    library_root: LibraryRoot,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    tmp_path: Path,
) -> None:
    settings = settings.model_copy(update=webp_tools(tmp_path / "tools", frames=5, size="64x64"))
    checked = verify_ingress(animated_webp, origin=Origin.SCAN, settings=settings)
    assert checked.media.name == "webp-animated"
    ingested = await content_store.ingest(
        checked, root_id=library_root.id, rel_path=animated_webp.name
    )
    assert ingested.asset.container is None

    await jobs.probe(
        await context_for("probe", {"asset_id": ingested.asset.id}),
        settings=settings,
        hardware=hardware,
    )
    await jobs.fingerprint_arrival(
        await context_for(jobs.FINGERPRINT_FILE, {"asset_id": ingested.asset.id}),
        settings=settings,
    )

    asset = await content_store.get(ingested.asset.id)
    assert asset is not None
    assert (asset.width, asset.height) == (64, 64)
    assert asset.duration_ms
    assert asset.phash is not None
    assert asset.videohash is not None
    kinds = [one.kind.value for one in await content_store.derivatives(ingested.asset.id)]
    assert kinds == ["rendition"]


async def test_a_still_is_never_given_a_duration_however_ffprobe_read_it(
    ingested_picture: Ingested,
    ingested_video: Ingested,
    picture: Path,
    video: Path,
) -> None:
    read_as_a_one_frame_video = ffmpeg.Probed(
        width=320, height=240, duration_ms=40, fps=25.0, vcodec="mjpeg", acodec=None
    )
    still = Source(
        asset=ingested_picture.asset,
        location=ingested_picture.location,
        path=picture,
        original=picture,
    )
    moving = Source(
        asset=ingested_video.asset,
        location=ingested_video.location,
        path=video,
        original=video,
    )

    assert probing._duration_of(still, read_as_a_one_frame_video) is None
    assert probing._duration_of(moving, read_as_a_one_frame_video) == 40


async def test_probe_refuses_a_file_that_does_not_decode(
    content_store: ContentStore,
    library_root: LibraryRoot,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    video: Path,
) -> None:
    from sift.slices.media_jobs.tests.conftest import take_in

    taken = await take_in(content_store, library_root, video, settings)
    video.write_bytes(video.read_bytes()[: len(video.read_bytes()) // 3])

    with pytest.raises(jobs.Unusable, match=r"Sift couldn't open the file\."):
        await jobs.probe(
            await context_for("probe", {"asset_id": taken.asset.id}),
            settings=settings,
            hardware=hardware,
        )

    asset = await content_store.get(taken.asset.id)
    assert asset is not None
    assert asset.probed_at is None, "a file that will not decode was written down as probed"
    assert await content_store.derivatives(taken.asset.id) == []


async def test_a_file_that_will_not_decode_is_failed_once_and_written_on_the_file(
    content_store: ContentStore,
    library_root: LibraryRoot,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    video: Path,
) -> None:
    from sift.slices.media_jobs.tests.conftest import take_in

    assert issubclass(jobs.Unusable, JobFailedPermanently)
    taken = await take_in(content_store, library_root, video, settings)
    video.write_bytes(video.read_bytes()[: len(video.read_bytes()) // 3])
    probe = registered_handlers()[jobs.PROBE]

    with pytest.raises(jobs.Unusable):
        await probe(await context_for("probe", {"asset_id": taken.asset.id}))

    verdict = await content_store.verdict_of(taken.asset.id, VerdictProduct.PROBE)
    assert verdict is not None
    assert verdict.code == "not_decodable" and verdict.transient is False
    assert "Sift couldn't open the file." in verdict.reason
    assert await content_store.unread_count() == 0, "read and refused is not unread"


async def test_a_file_in_a_denied_format_is_refused_for_its_format_and_looked_at_once(
    content_store: ContentStore,
    library_root: LibraryRoot,
    context_for: Context,
    settings: Settings,
    video: Path,
    tmp_path: Path,
) -> None:
    from sift.slices.media_jobs.tests.conftest import take_in

    taken = await take_in(content_store, library_root, video, settings)
    made = tmp_path / "clip.mov"
    pattern = ["-f", "lavfi", "-i", "testsrc=size=160x120:rate=4:duration=1"]
    encoder = ["-c:v", "cfhd", "-pix_fmt", "yuv422p10le", str(made)]
    await media.run([settings.ffmpeg_path, *pattern, *encoder], time_limit=60)
    video.write_bytes(made.read_bytes())

    with capture_logs() as said:
        for job, product in (
            (jobs.PROBE, VerdictProduct.PROBE),
            (jobs.FINGERPRINT_FILE, VerdictProduct.FINGERPRINTS),
        ):
            with pytest.raises(jobs.Unusable, match="doesn't support the CineForm format"):
                await registered_handlers()[job](
                    await context_for(job, {"asset_id": taken.asset.id})
                )
            verdict = await content_store.verdict_of(taken.asset.id, product)
            assert verdict is not None
            assert verdict.code == "format_not_processed" and verdict.transient is False
    assert "file.looked_at_again" not in [one["event"] for one in said]


async def test_probe_never_moves_a_file_it_refuses(
    content_store: ContentStore,
    library_root: LibraryRoot,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    video: Path,
) -> None:
    from sift.slices.media_jobs.tests.conftest import take_in

    taken = await take_in(content_store, library_root, video, settings)
    video.write_bytes(b"\x00" * 4096)

    with pytest.raises(jobs.Unusable):
        await jobs.probe(
            await context_for("probe", {"asset_id": taken.asset.id}),
            settings=settings,
            hardware=hardware,
        )

    assert video.exists(), "a scanned file was moved out of the library"
    assert list(library_root.path.iterdir()) == [video]


async def test_probe_starts_the_jobs_that_draw_the_file(
    ingested_video: Ingested,
    context_for: Context,
    job_queue: JobQueue,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    context = await context_for("probe", {"asset_id": ingested_video.asset.id})

    await jobs.probe(context, settings=settings, hardware=hardware)

    children = await job_queue.children(context.job.id)
    assert {child.type for child in children} == {
        "thumbnail",
        "preview",
        "sprite",
        "fingerprint_file",
    }
    assert all(child.payload == {"asset_id": ingested_video.asset.id} for child in children)


async def test_a_probe_writes_the_reading_and_its_files_work_and_nothing_else(
    ingested_video: Ingested,
    context_for: Context,
    temp_db: Database,
    settings: Settings,
    hardware: HardwareReport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context = await context_for("probe", {"asset_id": ingested_video.asset.id})
    blocks = 0
    write = temp_db.write

    @asynccontextmanager
    async def counted() -> AsyncIterator[object]:
        nonlocal blocks
        blocks += 1
        async with write() as connection:
            yield connection

    monkeypatch.setattr(temp_db, "write", counted)
    await jobs.probe(context, settings=settings, hardware=hardware)

    assert blocks == 2


async def test_a_row_whose_kind_its_bytes_refute_goes_back_to_the_classifier_unread(
    ingested_video: Ingested,
    content_store: ContentStore,
    context_for: Context,
    job_queue: JobQueue,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    asset_id = ingested_video.asset.id
    still = MediaType("png", Kind.IMAGE, "png", frozenset({".png"}), "image/png")
    await content_store.reclassify(asset_id, still)
    context = await context_for("probe", {"asset_id": asset_id})

    await jobs.probe(context, settings=settings, hardware=hardware)

    asset = await content_store.get(asset_id)
    assert asset is not None
    assert (asset.media_type, asset.mime) == ("image", "image/png"), "nothing written over it"
    assert asset.probed_at is None
    assert asset.classified_version < CLASSIFIER_VERSION
    assert await job_queue.children(context.job.id) == []
    assert await job_queue.outstanding(jobs.RECLASSIFY) == 1

    await jobs.reclassify(
        await context_for(jobs.RECLASSIFY, {}), settings=settings, hardware=hardware
    )

    asset = await content_store.get(asset_id)
    assert asset is not None
    assert (asset.media_type, asset.mime) == ("video", "video/mp4")
    assert asset.classified_version == CLASSIFIER_VERSION


async def test_a_scan_only_probe_hands_out_the_thumbnail_and_the_fingerprints_it_skipped(
    ingested_video: Ingested,
    context_for: Context,
    content_store: ContentStore,
    job_queue: JobQueue,
    settings: Settings,
    hardware: HardwareReport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[str] = []

    async def noting(job_type: str, *args: object, **kwargs: object) -> str:
        asked.append(job_type)
        return "never"

    monkeypatch.setattr(job_queue, "enqueue_when_settled", noting)
    asset_id = ingested_video.asset.id
    context = await context_for("probe", {"asset_id": asset_id, "scan_only": True})
    await jobs.probe(context, settings=settings, hardware=hardware)
    assert [child.type for child in await job_queue.children(context.job.id)] == [jobs.THUMBNAIL]
    assert asked == [jobs.FINGERPRINT_FOR_STASH_BOXES], (
        "a scan-only probe asked for work beyond the fingerprints it deliberately skipped"
    )
    asset = await content_store.get(asset_id)
    assert asset is not None
    assert asset.probed_at is not None
    assert (asset.width, asset.height) == (320, 240)


@pytest.mark.parametrize("scan_only", [True, False])
async def test_every_file_gets_its_thumbnail_whatever_the_switches_say(
    ingested_video: Ingested,
    context_for: Context,
    job_queue: JobQueue,
    settings: Settings,
    hardware: HardwareReport,
    scan_only: bool,
) -> None:

    async def nothing(_job_type: str, _asset_id: str | None) -> bool:
        return False

    payload: dict[str, object] = {"asset_id": ingested_video.asset.id}
    if scan_only:
        payload["scan_only"] = True
    context = await context_for("probe", payload)
    await jobs.probe(context, settings=settings, hardware=hardware, should_generate=nothing)
    children = await job_queue.children(context.job.id)
    assert [child.type for child in children] == ["thumbnail"]


async def test_the_thumbnail_is_handed_out_before_the_fingerprints_are_made(
    ingested_video: Ingested,
    context_for: Context,
    job_queue: JobQueue,
    content_store: ContentStore,
    settings: Settings,
    hardware: HardwareReport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context = await context_for("probe", {"asset_id": ingested_video.asset.id})
    written: list[str] = []

    async def watched(asset_id: str, **_kwargs: object) -> None:
        written.append(asset_id)

    monkeypatch.setattr(content_store, "record_fingerprints", watched)
    await jobs.probe(context, settings=settings, hardware=hardware)

    handed = [child.type for child in await job_queue.children(context.job.id)]
    assert written == [], "the read wrote no fingerprint"
    assert registered_families()[jobs.FINGERPRINT_FILE] is Family.FINGERPRINT
    assert handed[0] == jobs.THUMBNAIL
    assert handed.count(jobs.FINGERPRINT_FILE) == 1
    assert handed.index(jobs.FINGERPRINT_FILE) > max(
        handed.index(jobs.PREVIEW), handed.index(jobs.SPRITE)
    ), "the fingerprints come after every picture"
    asset = await content_store.get(ingested_video.asset.id)
    assert asset is not None and asset.width and asset.phash is None


async def test_a_probe_does_not_fingerprint_where_fingerprints_are_switched_off(
    ingested_video: Ingested,
    context_for: Context,
    content_store: ContentStore,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    asked: list[str] = []

    async def no_fingerprints(job_type: str, _asset_id: str | None = None) -> bool:
        asked.append(job_type)
        return job_type != jobs.FINGERPRINT_FILE

    asset_id = ingested_video.asset.id
    off = await context_for("probe", {"asset_id": asset_id})
    await jobs.probe(off, settings=settings, hardware=hardware, should_generate=no_fingerprints)

    asset = await content_store.get(asset_id)
    assert asset is not None and asset.width, "the file was still read"
    assert asset.phash is None and asset.oshash is None
    assert jobs.FINGERPRINT_FILE in asked
    handed = [child.type for child in await off.queue.children(off.job.id)]
    assert jobs.FINGERPRINT_FILE not in handed, "switched off, no fingerprint job is made"

    on = await context_for("probe", {"asset_id": asset_id})
    await jobs.probe(on, settings=settings, hardware=hardware)
    handed = [child.type for child in await on.queue.children(on.job.id)]
    assert handed.count(jobs.FINGERPRINT_FILE) == 1, "switched on, exactly one"


async def test_a_scan_only_probe_does_no_fingerprinting(
    ingested_video: Ingested,
    context_for: Context,
    content_store: ContentStore,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    asset_id = ingested_video.asset.id
    context = await context_for("probe", {"asset_id": asset_id, "scan_only": True})

    await jobs.probe(context, settings=settings, hardware=hardware)

    asset = await content_store.get(asset_id)
    assert asset is not None
    assert asset.phash is None, "a scan asked for on its own still built a frame fingerprint"
    assert asset.videohash is None
    assert asset.oshash is None
    assert asset.video_phash is None
    assert await content_store.unfingerprinted(10) == [asset_id]


async def test_an_ordinary_probe_still_fingerprints(
    ingested_video: Ingested,
    context_for: Context,
    content_store: ContentStore,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    asset_id = ingested_video.asset.id
    context = await context_for("probe", {"asset_id": asset_id})

    await probe_and_fingerprint(context, settings=settings, hardware=hardware)

    asset = await content_store.get(asset_id)
    assert asset is not None
    assert asset.phash, "an ordinary probe stopped fingerprinting"
    assert asset.oshash is not None
    assert await content_store.unfingerprinted(10) == []


async def test_a_second_scan_only_pass_does_not_erase_the_fingerprints(
    ingested_video: Ingested,
    context_for: Context,
    content_store: ContentStore,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    asset_id = ingested_video.asset.id
    await probe_and_fingerprint(
        await context_for("probe", {"asset_id": asset_id}), settings=settings, hardware=hardware
    )
    before = await content_store.get(asset_id)
    assert before is not None and before.phash

    await probe_and_fingerprint(
        await context_for("probe", {"asset_id": asset_id, "scan_only": True}),
        settings=settings,
        hardware=hardware,
    )

    after = await content_store.get(asset_id)
    assert after is not None
    assert after.phash == before.phash, "a scan-only rescan erased the fingerprints it did not take"
    assert after.oshash == before.oshash
    assert after.probed_at is not None


async def test_a_derivative_turned_off_in_settings_is_not_started(
    ingested_video: Ingested,
    context_for: Context,
    job_queue: JobQueue,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    disabled = {"preview"}

    async def should_generate(job_type: str, _asset_id: str | None = None) -> bool:
        return job_type not in disabled

    context = await context_for("probe", {"asset_id": ingested_video.asset.id})

    await jobs.probe(context, settings=settings, hardware=hardware, should_generate=should_generate)

    children = await job_queue.children(context.job.id)
    assert {child.type for child in children} == {
        "thumbnail",
        "sprite",
        "fingerprint_file",
    }


async def test_a_still_gets_no_sprite_job(
    ingested_picture: Ingested,
    context_for: Context,
    job_queue: JobQueue,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    context = await context_for("probe", {"asset_id": ingested_picture.asset.id})

    await jobs.probe(context, settings=settings, hardware=hardware)

    children = await job_queue.children(context.job.id)
    assert {child.type for child in children} == {"thumbnail", "fingerprint_file"}


async def test_a_job_for_an_asset_that_is_gone_says_so(
    context_for: Context, settings: Settings, hardware: HardwareReport
) -> None:
    with pytest.raises(jobs.MissingAsset):
        await jobs.probe(
            await context_for("probe", {"asset_id": new_id()}), settings=settings, hardware=hardware
        )


async def test_a_job_with_no_asset_id_is_a_bug_and_says_so(
    context_for: Context, settings: Settings, hardware: HardwareReport
) -> None:
    payloads: list[dict[str, object]] = [{}, {"asset_id": ""}, {"asset_id": 12}]
    for payload in payloads:
        with pytest.raises(ValueError, match="which file"):
            await jobs.probe(
                await context_for("probe", payload), settings=settings, hardware=hardware
            )


async def test_an_unreachable_copy_is_worth_retrying_and_a_missing_asset_is_not(
    ingested_video: Ingested,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    video: Path,
) -> None:
    unplugged = video.parent.with_name(video.parent.name + "-unplugged")
    video.parent.rename(unplugged)

    with pytest.raises(jobs.NoReadableCopy, match="drive or network share is connected"):
        await jobs.probe(
            await context_for("probe", {"asset_id": ingested_video.asset.id}),
            settings=settings,
            hardware=hardware,
        )

    unplugged.rename(video.parent)
    video.unlink()
    with pytest.raises(jobs.NoReadableCopy, match="moved or deleted"):
        await jobs.probe(
            await context_for("probe", {"asset_id": ingested_video.asset.id}),
            settings=settings,
            hardware=hardware,
        )


async def test_a_location_already_known_to_be_gone_is_not_opened(
    ingested_video: Ingested,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    await content_store.mark_missing(ingested_video.location.id)

    with pytest.raises(jobs.NoReadableCopy):
        await jobs.probe(
            await context_for("probe", {"asset_id": ingested_video.asset.id}),
            settings=settings,
            hardware=hardware,
        )


async def test_probe_reads_a_gif(
    content_store: ContentStore,
    library_root: LibraryRoot,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    animation: Path,
) -> None:
    from sift.slices.media_jobs.tests.conftest import take_in

    taken = await take_in(content_store, library_root, animation, settings)
    assert taken.asset.media_type == "gif"

    await probe_and_fingerprint(
        await context_for("probe", {"asset_id": taken.asset.id}),
        settings=settings,
        hardware=hardware,
    )

    asset = await content_store.get(taken.asset.id)
    assert asset is not None
    assert (asset.width, asset.height) == (64, 64)
    assert asset.duration_ms is not None and asset.duration_ms > 0
    assert asset.container == "gif"
    assert asset.vcodec == "gif"
    assert asset.phash is not None
    assert asset.videohash is not None and len(asset.videohash) == 16 * 30


async def test_a_settling_pass_switched_off_at_the_board_is_skipped_and_said(
    ingested_video: Ingested,
    context_for: Context,
    job_queue: JobQueue,
    settings: Settings,
    hardware: HardwareReport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context = await context_for("probe", {"asset_id": ingested_video.asset.id})

    async def refusing(job_type: str, payload: object = None, **how: object) -> str:
        raise JobSwitchedOff(f"{job_type} is switched off")

    context.queue.enqueue_when_settled = refusing  # type: ignore[method-assign]
    uncached_log(monkeypatch, probing)
    with capture_logs() as written:
        await jobs.probe(
            context,
            settings=settings,
            hardware=hardware,
            settles_into=(jobs.FINGERPRINT_FOR_STASH_BOXES,),
        )
    assert [line["job_type"] for line in written if line["event"] == "media.settling_skipped"] == [
        jobs.FINGERPRINT_FOR_STASH_BOXES
    ]
    assert await job_queue.outstanding(jobs.FINGERPRINT_FOR_STASH_BOXES) == 0


async def test_whole_library_work_a_probe_would_ask_for_is_skipped_when_it_is_switched_off(
    ingested_video: Ingested,
    context_for: Context,
    job_queue: JobQueue,
    settings: Settings,
    hardware: HardwareReport,
) -> None:

    async def never(_job_type: str, _asset_id: str | None = None) -> bool:
        return False

    refused = await context_for("probe", {"asset_id": ingested_video.asset.id})

    await jobs.probe(
        refused,
        settings=settings,
        hardware=hardware,
        should_generate=never,
        settles_into=(jobs.FINGERPRINT_FOR_STASH_BOXES,),
    )

    assert await job_queue.outstanding(jobs.FINGERPRINT_FOR_STASH_BOXES) == 0
    assert [child.type for child in await job_queue.children(refused.job.id)] == ["thumbnail"]


async def test_a_file_removed_while_it_was_being_probed_says_so(
    ingested_video: Ingested,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context = await context_for("probe", {"asset_id": ingested_video.asset.id})

    async def vanished(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(content_store, "record_probe", vanished)

    with pytest.raises(jobs.MissingAsset, match=r"The file isn't in your library anymore\."):
        await jobs.probe(context, settings=settings, hardware=hardware)


async def test_whole_library_work_a_probe_asks_for_is_queued_when_it_is_switched_on(
    ingested_video: Ingested,
    context_for: Context,
    job_queue: JobQueue,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    await jobs.probe(
        await context_for("probe", {"asset_id": ingested_video.asset.id}),
        settings=settings,
        hardware=hardware,
        settles_into=(jobs.FINGERPRINT_FOR_STASH_BOXES,),
    )

    assert await job_queue.outstanding(jobs.FINGERPRINT_FOR_STASH_BOXES) == 1


async def test_every_read_a_probe_makes_of_a_file_takes_its_storage_lane(
    video: Path,
    ingested_video: Ingested,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from contextlib import asynccontextmanager

    from sift.kernel import lanes

    asked: list[Path] = []

    @asynccontextmanager
    async def counting(path: Path) -> AsyncIterator[None]:
        asked.append(path)
        yield

    monkeypatch.setattr(lanes, "reading", counting)

    await probe_and_fingerprint(
        await context_for("probe", {"asset_id": ingested_video.asset.id}),
        settings=settings,
        hardware=hardware,
    )

    of_the_file = [one for one in asked if one == video]
    assert len(of_the_file) >= 4, asked
    assert all(one == video for one in asked), "a read of something that is not the file"


async def test_a_videos_probe_asks_ffprobe_once_and_the_gate_reads_its_answer(
    ingested_video: Ingested,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import subprocess

    await ffmpeg.probe_tool(settings=settings)
    launched: list[str] = []
    real = subprocess.Popen

    class Counted(real):  # type: ignore[misc,valid-type]
        def __init__(self, args: Any, *rest: Any, **options: Any) -> None:
            if WORKER_MODULE not in args and "-decoders" not in args:
                launched.append(Path(str(args[0])).stem)
            super().__init__(args, *rest, **options)

    monkeypatch.setattr(subprocess, "Popen", Counted)
    await probing.probe(
        await context_for("probe", {"asset_id": ingested_video.asset.id}),
        settings=settings,
        hardware=hardware,
    )

    assert launched == ["ffprobe"]


async def test_a_file_taken_in_and_never_read_gets_its_probe_at_start(
    ingested_video: Ingested,
    context_for: Context,
    content_store: ContentStore,
    job_queue: JobQueue,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    asset_id = ingested_video.asset.id
    assert await content_store.unread_count() == 1

    context = await context_for(jobs.READ_UNREAD, {})
    await jobs.read_unread(context, settings=settings, hardware=hardware)
    children = await job_queue.children(context.job.id)
    assert [(child.type, dict(child.payload)) for child in children] == [
        (jobs.PROBE, {"asset_id": asset_id, "scan_only": True})
    ]

    again = await context_for(jobs.READ_UNREAD, {})
    await jobs.read_unread(again, settings=settings, hardware=hardware)
    assert await job_queue.children(again.job.id) == []


async def test_a_file_an_ordinary_probe_is_already_reading_is_left_to_it(
    ingested_video: Ingested,
    context_for: Context,
    job_queue: JobQueue,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    await job_queue.enqueue(jobs.PROBE, {"asset_id": ingested_video.asset.id})
    context = await context_for(jobs.READ_UNREAD, {})
    await jobs.read_unread(context, settings=settings, hardware=hardware)
    assert await job_queue.children(context.job.id) == [], "a read is already on its way"


async def test_the_pass_walks_every_page_of_never_read_files(
    ingested_video: Ingested,
    context_for: Context,
    job_queue: JobQueue,
    settings: Settings,
    hardware: HardwareReport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tuning, "UNREAD_BATCH", 1)
    context = await context_for(jobs.READ_UNREAD, {})
    await jobs.read_unread(context, settings=settings, hardware=hardware)
    assert len(await job_queue.children(context.job.id)) == 1


async def test_a_scan_only_probe_asks_for_the_fingerprints_it_skipped(
    ingested_video: Ingested,
    context_for: Context,
    job_queue: JobQueue,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    await jobs.probe(
        await context_for("probe", {"asset_id": ingested_video.asset.id, "scan_only": True}),
        settings=settings,
        hardware=hardware,
    )

    assert await job_queue.outstanding(jobs.FINGERPRINT_FOR_STASH_BOXES) == 1


async def test_a_scan_only_probe_of_a_file_with_its_fingerprints_asks_for_no_pass(
    ingested_video: Ingested,
    context_for: Context,
    job_queue: JobQueue,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    asset_id = ingested_video.asset.id
    await probe_and_fingerprint(
        await context_for("probe", {"asset_id": asset_id}), settings=settings, hardware=hardware
    )

    await jobs.probe(
        await context_for("probe", {"asset_id": asset_id, "scan_only": True}),
        settings=settings,
        hardware=hardware,
    )

    assert await job_queue.outstanding(jobs.FINGERPRINT_FOR_STASH_BOXES) == 0


async def test_a_scan_only_probe_does_not_ask_when_fingerprints_are_switched_off(
    ingested_video: Ingested,
    context_for: Context,
    job_queue: JobQueue,
    settings: Settings,
    hardware: HardwareReport,
) -> None:

    async def never(_job_type: str, _asset_id: str | None = None) -> bool:
        return False

    await jobs.probe(
        await context_for("probe", {"asset_id": ingested_video.asset.id, "scan_only": True}),
        settings=settings,
        hardware=hardware,
        should_generate=never,
    )

    assert await job_queue.outstanding(jobs.FINGERPRINT_FOR_STASH_BOXES) == 0


async def test_the_fingerprint_pass_a_scan_only_probe_asks_for_runs_last(
    ingested_video: Ingested,
    context_for: Context,
    job_queue: JobQueue,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    await jobs.probe(
        await context_for("probe", {"asset_id": ingested_video.asset.id, "scan_only": True}),
        settings=settings,
        hardware=hardware,
    )

    page = await job_queue.list(job_type=jobs.FINGERPRINT_FOR_STASH_BOXES)
    assert [row.priority for row in page.jobs] == [BACKGROUND_PRIORITY]
    assert BACKGROUND_PRIORITY > DEFAULT_PRIORITY, "background work would run FIRST"


async def test_a_file_in_two_folders_is_really_generated_for_when_either_allows(
    temp_db: Database,
    content_store: ContentStore,
    library_root: LibraryRoot,
    ingested_video: Ingested,
    video: Path,
    settings: Settings,
    tmp_path: Path,
    context_for: Context,
    job_queue: JobQueue,
    hardware: HardwareReport,
) -> None:

    class Hub:
        async def get_app(self, key: str) -> object:
            return True

        async def get_user(self, user_id: str, key: str) -> object:
            return True

    second = tmp_path / "second-library"
    second.mkdir(exist_ok=True)
    root_id = new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
        (root_id, "second", str(second), 1_700_000_000),
    )
    landed = second / video.name
    landed.write_bytes(video.read_bytes())
    checked = verify_ingress(landed, origin=Origin.SCAN, settings=settings)
    again = await content_store.ingest(checked, root_id=root_id, rel_path=video.name)
    assert again.asset.id == ingested_video.asset.id, "the same bytes became two assets"

    roots = RootPreferences(temp_db)
    await roots.set(library_root.id, {"performance.generate_previews": False})
    policy = ImportPolicy(
        settings=Hub(),
        content=content_store,
        roots=roots,
        gates={"preview": ("performance.generate_previews",)},
        overridable=("performance.generate_previews",),
    )

    context = await context_for("probe", {"asset_id": ingested_video.asset.id})
    await jobs.probe(
        context,
        settings=settings,
        hardware=hardware,
        should_generate=policy.allows,
    )

    children = {child.type for child in await job_queue.children(context.job.id)}
    assert "preview" in children, (
        "one folder said no, the other followed a library that said yes, and the preview was "
        "never queued, which is the refusal the rule says in writing it will not make"
    )


async def test_a_library_from_before_the_answer_was_kept_is_caught_up(
    video: Path,
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    hardware: HardwareReport,
    context_for: Context,
) -> None:
    checked = verify_ingress(video, origin=Origin.SCAN, settings=settings)
    ingested = await content_store.ingest(checked, root_id=library_root.id, rel_path=video.name)
    await content_store.record_probe(ingested.asset.id, width=320, height=240)
    assert await content_store.assets_lacking_probe_rows(10) == [ingested.asset.id]

    await jobs.keep_probes(
        await context_for("keep_probes", {}), settings=settings, hardware=hardware
    )

    assert await content_store.assets_lacking_probe_rows(10) == []
    asset = await content_store.get(ingested.asset.id)
    assert asset is not None
    assert asset.width == 320, "the catch-up blanked a field it was never asked to write"


async def test_the_catch_up_keeps_what_the_tool_said_and_strips_where_it_was_taken(
    video: Path,
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    hardware: HardwareReport,
    context_for: Context,
    temp_db: Database,
) -> None:
    checked = verify_ingress(video, origin=Origin.SCAN, settings=settings)
    ingested = await content_store.ingest(checked, root_id=library_root.id, rel_path=video.name)
    await content_store.record_probe(ingested.asset.id, width=320, height=240)

    await jobs.keep_probes(
        await context_for("keep_probes", {}), settings=settings, hardware=hardware
    )

    async with temp_db.write() as connection:
        (row,) = await connection.execute_fetchall(
            "SELECT tool, body, probe_version FROM asset_probes WHERE asset_id = ?",
            (ingested.asset.id,),
        )
    kept = ffmpeg.read_kept_probe(bytes(row["body"]))
    assert kept["streams"], "the kept answer describes no streams"
    assert row["probe_version"] == PROBE_VERSION
    assert "ffprobe" in str(row["tool"]).lower()
    assert "location" not in ffmpeg.read_kept_probe(bytes(row["body"])).__str__().lower()


async def test_a_probes_children_carry_the_probes_own_urgency(
    ingested_video: Ingested,
    job_queue: JobQueue,
    capabilities: SystemCapabilities,
    handlers: None,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    job_id = await job_queue.enqueue(
        "probe", {"asset_id": ingested_video.asset.id}, priority=WAITED_ON_PRIORITY
    )
    worker_id = new_id()
    while (job := await job_queue.claim(worker_id)) is not None and job.id != job_id:
        pass
    assert job is not None
    context = JobContext(job=job, worker_id=worker_id, queue=job_queue, capabilities=capabilities)

    await jobs.probe(context, settings=settings, hardware=hardware)

    children = await job_queue.children(job_id)
    assert children
    assert {child.priority for child in children} == {WAITED_ON_PRIORITY}


async def test_a_follow_on_carries_what_the_composition_root_adds_to_its_payload(
    ingested_video: Ingested,
    context_for: Context,
    job_queue: JobQueue,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    from sift.kernel.jobs import register_handler

    async def nothing(_context: JobContext) -> None:
        return None

    register_handler("claims_only", nothing, name="Claiming")
    context = await context_for("probe", {"asset_id": ingested_video.asset.id})

    await jobs.probe(
        context,
        settings=settings,
        hardware=hardware,
        follow_on=("claims_only",),
        follow_on_payloads={"claims_only": {"claim_only": True, "asset_id": "not-this-one"}},
    )

    children = {child.type: child for child in await job_queue.children(context.job.id)}
    assert children["claims_only"].payload == {
        "claim_only": True,
        "asset_id": ingested_video.asset.id,
    }
    assert children["thumbnail"].payload == {"asset_id": ingested_video.asset.id}


async def test_a_file_needing_repair_gets_no_copy_until_it_is_played(
    ingested_video: Ingested,
    context_for: Context,
    job_queue: JobQueue,
    content_store: ContentStore,
    settings: Settings,
    hardware: HardwareReport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    force_the_gap(monkeypatch, tuning.MAX_INTERLEAVE_GAP_BYTES + 1)
    context = await context_for("probe", {"asset_id": ingested_video.asset.id})

    await jobs.probe(context, settings=settings, hardware=hardware)

    handed = [child.type for child in await job_queue.children(context.job.id)]
    assert "remux" not in handed
    assert {"preview", "sprite"} <= set(handed)
    from sift.kernel.jobs import claim_rank
    from sift.kernel.jobs.worker_pool import TRAILING_RANK

    assert claim_rank(jobs.REMUX) == TRAILING_RANK


async def test_a_probe_writes_how_long_the_picture_runs(
    ingested_video: Ingested,
    content_store: ContentStore,
    settings: Settings,
    hardware: HardwareReport,
    context_for: Context,
) -> None:
    await jobs.probe(
        await context_for(jobs.PROBE, {"asset_id": ingested_video.asset.id, "scan_only": True}),
        settings=settings,
        hardware=hardware,
    )

    asset = await content_store.get(ingested_video.asset.id)
    assert asset is not None
    assert asset.video_duration_ms is not None and asset.video_duration_ms > 0


def _switch_off(job_queue: JobQueue, job_type: str) -> None:
    from sift.kernel.jobs.switchboard import Switch

    async def off() -> bool:
        return False

    job_queue.switchboard.declare(Switch(key="test.off", refusal="switched off", on=off), job_type)


async def test_a_probe_whose_follow_on_passes_are_switched_off_asks_for_none_and_finishes(
    ingested_video: Ingested,
    context_for: Context,
    job_queue: JobQueue,
    settings: Settings,
    hardware: HardwareReport,
    content_store: ContentStore,
) -> None:
    _switch_off(job_queue, jobs.FINGERPRINT_FOR_STASH_BOXES)

    await jobs.probe(
        await context_for("probe", {"asset_id": ingested_video.asset.id, "scan_only": True}),
        settings=settings,
        hardware=hardware,
        settles_into=(jobs.FINGERPRINT_FOR_STASH_BOXES,),
    )

    assert await job_queue.outstanding(jobs.FINGERPRINT_FOR_STASH_BOXES) == 0
    stored = await content_store.get(ingested_video.asset.id)
    assert stored is not None and stored.probed_at is not None


async def test_a_library_with_nothing_to_keep_asks_for_nothing(
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    job_queue: JobQueue,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context = await context_for("keep_probes", {})
    started = watch_enqueues(job_queue, monkeypatch)

    await jobs.keep_probes(context, settings=settings, hardware=hardware)

    assert started == []


async def test_a_file_on_a_drive_that_is_away_is_not_written_down_and_asks_for_no_next_page(
    video: Path,
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    hardware: HardwareReport,
    context_for: Context,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sift.slices.media_jobs.tests.conftest import take_in

    ingested = await take_in(content_store, library_root, video, settings)
    await content_store.record_probe(ingested.asset.id, width=320, height=240)
    video.unlink()
    monkeypatch.setattr(tuning, "STAMP_BATCH", 1)
    context = await context_for("keep_probes", {})
    asked: list[str] = []

    async def noting(job_type: str, payload: object = None, **how: object) -> str:
        asked.append(job_type)
        return "asked"

    context.queue.enqueue_when_settled = noting  # type: ignore[method-assign]

    await jobs.keep_probes(context, settings=settings, hardware=hardware)

    assert await content_store.assets_lacking_probe_rows(10) == [ingested.asset.id]
    assert asked == []


async def test_a_file_the_tool_refuses_is_kept_as_an_empty_answer_and_the_next_page_is_asked_for(
    video: Path,
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    hardware: HardwareReport,
    context_for: Context,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sift.slices.media_jobs.tests.conftest import take_in

    ingested = await take_in(content_store, library_root, video, settings)
    await content_store.record_probe(ingested.asset.id, width=320, height=240)

    async def refuses(*args: object, **kwargs: object) -> dict[str, object]:
        raise ffmpeg.FFmpegError("ffprobe failed: moov atom not found")

    monkeypatch.setattr(ffmpeg, "run_json", refuses)
    monkeypatch.setattr(tuning, "STAMP_BATCH", 1)
    context = await context_for("keep_probes", {})
    asked: list[str] = []

    async def noting(job_type: str, payload: object = None, **how: object) -> str:
        asked.append(job_type)
        return "asked"

    context.queue.enqueue_when_settled = noting  # type: ignore[method-assign]

    await jobs.keep_probes(context, settings=settings, hardware=hardware)

    assert await content_store.assets_lacking_probe_rows(10) == []
    assert asked == [jobs.KEEP_PROBES]


async def test_a_probe_canceled_while_its_file_was_read_records_nothing(
    ingested_video: Ingested,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    from sift.kernel.jobs import STOP_TO_CANCEL, JobCanceled

    asset_id = ingested_video.asset.id
    context = await context_for("probe", {"asset_id": asset_id})
    context.told_to_stop(STOP_TO_CANCEL)

    with pytest.raises(JobCanceled):
        await jobs.probe(context, settings=settings, hardware=hardware)

    asset = await content_store.get(asset_id)
    assert asset is not None and asset.probed_at is None
