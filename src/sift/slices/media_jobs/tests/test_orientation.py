# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import struct
import subprocess
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest

from sift.kernel.config import Settings
from sift.kernel.content import ContentStore
from sift.kernel.hardware import HardwareReport
from sift.kernel.jobs import JobContext
from sift.slices.media_jobs import jobs
from sift.slices.media_jobs.tests.conftest import draw, take_in
from sift.testing.fixtures import LibraryRoot

pytestmark = [pytest.mark.integration]

Context = Callable[[str, dict[str, object]], Awaitable[JobContext]]

_HALVES = "color=c=white:s=64x16[top];color=c=black:s=64x16[bottom];[top][bottom]vstack"


def _noted(path: Path, orientation: int) -> Path:
    entry = struct.pack(">HHIHH", 0x0112, 3, 1, orientation, 0)
    tiff = b"MM\x00*" + struct.pack(">I", 8) + struct.pack(">H", 1) + entry + struct.pack(">I", 0)
    body = b"Exif\x00\x00" + tiff
    data = path.read_bytes()
    assert data[:2] == b"\xff\xd8", "not a JPEG"
    path.write_bytes(data[:2] + b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body + data[2:])
    return path


def _grey(path: Path, width: int, height: int) -> list[list[int]]:
    result = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path),
         "-f", "rawvideo", "-pix_fmt", "gray", "pipe:1"],
        capture_output=True,
        check=True,
    )  # fmt: skip
    pixels = result.stdout
    assert len(pixels) == width * height, "the tile is not the size that was recorded"
    return [list(pixels[row * width : (row + 1) * width]) for row in range(height)]


def _white_side(rows: list[list[int]]) -> str:
    height, width = len(rows), len(rows[0])

    def mean(cells: list[int]) -> float:
        return sum(cells) / len(cells)

    sides = {
        "top": mean([v for row in rows[: height // 4] for v in row]),
        "bottom": mean([v for row in rows[-(height // 4) :] for v in row]),
        "left": mean([v for row in rows for v in row[: width // 4]]),
        "right": mean([v for row in rows for v in row[-(width // 4) :]]),
    }
    return max(sides, key=lambda side: sides[side])


@pytest.mark.parametrize(
    ("orientation", "size", "white"),
    [
        (1, (64, 32), "top"),
        (3, (64, 32), "bottom"),
        (6, (32, 64), "right"),
        (8, (32, 64), "left"),
    ],
)
async def test_the_size_and_the_tile_follow_the_note(
    orientation: int,
    size: tuple[int, int],
    white: str,
    content_store: ContentStore,
    library_root: LibraryRoot,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    photo = _noted(draw(library_root.path / "photo.jpg", _HALVES), orientation)
    ingested = await take_in(content_store, library_root, photo, settings)
    asset_id = ingested.asset.id

    await jobs.probe(
        await context_for("probe", {"asset_id": asset_id}), settings=settings, hardware=hardware
    )
    asset = await content_store.get(asset_id)
    assert asset is not None
    assert (asset.width, asset.height) == size

    await jobs.thumbnail(
        await context_for("thumbnail", {"asset_id": asset_id}), settings=settings, hardware=hardware
    )
    (made,) = await content_store.derivatives(asset_id)
    tile = _grey(settings.cache_dir / made.rel_cache_path, *size)
    assert _white_side(tile) == white


async def test_the_catch_up_turns_a_size_read_before_the_turn_was(
    content_store: ContentStore,
    library_root: LibraryRoot,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    photo = _noted(draw(library_root.path / "photo.jpg", _HALVES), 6)
    ingested = await take_in(content_store, library_root, photo, settings)
    await content_store.record_probe(ingested.asset.id, width=64, height=32)

    await jobs.keep_probes(
        await context_for("keep_probes", {}), settings=settings, hardware=hardware
    )

    asset = await content_store.get(ingested.asset.id)
    assert asset is not None
    assert (asset.width, asset.height) == (32, 64)


async def test_a_photograph_two_notes_turn_differently_is_drawn_as_a_browser_draws_it(
    content_store: ContentStore,
    library_root: LibraryRoot,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    photo = _noted(_noted(draw(library_root.path / "photo.jpg", _HALVES), 1), 6)
    ingested = await take_in(content_store, library_root, photo, settings)
    asset_id = ingested.asset.id

    await jobs.probe(
        await context_for("probe", {"asset_id": asset_id}), settings=settings, hardware=hardware
    )
    asset = await content_store.get(asset_id)
    assert asset is not None
    assert (asset.width, asset.height) == (32, 64)

    await jobs.thumbnail(
        await context_for("thumbnail", {"asset_id": asset_id}), settings=settings, hardware=hardware
    )
    (tile,) = [one for one in await content_store.derivatives(asset_id) if one.kind == "thumb"]
    assert _white_side(_grey(settings.cache_dir / tile.rel_cache_path, 32, 64)) == "right"


async def test_the_catch_up_reads_again_only_a_photograph_drawn_the_other_way(
    content_store: ContentStore,
    library_root: LibraryRoot,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    apart = _noted(_noted(draw(library_root.path / "apart.jpg", _HALVES), 1), 6)
    same = _noted(draw(library_root.path / "same.jpg", _HALVES), 6)
    ids = []
    for photo in (apart, same):
        ingested = await take_in(content_store, library_root, photo, settings)
        await jobs.probe(
            await context_for("probe", {"asset_id": ingested.asset.id}),
            settings=settings,
            hardware=hardware,
        )
        ids.append(ingested.asset.id)
    for asset_id in ids:
        await content_store.record_probe(asset_id, width=64, height=32)
    await content_store._db.execute("UPDATE asset_probes SET probe_version = 2")
    await content_store._db.execute("DELETE FROM jobs WHERE type = ?", (jobs.THUMBNAIL,))

    context = await context_for("keep_probes", {})
    await jobs.keep_probes(context, settings=settings, hardware=hardware)

    turned = await content_store.get(ids[0])
    untouched = await content_store.get(ids[1])
    assert turned is not None and untouched is not None
    assert (turned.width, turned.height) == (32, 64)
    assert (untouched.width, untouched.height) == (64, 32)
    assert await context.queue.is_live(jobs.THUMBNAIL, {"asset_id": ids[0]})
    assert not await context.queue.is_live(jobs.THUMBNAIL, {"asset_id": ids[1]})
    assert not await content_store.assets_lacking_probe_rows(10)
