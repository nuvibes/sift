# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel import media
from sift.kernel import sampling as sampler
from sift.kernel.config import Settings
from sift.kernel.content import (
    ContentStore,
    DerivativeKind,
    Ingested,
)
from sift.kernel.hardware import HardwareReport
from sift.slices.media_jobs import (
    ffmpeg,
    fingerprints,
    jobs,
    sprites,
    tuning,
)
from sift.slices.media_jobs.tests.conftest import VIDEO_SECONDS
from sift.slices.media_jobs.tests.support import Context, watch_launches
from sift.testing.fixtures import LibraryRoot

pytestmark = [pytest.mark.integration]


async def test_a_sprite_holds_every_sampled_frame_in_one_sheet(
    ingested_video: Ingested,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    await jobs.probe(
        await context_for("probe", {"asset_id": ingested_video.asset.id}),
        settings=settings,
        hardware=hardware,
    )
    await jobs.sprite(
        await context_for("sprite", {"asset_id": ingested_video.asset.id}),
        settings=settings,
        hardware=hardware,
    )

    sprites = [
        d
        for d in await content_store.derivatives(ingested_video.asset.id)
        if d.kind is DerivativeKind.SPRITE
    ]
    assert len(sprites) == 1
    sheet = settings.cache_dir / sprites[0].rel_cache_path
    assert sheet.is_file()
    assert '"columns": 6' in sprites[0].params or '"columns":6' in sprites[0].params
    assert '"rows": 2' in sprites[0].params or '"rows":2' in sprites[0].params


async def test_one_unreadable_moment_does_not_lose_the_whole_strip(
    ingested_video: Ingested,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # quirk: ffmpeg with no frame to write as a JPEG refuses with a message about YUV color ranges
    await jobs.probe(
        await context_for("probe", {"asset_id": ingested_video.asset.id}),
        settings=settings,
        hardware=hardware,
    )

    real_run = media.run
    third = sampler.sprite_frames(VIDEO_SECONDS * 1000)[2]

    async def refuses_the_third(argv: list[str], **kwargs: Any) -> bytes:
        if argv.count("-i") > 1 or media.seconds(third) in argv:
            raise ffmpeg.FFmpegError(
                "ffmpeg failed: [mjpeg @ 0x0] Non full-range YUV is non-standard, "
                "set strict_std_compliance to at most unofficial to use it."
            )
        return await real_run(argv, **kwargs)

    monkeypatch.setattr(media, "run", refuses_the_third)

    await jobs.sprite(
        await context_for("sprite", {"asset_id": ingested_video.asset.id}),
        settings=settings,
        hardware=hardware,
    )

    sprites = [
        d
        for d in await content_store.derivatives(ingested_video.asset.id)
        if d.kind is DerivativeKind.SPRITE
    ]
    assert len(sprites) == 1, "one bad moment took the whole strip with it"
    assert (settings.cache_dir / sprites[0].rel_cache_path).is_file()


async def test_a_gif_gets_a_thumbnail_and_a_sprite(
    content_store: ContentStore,
    library_root: LibraryRoot,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    animation: Path,
) -> None:
    from sift.slices.media_jobs.tests.conftest import take_in

    taken = await take_in(content_store, library_root, animation, settings)
    context = await context_for("probe", {"asset_id": taken.asset.id})
    await jobs.probe(context, settings=settings, hardware=hardware)

    children = {child.type for child in await context.queue.children(context.job.id)}
    assert children == {"thumbnail", "preview", "sprite", "fingerprint_file"}

    await jobs.thumbnail(
        await context_for("thumbnail", {"asset_id": taken.asset.id}),
        settings=settings,
        hardware=hardware,
    )
    await jobs.sprite(
        await context_for("sprite", {"asset_id": taken.asset.id}),
        settings=settings,
        hardware=hardware,
    )

    derivatives = await content_store.derivatives(taken.asset.id)
    kinds = {d.kind for d in derivatives}
    assert kinds == {DerivativeKind.THUMB, DerivativeKind.SPRITE}
    sprite_row = next(d for d in derivatives if d.kind is DerivativeKind.SPRITE)
    sheet = settings.cache_dir / sprite_row.rel_cache_path
    assert sheet.is_file()
    assert sheet.stat().st_size > 0


async def test_a_file_no_frame_can_be_read_from_refuses_to_build_a_scrub_strip(
    ingested_video: Ingested,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await jobs.probe(
        await context_for("probe", {"asset_id": ingested_video.asset.id}),
        settings=settings,
        hardware=hardware,
    )
    monkeypatch.setattr(sprites, "_renumber", lambda _staging: 0)

    with pytest.raises(ffmpeg.FFmpegError, match="no frames could be read"):
        await jobs.sprite(
            await context_for("sprite", {"asset_id": ingested_video.asset.id}),
            settings=settings,
            hardware=hardware,
        )


async def test_a_still_is_not_given_a_scrub_strip(
    ingested_picture: Ingested,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    content_store: ContentStore,
) -> None:
    await jobs.probe(
        await context_for("probe", {"asset_id": ingested_picture.asset.id}),
        settings=settings,
        hardware=hardware,
    )

    await jobs.sprite(
        await context_for("sprite", {"asset_id": ingested_picture.asset.id}),
        settings=settings,
        hardware=hardware,
    )

    kinds = {one.kind for one in await content_store.derivatives(ingested_picture.asset.id)}
    assert DerivativeKind.SPRITE not in kinds


async def test_a_GIF_that_decodes_to_nothing_leaves_the_strip_to_refuse(
    animation: Path,
    tmp_path: Path,
    context_for: Context,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    staging = tmp_path / "staging"
    staging.mkdir()

    async def decodes_nothing(*_args: object, **_kwargs: object) -> bytes:
        return b""

    monkeypatch.setattr(ffmpeg, "run", decodes_nothing)
    context = await context_for("sprite", {})

    await sprites._decode_sprite_tiles(
        animation, staging, count=4, settings=settings, context=context
    )

    assert list(staging.glob("*.jpg")) == []


async def test_a_scrub_strip_is_cut_from_one_process(
    ingested_video: Ingested,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await jobs.probe(
        await context_for("probe", {"asset_id": ingested_video.asset.id}),
        settings=settings,
        hardware=hardware,
    )
    launches = watch_launches(monkeypatch)

    await jobs.sprite(
        await context_for("sprite", {"asset_id": ingested_video.asset.id}),
        settings=settings,
        hardware=hardware,
    )

    tiles = [argv for argv in launches if "-q:v" in argv and "tile=" not in " ".join(argv)]
    assert len(tiles) == 1
    assert tiles[0].count("-i") == len(sampler.sprite_frames(VIDEO_SECONDS * 1000))


def test_a_gap_in_the_tiles_is_filled_rather_than_closed_up(tmp_path: Path) -> None:
    for position, body in ((0, b"first"), (3, b"fourth")):
        (tmp_path / f"{position:04d}.jpg").write_bytes(body)

    sprites._fill_gaps(tmp_path, 5)

    present = sorted(one.name for one in tmp_path.glob("*.jpg"))
    assert present == ["0000.jpg", "0001.jpg", "0002.jpg", "0003.jpg", "0004.jpg"]
    assert (tmp_path / "0001.jpg").read_bytes() == b"first"
    assert (tmp_path / "0002.jpg").read_bytes() == b"fourth"
    assert (tmp_path / "0004.jpg").read_bytes() == b"fourth"


def test_no_tiles_at_all_are_left_alone(tmp_path: Path) -> None:
    sprites._fill_gaps(tmp_path, 5)

    assert list(tmp_path.glob("*.jpg")) == []


async def test_the_sheet_is_tiled_on_the_grid_the_row_records(
    ingested_video: Ingested,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await jobs.probe(
        await context_for("probe", {"asset_id": ingested_video.asset.id}),
        settings=settings,
        hardware=hardware,
    )
    real_run = media.run

    async def only_the_first(argv: list[str], **kwargs: Any) -> bytes:
        if argv.count("-i") > 1 or "-ss" in argv:
            raise ffmpeg.FFmpegError("ffmpeg failed: there is no frame at that moment")
        return await real_run(argv, **kwargs)

    monkeypatch.setattr(media, "run", only_the_first)

    await jobs.sprite(
        await context_for("sprite", {"asset_id": ingested_video.asset.id}),
        settings=settings,
        hardware=hardware,
    )

    sprites = [
        one
        for one in await content_store.derivatives(ingested_video.asset.id)
        if one.kind is DerivativeKind.SPRITE
    ]
    assert len(sprites) == 1
    columns, rows = ffmpeg.sprite_grid(len(sampler.sprite_frames(VIDEO_SECONDS * 1000)))
    sheet = ffmpeg.parse_probe(
        await ffmpeg.run_json(
            ffmpeg.probe_args(settings.cache_dir / sprites[0].rel_cache_path, settings=settings)
        )
    )
    assert sheet.width == columns * tuning.SPRITE_TILE_WIDTH, "the sheet is not the stored grid"
    assert rows > 1, "the fixture stopped being able to show this"


def _cells(sheet: Path, count: int) -> list[Any]:
    columns, rows = ffmpeg.sprite_grid(count)
    with Image.open(sheet) as drawn:
        pixels = np.asarray(drawn.convert("RGB"), dtype=np.int16)
    height, width = pixels.shape[0] // rows, pixels.shape[1] // columns
    return [
        pixels[row * height : (row + 1) * height, column * width : (column + 1) * width]
        for row, column in (divmod(position, columns) for position in range(count))
    ]


async def test_every_moment_after_an_unreadable_one_still_shows_its_own_picture(
    ingested_video: Ingested,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asset_id = ingested_video.asset.id
    moments = sampler.sprite_frames(VIDEO_SECONDS * 1000)

    async def strip() -> list[Any]:
        await jobs.sprite(
            await context_for("sprite", {"asset_id": asset_id}),
            settings=settings,
            hardware=hardware,
        )
        [row] = [
            one
            for one in await content_store.derivatives(asset_id)
            if one.kind is DerivativeKind.SPRITE
        ]
        return _cells(settings.cache_dir / row.rel_cache_path, len(moments))

    await jobs.probe(
        await context_for("probe", {"asset_id": asset_id}), settings=settings, hardware=hardware
    )
    whole = await strip()
    real_run = media.run

    async def refuses_the_third(argv: list[str], **kwargs: Any) -> bytes:
        if argv.count("-i") > 1 or media.seconds(moments[2]) in argv:
            raise ffmpeg.FFmpegError("ffmpeg failed: there is no frame at that moment")
        return await real_run(argv, **kwargs)

    monkeypatch.setattr(media, "run", refuses_the_third)
    gapped = await strip()

    shown = [
        min(range(len(whole)), key=lambda at: float(np.abs(cell - whole[at]).mean()))
        for cell in gapped
    ]
    assert shown == [0, 1, 1, *range(3, len(moments))]


async def test_a_short_video_gives_its_strip_and_fingerprints_from_one_decode(
    ingested_video: Ingested,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sift.kernel import subprocess as kernel_subprocess

    asset_id = ingested_video.asset.id
    await jobs.probe(
        await context_for("probe", {"asset_id": asset_id}), settings=settings, hardware=hardware
    )
    source = await media.resolve_decodable(content_store, asset_id, settings=settings)
    probed = await fingerprints.probed_of(content_store, source, settings=settings)
    frame, whole = await fingerprints._fingerprint(source, probed, settings=settings)
    scene = await fingerprints._video_phash(source, probed, settings=settings)

    async def measured(_path: Path) -> media.ReadRates:
        return media.ReadRates(decode_fps=600.0, seek_seconds=0.04)

    started: list[list[str]] = []
    real_run, real_capture = kernel_subprocess.run, kernel_subprocess.capture

    async def counted_run(argv: list[str], **kwargs: Any) -> Any:
        started.append(argv)
        return await real_run(argv, **kwargs)

    async def counted_capture(argv: list[str], **kwargs: Any) -> Any:
        started.append(argv)
        return await real_capture(argv, **kwargs)

    monkeypatch.setattr(kernel_subprocess, "run", counted_run)
    monkeypatch.setattr(kernel_subprocess, "capture", counted_capture)
    await jobs.sprite(
        await context_for("sprite", {"asset_id": asset_id}),
        settings=settings,
        hardware=hardware,
        read_rates=measured,
    )

    assert len(started) == 2, started
    assert await content_store.lacking_derivative(DerivativeKind.SPRITE, [asset_id]) == set()
    asset = await content_store.get(asset_id)
    assert asset is not None
    assert (asset.phash, asset.videohash, asset.video_phash) == (frame, whole, scene)
    assert asset.oshash
    started.clear()
    await jobs.fingerprint_arrival(
        await context_for(jobs.FINGERPRINT_FILE, {"asset_id": asset_id}), settings=settings
    )
    assert started == []


async def test_an_unmeasured_machine_seeks_the_strip_and_leaves_the_fingerprints(
    ingested_video: Ingested,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    asset_id = ingested_video.asset.id
    await jobs.probe(
        await context_for("probe", {"asset_id": asset_id}), settings=settings, hardware=hardware
    )

    async def never(_path: Path) -> None:
        return None

    await jobs.sprite(
        await context_for("sprite", {"asset_id": asset_id}),
        settings=settings,
        hardware=hardware,
        read_rates=never,
    )
    asset = await content_store.get(asset_id)
    assert asset is not None and asset.phash is None


@pytest.mark.parametrize(
    "way", ["seeking_is_quicker", "unplanned", "decode_refused", "fingerprints_refused"]
)
async def test_a_single_decode_that_cannot_serve_the_fingerprints_still_gives_the_strip(
    way: str,
    ingested_video: Ingested,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asset_id = ingested_video.asset.id
    await jobs.probe(
        await context_for("probe", {"asset_id": asset_id}), settings=settings, hardware=hardware
    )
    decode_fps = 0.001 if way == "seeking_is_quicker" else 600.0

    async def measured(_path: Path) -> media.ReadRates:
        return media.ReadRates(decode_fps=decode_fps, seek_seconds=0.04)

    def unplanned(_probed: Any) -> list[media.FrameRequest]:
        raise ValueError("no moment to read")

    async def refused(*_args: Any, **_kwargs: Any) -> Any:
        raise ffmpeg.FFmpegError("the tool refused the file")

    async def unrecorded(*_args: Any, **_kwargs: Any) -> Any:
        raise OSError("the fingerprint could not be written")

    if way == "unplanned":
        monkeypatch.setattr(fingerprints, "fingerprint_requests", unplanned)
    elif way == "decode_refused":
        monkeypatch.setattr(media, "decode_once", refused)
    elif way == "fingerprints_refused":
        monkeypatch.setattr(fingerprints, "fingerprint_one", unrecorded)
    await jobs.sprite(
        await context_for("sprite", {"asset_id": asset_id}),
        settings=settings,
        hardware=hardware,
        read_rates=measured,
    )

    assert await content_store.lacking_derivative(DerivativeKind.SPRITE, [asset_id]) == set()
    asset = await content_store.get(asset_id)
    assert asset is not None and asset.phash is None
