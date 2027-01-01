# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from structlog.testing import capture_logs

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel import sampling as sampler
from sift.kernel.config import Settings
from sift.kernel.content import (
    ContentStore,
    DerivativeKind,
    Ingested,
    perceptual,
)
from sift.kernel.db import Database
from sift.kernel.hardware import HardwareReport
from sift.kernel.jobs import (
    JobQueue,
    registry,
    worker_pool,
)
from sift.kernel.media import Accelerator
from sift.slices import performance
from sift.slices.media_jobs import (
    ffmpeg,
    jobs,
    previews,
    tuning,
)
from sift.slices.media_jobs.tests.conftest import draw, take_in
from sift.slices.media_jobs.tests.support import Context
from sift.testing.fixtures import LibraryRoot
from sift.wiring import imports as wiring_imports

pytestmark = [pytest.mark.integration]


async def test_a_preview_is_small_enough_to_have_arrived_and_starts_at_the_first_frame(
    ingested_video: Ingested,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    video: Path,
) -> None:
    await jobs.preview(
        await context_for("preview", {"asset_id": ingested_video.asset.id}),
        settings=settings,
        hardware=hardware,
    )

    derivatives = await content_store.derivatives(ingested_video.asset.id)
    assert [d.kind for d in derivatives] == [DerivativeKind.PREVIEW]
    clip = settings.cache_dir / derivatives[0].rel_cache_path
    assert clip.is_file()

    seconds_of_clip = sampler.preview_shape(sampler.DEFAULT_PREVIEW_SHAPE).total_seconds
    size = clip.stat().st_size
    floor = tuning.PREVIEW_MIN_BYTES_PER_SECOND * seconds_of_clip
    ceiling = tuning.PREVIEW_MAX_BYTES_PER_SECOND * seconds_of_clip + tuning.PREVIEW_OVERHEAD_BYTES
    assert floor <= size <= ceiling, (
        f"a {size} byte preview is outside the band that makes it feel instant"
    )

    from sift.kernel.tests.test_perceptual import grey_square

    apart = perceptual.distance(phash_of(grey_square(video)), phash_of(grey_square(clip)))
    assert apart is not None
    assert apart <= 12, f"the preview opens on a different frame than the tile does ({apart} bits)"


def phash_of(frame: bytes) -> str:
    return perceptual.phash(frame)


async def test_a_still_gets_no_preview_file(
    ingested_picture: Ingested,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    await jobs.preview(
        await context_for("preview", {"asset_id": ingested_picture.asset.id}),
        settings=settings,
        hardware=hardware,
    )
    assert await content_store.derivatives(ingested_picture.asset.id) == []


async def test_a_gif_previews_as_a_clip_a_browser_can_play(
    content_store: ContentStore,
    library_root: LibraryRoot,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    animation: Path,
) -> None:
    from sift.slices.media_jobs.tests.conftest import take_in

    taken = await take_in(content_store, library_root, animation, settings)
    await jobs.probe(
        await context_for("probe", {"asset_id": taken.asset.id}),
        settings=settings,
        hardware=hardware,
    )

    await jobs.preview(
        await context_for("preview", {"asset_id": taken.asset.id}),
        settings=settings,
        hardware=hardware,
    )

    derivatives = await content_store.derivatives(taken.asset.id)
    previews = [d for d in derivatives if d.kind is DerivativeKind.PREVIEW]
    assert len(previews) == 1
    clip = settings.cache_dir / previews[0].rel_cache_path
    assert clip.is_file()
    assert clip.stat().st_size <= tuning.PREVIEW_MAX_BYTES_PER_SECOND * 10
    assert clip.suffix == ".mp4"


async def test_an_animated_avif_previews_its_frames_not_its_still_cover(
    content_store: ContentStore,
    library_root: LibraryRoot,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    animation = draw(library_root.path / "moving.avif", "testsrc2=size=64x64:rate=10", 2)
    taken = await take_in(content_store, library_root, animation, settings)
    assert taken.asset.media_type == "gif"
    await jobs.probe(
        await context_for("probe", {"asset_id": taken.asset.id}),
        settings=settings,
        hardware=hardware,
    )

    await jobs.preview(
        await context_for("preview", {"asset_id": taken.asset.id}),
        settings=settings,
        hardware=hardware,
    )

    previews = [
        d
        for d in await content_store.derivatives(taken.asset.id)
        if d.kind is DerivativeKind.PREVIEW
    ]
    assert len(previews) == 1
    clip = settings.cache_dir / previews[0].rel_cache_path
    made = ffmpeg.parse_probe(await ffmpeg.run_json(ffmpeg.probe_args(clip, settings=settings)))
    assert made.duration_ms is not None and made.duration_ms >= 1_800, (
        f"a {made.duration_ms} ms clip of a two-second animation was cut from its still cover"
    )


def _accelerator(*encoders: str, cuda: bool = False) -> Accelerator:
    return Accelerator(
        HardwareReport(
            cpu_count=4,
            total_ram_bytes=8 << 30,
            worker_concurrency=2,
            cuda=cuda,
            rocm=False,
            transcode_encoders=encoders,
            warnings=(),
        )
    )


async def test_a_hardware_encoder_that_fails_falls_back_to_the_processor(
    video: Path,
    tmp_path: Path,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ffmpeg, "render_node", lambda: "/dev/dri/renderD128")
    calls: list[list[str]] = []

    async def render(argv: list[str], _destination: Path, **_: object) -> None:
        calls.append(argv)
        if len(calls) == 1:
            raise ffmpeg.FFmpegError("no such device")

    monkeypatch.setattr(previews, "_render", render)

    await previews._encode_preview(
        video,
        tmp_path / "preview.mp4",
        pieces=(sampler.Piece(0, 2000),),
        accelerator=_accelerator("h264_vaapi"),
        settings=settings,
    )

    assert len(calls) == 2, "it did not try again after the hardware encoder refused"
    assert "libx264" in calls[1], "the second attempt was not the processor's"


async def test_the_retry_drops_the_hardware_DECODER_as_well_as_the_encoder(
    video: Path,
    tmp_path: Path,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[list[str]] = []

    async def render(argv: list[str], _destination: Path, **_: object) -> None:
        calls.append(argv)
        if len(calls) == 1:
            raise ffmpeg.FFmpegError("the driver is too old")

    monkeypatch.setattr(previews, "_render", render)

    await previews._encode_preview(
        video,
        tmp_path / "preview.mp4",
        pieces=(sampler.Piece(0, 2000),),
        accelerator=_accelerator("h264_nvenc", cuda=True),
        settings=settings,
    )

    assert len(calls) == 2, "it did not try again after the hardware path refused"
    assert "-hwaccel" in calls[0], "the first attempt was not the accelerated one"
    assert "-hwaccel" not in calls[1], "the retry asked the same broken card to decode again"
    assert "libx264" in calls[1]


async def test_a_machine_that_can_only_DECODE_on_its_card_still_gets_a_retry(
    video: Path,
    tmp_path: Path,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[list[str]] = []

    async def render(argv: list[str], _destination: Path, **_: object) -> None:
        calls.append(argv)
        if len(calls) == 1:
            raise ffmpeg.FFmpegError("cuda device creation failed")

    monkeypatch.setattr(previews, "_render", render)

    await previews._encode_preview(
        video,
        tmp_path / "preview.mp4",
        pieces=(sampler.Piece(0, 2000),),
        accelerator=_accelerator(cuda=True),
        settings=settings,
    )

    assert len(calls) == 2, "the decode flags were passed with no retry behind them"
    assert "-hwaccel" not in calls[1]


async def test_a_machine_with_no_card_at_all_encodes_once_and_asks_for_nothing(
    video: Path,
    tmp_path: Path,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[list[str]] = []

    async def render(argv: list[str], _destination: Path, **_: object) -> None:
        calls.append(argv)

    monkeypatch.setattr(previews, "_render", render)

    await previews._encode_preview(
        video,
        tmp_path / "preview.mp4",
        pieces=(sampler.Piece(0, 2000),),
        accelerator=_accelerator(),
        settings=settings,
    )

    assert len(calls) == 1
    assert "-hwaccel" not in calls[0]


async def test_a_preview_that_comes_out_bigger_than_it_should_is_recorded_anyway(
    ingested_video: Ingested,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    content_store: ContentStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tuning, "PREVIEW_MAX_BYTES_PER_SECOND", 1)

    await jobs.preview(
        await context_for("preview", {"asset_id": ingested_video.asset.id}),
        settings=settings,
        hardware=hardware,
    )

    previews = [
        one
        for one in await content_store.derivatives(ingested_video.asset.id)
        if one.kind is DerivativeKind.PREVIEW
    ]
    assert len(previews) == 1


async def test_a_hardware_encode_that_works_does_not_also_encode_on_the_processor(
    video: Path,
    tmp_path: Path,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ffmpeg, "render_node", lambda: "/dev/dri/renderD128")
    calls: list[list[str]] = []

    async def render(argv: list[str], _destination: Path, **_: object) -> None:
        calls.append(argv)

    monkeypatch.setattr(previews, "_render", render)

    await previews._encode_preview(
        video,
        tmp_path / "preview.mp4",
        pieces=(sampler.Piece(0, 2000),),
        accelerator=_accelerator("h264_vaapi"),
        settings=settings,
    )

    assert len(calls) == 1
    assert "libx264" not in calls[0], "it fell back even though the hardware encode worked"


async def test_a_preview_records_the_shape_it_was_built_to(
    ingested_video: Ingested,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    await jobs.preview(
        await context_for("preview", {"asset_id": ingested_video.asset.id}),
        settings=settings,
        hardware=hardware,
        chosen_shape=_shape("brief"),
    )

    (clip,) = await content_store.derivatives(ingested_video.asset.id)
    assert json.loads(clip.params) == {"clip_ms": 6000, "cut_ms": 1500, "v": 1}


async def test_the_shape_stored_on_performance_is_the_shape_each_queued_preview_is_cut_to(
    ingested_video: Ingested,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:

    class Stored:
        def __init__(self) -> None:
            self.values: dict[str, Any] = {}

        async def get_app(self, key: str) -> Any:
            return self.values[key]

    stored = Stored()
    monkeypatch.setattr(registry, "_HANDLERS", {})
    wiring_imports._register_media(
        stored,  # type: ignore[arg-type]
        settings,
        hardware,
        stored,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        Accelerator(hardware),
    )
    queued = worker_pool.registered_handlers()[jobs.PREVIEW]

    for shape in ("brief", "full"):
        stored.values[performance.PREVIEW_SHAPE_KEY] = shape
        await queued(await context_for("preview", {"asset_id": ingested_video.asset.id}))
        (clip,) = await content_store.derivatives(ingested_video.asset.id)
        assert json.loads(clip.params) == jobs.preview_recipe(sampler.preview_shape(shape))


async def test_changing_the_shape_replaces_the_clip_rather_than_leaving_two(
    ingested_video: Ingested,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    for shape in ("full", "brief"):
        await jobs.preview(
            await context_for("preview", {"asset_id": ingested_video.asset.id}),
            settings=settings,
            hardware=hardware,
            chosen_shape=_shape(shape),
        )

    derivatives = await content_store.derivatives(ingested_video.asset.id)
    assert len(derivatives) == 1, "the clip built to the old shape was left behind"
    assert json.loads(derivatives[0].params) == jobs.preview_recipe(sampler.preview_shape("brief"))

    clips = list((settings.cache_dir / Path(derivatives[0].rel_cache_path).parent).glob("preview*"))
    assert len(clips) == 1


async def test_a_rebuild_asks_for_every_clip_built_to_another_shape(
    ingested_video: Ingested,
    content_store: ContentStore,
    context_for: Context,
    job_queue: JobQueue,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    await jobs.preview(
        await context_for("preview", {"asset_id": ingested_video.asset.id}),
        settings=settings,
        hardware=hardware,
        chosen_shape=_shape("full"),
    )

    await jobs.rebuild_previews(
        await context_for(jobs.REBUILD_PREVIEWS, {}),
        settings=settings,
        hardware=hardware,
        chosen_shape=_shape("brief"),
    )

    queued = await job_queue.list(job_type=jobs.PREVIEW)
    assert queued.total == 2, "the sweep did not ask for a fresh clip"
    assert {job.payload.get("asset_id") for job in queued.jobs} == {ingested_video.asset.id}


async def test_a_rebuild_asks_for_nothing_when_the_library_is_already_the_shape_that_is_set(
    ingested_video: Ingested,
    context_for: Context,
    job_queue: JobQueue,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    await jobs.preview(
        await context_for("preview", {"asset_id": ingested_video.asset.id}),
        settings=settings,
        hardware=hardware,
        chosen_shape=_shape("full"),
    )

    await jobs.rebuild_previews(
        await context_for(jobs.REBUILD_PREVIEWS, {}),
        settings=settings,
        hardware=hardware,
        chosen_shape=_shape("full"),
    )

    assert (await job_queue.list(job_type=jobs.PREVIEW)).total == 1


async def test_the_short_clip_warning_fires_only_when_the_clip_really_is_short(
    ingested_video: Ingested,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    video: Path,
    tmp_path: Path,
) -> None:
    whole = await _a_real_clip(ingested_video, context_for, settings, hardware)
    truncated = tmp_path / "truncated.mp4"
    await previews._encode_preview(
        video,
        truncated,
        pieces=(sampler.Piece(0, 1000),),
        accelerator=_accelerator(),
        settings=settings,
    )

    asked = (sampler.Piece(0, 12_000),)
    with capture_logs() as written:
        await previews._check_preview(
            ingested_video.asset.id,
            truncated,
            source=video,
            pieces=asked,
            size=100,
            settings=settings,
        )
        await previews._check_preview(
            ingested_video.asset.id, whole, source=video, pieces=asked, size=100, settings=settings
        )

    said = [line["event"] for line in written]
    assert said.count("media.preview_short") == 1, (
        "a clip that stopped early while the picture ran on is a fault; one that stopped where the "
        "picture stopped is the file, and warning about it is a warning nobody can act on"
    )


async def test_a_source_nothing_can_measure_leaves_the_check_asking_for_what_it_asked_for(
    tmp_path: Path, settings: Settings
) -> None:
    assert (
        await previews._picture_length_ms(tmp_path / "not-a-video.mp4", settings=settings) is None
    )


async def test_a_clips_length_is_read_from_its_header_as_ffprobe_reads_it(
    ingested_video: Ingested,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    clip = await _a_real_clip(ingested_video, context_for, settings, hardware)
    said = ffmpeg.parse_probe(await ffmpeg.run_json(ffmpeg.probe_args(clip, settings=settings)))

    assert said.duration_ms is not None
    assert abs((previews._clip_length_ms(clip) or 0) - said.duration_ms) <= 1


async def test_a_clip_nothing_can_measure_is_left_alone_rather_than_failing_the_job(
    tmp_path: Path, settings: Settings
) -> None:
    assert previews._clip_length_ms(tmp_path / "not-a-video.mp4") is None


@pytest.mark.parametrize("boxes", [b"\x00\x00\x00\x08free", b"\x00\x00\x00\x08moov"])
def test_a_clip_with_no_index_or_no_movie_header_has_no_length(
    boxes: bytes, tmp_path: Path
) -> None:
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(boxes)
    assert previews._clip_length_ms(clip) is None


async def test_a_source_whose_streams_cannot_be_read_is_clipped_from_its_first_stream(
    tmp_path: Path, settings: Settings
) -> None:
    assert await previews._moving_stream(tmp_path / "not-a-video.mp4", settings=settings) == 0


def _shape(key: str) -> jobs.ChosenShape:

    async def chosen() -> str:
        return key

    return chosen


async def _a_real_clip(
    ingested_video: Ingested,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
) -> Path:
    await jobs.preview(
        await context_for("preview", {"asset_id": ingested_video.asset.id}),
        settings=settings,
        hardware=hardware,
        chosen_shape=_shape("brief"),
    )
    return next(settings.cache_dir.rglob("preview*.mp4"))


async def test_a_superseded_clip_whose_file_has_already_gone_is_still_forgotten(
    ingested_video: Ingested,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    await jobs.preview(
        await context_for("preview", {"asset_id": ingested_video.asset.id}),
        settings=settings,
        hardware=hardware,
        chosen_shape=_shape("full"),
    )
    for clip in settings.cache_dir.rglob("preview*.mp4"):
        clip.unlink()

    await jobs.preview(
        await context_for("preview", {"asset_id": ingested_video.asset.id}),
        settings=settings,
        hardware=hardware,
        chosen_shape=_shape("brief"),
    )

    (left,) = await content_store.derivatives(ingested_video.asset.id)
    assert json.loads(left.params)["clip_ms"] == 6000


async def test_a_clip_of_half_a_second_is_not_called_too_big_for_being_short(
    ingested_video: Ingested,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    video: Path,
) -> None:
    clip = await _a_real_clip(ingested_video, context_for, settings, hardware)
    half = (sampler.Piece(0, 500),)

    with capture_logs() as written:
        await previews._check_preview(
            ingested_video.asset.id,
            clip,
            source=video,
            pieces=half,
            size=120_000,
            settings=settings,
        )
        await previews._check_preview(
            ingested_video.asset.id,
            clip,
            source=video,
            pieces=half,
            size=5_000_000,
            settings=settings,
        )

    said = [line["event"] for line in written]
    assert said.count("media.preview_oversized") == 1, (
        "a short clip is not too big for being short, and a huge one is still too big"
    )


class _Stop(Exception):
    pass


async def test_a_hover_clip_is_cut_inside_the_picture_of_a_file_whose_sound_runs_on(
    ingested_video: Ingested,
    settings: Settings,
    hardware: HardwareReport,
    temp_db: Database,
    context_for: Context,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await temp_db.execute(
        "UPDATE assets SET duration_ms = 60000, video_duration_ms = 20000 WHERE id = ?",
        (ingested_video.asset.id,),
    )
    cut: list[sampler.Piece] = []

    async def encode(source: Path, destination: Path, **kwargs: Any) -> None:
        cut.extend(kwargs["pieces"])
        raise _Stop

    monkeypatch.setattr(previews, "_encode_preview", encode)
    with pytest.raises(_Stop):
        await jobs.preview(
            await context_for(jobs.PREVIEW, {"asset_id": ingested_video.asset.id}),
            settings=settings,
            hardware=hardware,
        )

    assert cut, "nothing was asked for"
    assert all(piece.start_ms + piece.length_ms <= 20_000 for piece in cut)


def test_the_hover_clip_starts_where_the_still_was_cut() -> None:
    piece = sampler.Piece
    assert jobs.from_the_still((piece(0, 3_000),), 2_000, 4_000) == (piece(1_000, 3_000),)
    montage = (piece(0, 1_000), piece(4_000, 1_000), piece(8_000, 1_000))
    assert jobs.from_the_still(montage, 4_500, 12_000) == (piece(4_500, 1_000), piece(8_000, 1_000))
    assert jobs.from_the_still(montage, 0, 12_000) == montage
