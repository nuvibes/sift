# SPDX-License-Identifier: AGPL-3.0-or-later
"""A video of pixels that are not square: its stored size and its pictures, made on real files."""

from __future__ import annotations

import subprocess
import zlib
from collections.abc import Sequence
from pathlib import Path

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel import sampling as sampler
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, DerivativeKind, Ingested, lacks_derivative
from sift.kernel.db import Database
from sift.kernel.hardware import HardwareReport
from sift.slices.media_jobs import ffmpeg, jobs
from sift.slices.media_jobs.pictures import Picture
from sift.slices.media_jobs.tests.conftest import take_in
from sift.slices.media_jobs.tests.support import Context
from sift.testing.fixtures import LibraryRoot

pytestmark = [pytest.mark.integration]

_STEP = "scale=1024:576,setsar=1,"


def _clip(path: Path, settings: Settings, ratio: str) -> Path:
    subprocess.run(
        [
            settings.ffmpeg_path, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc=size=720x576:rate=25", "-t", "2",
            "-vf", f"setsar={ratio}", "-pix_fmt", "yuv420p", str(path),
        ],
        check=True,
    )  # fmt: skip
    return path


@pytest.fixture
async def wide(
    content_store: ContentStore, library_root: LibraryRoot, settings: Settings
) -> Ingested:
    clip = _clip(library_root.path / "wide.mp4", settings, "64/45")
    return await take_in(content_store, library_root, clip, settings)


def _size(path: Path, settings: Settings) -> tuple[int, int]:
    said = subprocess.run(
        [
            settings.ffprobe_path, "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height", "-of", "csv=p=0", str(path),
        ],
        check=True,
        capture_output=True,
    ).stdout.decode()  # fmt: skip
    width, height = said.strip().split(",")[:2]
    return int(width), int(height)


async def _yes(_job: str, _asset: str | None) -> bool:
    return True


async def test_a_widescreen_clip_is_stored_and_drawn_at_the_size_it_is_shown(
    wide: Ingested,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    asset_id = wide.asset.id
    await jobs.probe(
        await context_for("probe", {"asset_id": asset_id}), settings=settings, hardware=hardware
    )
    asset = await content_store.get(asset_id)
    assert asset is not None and (asset.width, asset.height) == (1024, 576)

    for picture in jobs.PICTURES:
        await jobs.build_picture(
            await context_for(jobs.THUMBNAIL, {"asset_id": asset_id}),
            picture=picture,
            settings=settings,
            hardware=hardware,
            allowed=_yes,
        )
    made = {
        one.kind: _size(settings.cache_dir / one.rel_cache_path, settings)
        for one in await content_store.derivatives(asset_id)
    }
    assert made[DerivativeKind.THUMB] == (854, 480)
    assert made[DerivativeKind.PREVIEW] == (854, 480)
    across, down = made[DerivativeKind.SPRITE]
    columns, rows = ffmpeg.sprite_grid(len(sampler.sprite_frames(asset.duration_ms or 0)))
    assert (across // columns, down // rows) == (160, 90)


async def test_a_file_stored_squeezed_is_owed_its_pictures_once(
    wide: Ingested,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    temp_db: Database,
) -> None:
    """As an earlier version left it: the size of its pixels, every picture current."""
    asset_id = wide.asset.id
    await jobs.probe(
        await context_for("probe", {"asset_id": asset_id}), settings=settings, hardware=hardware
    )
    await temp_db.execute("UPDATE assets SET width = 720 WHERE id = ?", (asset_id,))
    for picture in jobs.PICTURES:
        await content_store.add_derivative(
            asset_id, picture.kind, extension="jpg", params={}, size_bytes=1
        )
    await content_store.add_derivative(
        asset_id, DerivativeKind.THUMB, extension="jpg", params={"at_ms": 400}, size_bytes=1
    )

    async def owed() -> list[DerivativeKind]:
        found = []
        for picture in jobs.PICTURES:
            term = lacks_derivative([picture.kind])
            assert term is not None
            among = await content_store.lacking_derivative(picture.kind, [asset_id])
            assert (await content_store.count_lacking([term])).files == len(among)
            found += [picture.kind] if among else []
        return found

    async def build(pictures: Sequence[Picture] = jobs.PICTURES) -> int:
        for picture in pictures:
            await jobs.build_picture(
                await context_for(jobs.THUMBNAIL, {"asset_id": asset_id}),
                picture=picture,
                settings=settings,
                hardware=hardware,
                allowed=_yes,
            )
        rows = await temp_db.fetch_all("SELECT 1 FROM jobs WHERE type = 'loop_thumbnail'")
        return len(rows)

    kinds = [picture.kind for picture in jobs.PICTURES]
    assert await owed() == kinds
    await build(jobs.PICTURES[:1])
    assert await owed() == kinds[1:], "the size put right settles no picture drawn before it"
    assert await build(jobs.PICTURES[1:]) == 1, "the loop's own still is asked for again"
    assert await owed() == []
    assert await content_store.stills_owed_again(asset_id) == [400]
    await jobs.loop_thumbnail(
        await context_for(jobs.LOOP_THUMBNAIL, {"asset_id": asset_id, "at_ms": 400}),
        settings=settings,
        hardware=hardware,
    )
    assert await content_store.stills_owed_again(asset_id) == []
    asset = await content_store.get(asset_id)
    assert asset is not None and (asset.width, asset.height) == (1024, 576)

    before = await temp_db.fetch_all("SELECT id, kind, created_at, size_bytes FROM derivatives")
    assert await content_store.take_shown_size(asset_id) is False
    await build()
    after = await temp_db.fetch_all("SELECT id, kind, created_at, size_bytes FROM derivatives")
    assert [tuple(row) for row in after] == [tuple(row) for row in before]
    assert await owed() == []


@pytest.mark.parametrize("body", [None, b"torn", zlib.compress(b'"sample_aspect_ratio":"64:45"')])
async def test_a_file_whose_shown_size_cannot_be_worked_out_is_never_owed(
    ingested_video: Ingested, content_store: ContentStore, temp_db: Database, body: bytes | None
) -> None:
    asset_id = ingested_video.asset.id
    await content_store.record_probe(asset_id, width=720, height=576, duration_ms=1000)
    if body is not None:
        await temp_db.execute(
            "INSERT INTO asset_probes (asset_id, probe_version, probed_at, tool, body)"
            " VALUES (?, 1, 1, 't', ?)",
            (asset_id, body),
        )
    await content_store.add_derivative(
        asset_id, DerivativeKind.THUMB, extension="jpg", params={}, size_bytes=1
    )
    assert await content_store.lacking_derivative(DerivativeKind.THUMB, [asset_id]) == set()
    assert await content_store.take_shown_size(asset_id) is False


async def test_a_new_reading_that_changes_the_size_owes_the_pictures_too(
    wide: Ingested,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    temp_db: Database,
) -> None:
    asset_id = wide.asset.id
    await temp_db.execute("UPDATE assets SET width = 720, height = 576 WHERE id = ?", (asset_id,))
    await content_store.add_derivative(
        asset_id, DerivativeKind.PREVIEW, extension="mp4", params={}, size_bytes=1
    )
    await jobs.probe(
        await context_for("probe", {"asset_id": asset_id}), settings=settings, hardware=hardware
    )
    assert await content_store.lacking_derivative(DerivativeKind.PREVIEW, [asset_id]) == {asset_id}


def test_a_thumbnail_and_a_preview_of_square_pixels_are_asked_for_as_they_always_were(
    settings: Settings, tmp_path: Path
) -> None:
    source, into = tmp_path / "in.mp4", tmp_path / "out"

    def built(square: str) -> list[list[str]]:
        return [
            ffmpeg.thumbnail_args(source, into, timestamp_ms=0, square=square, settings=settings),
            ffmpeg.still_args(
                source,
                into,
                timestamp_ms=0,
                height=480,
                quality=3,
                square=square,
                settings=settings,
            ),
        ]

    for plain, stepped in zip(built(""), built(_STEP), strict=True):
        assert "scale=-2:min(480\\,ih)" in plain
        assert [one.replace(_STEP, "") for one in stepped] == plain != stepped
