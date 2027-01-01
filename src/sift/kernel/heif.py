# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import tempfile
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from sift.kernel import lanes, subprocess
from sift.kernel.config import Settings
from sift.kernel.content import Asset, ContentStore, DerivativeKind
from sift.kernel.log import get_logger
from sift.kernel.long_paths import real_path, system_path, tool_path

log = get_logger(__name__)

HEIF_MIMES = frozenset({"image/heic", "image/avif"})

BROWSER_MAY_NOT_DRAW = frozenset({"image/heic"})

COPY_EXTENSION = "jpg"
COPY_QUALITY = 90

DECODE_TIMEOUT_SECONDS = 120

_DECODE = """
import json, sys
import pillow_heif
from PIL import Image, ImageOps
pillow_heif.register_heif_opener()
source, destination, quality = sys.argv[1], sys.argv[2], int(sys.argv[3])
with Image.open(source, formats=["HEIF", "AVIF"]) as opened:
    opened.load()
    profile = opened.info.get("icc_profile")
    upright = ImageOps.exif_transpose(opened)
    if upright.mode != "RGB":
        upright = upright.convert("RGB")
    extra = {"icc_profile": profile} if profile else {}
    upright.save(destination, "JPEG", quality=quality, **extra)
    print(json.dumps({"width": upright.width, "height": upright.height}))
"""


class HeifError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Decoded:
    path: Path
    width: int
    height: int


def is_heif_still(asset: Asset) -> bool:
    return asset.media_type == "image" and (asset.mime or "") in HEIF_MIMES


def decode_args(source: Path, destination: Path) -> list[str]:
    return [
        sys.executable,
        "-I",
        "-B",
        "-c",
        _DECODE,
        tool_path(real_path(source)),
        tool_path(real_path(destination)),
        str(COPY_QUALITY),
    ]


async def decode(source: Path, destination: Path) -> Decoded:
    argv = await lanes.ask(source, partial(decode_args, source, destination))
    try:
        result = await subprocess.run(
            argv,
            time_limit=DECODE_TIMEOUT_SECONDS,
            priority=subprocess.Priority.BACKGROUND,
            confined=True,
            writes=[Path(argv[-2])],
        )
    except subprocess.SubprocessError as error:
        raise HeifError(str(error)) from error
    if result.returncode != 0:
        said = result.stderr.decode("utf-8", "replace").strip().splitlines()
        raise HeifError(f"the picture couldn't be decoded: {said[-1] if said else 'no detail'}")
    try:
        size = json.loads(result.stdout.decode("utf-8", "replace").strip().splitlines()[-1])
        return Decoded(path=destination, width=int(size["width"]), height=int(size["height"]))
    except (IndexError, KeyError, TypeError, ValueError) as error:
        raise HeifError("the decoder finished without saying what it wrote") from error


async def readable_copy(
    store: ContentStore, asset: Asset, original: Path, *, settings: Settings
) -> Path:
    for existing in await store.derivatives(asset.id):
        if existing.kind is DerivativeKind.RENDITION:
            if (on_disk := await store.derivative_at(existing.rel_cache_path)) is not None:
                return on_disk
            break

    with tempfile.TemporaryDirectory(prefix="sift-heif-") as workspace:
        async with lanes.reading(original):
            built = await decode(original, Path(workspace) / f"whole.{COPY_EXTENSION}")
        size = await asyncio.to_thread(lambda: os.stat(system_path(built.path)).st_size)
        derivative = await store.add_derivative(
            asset.id, DerivativeKind.RENDITION, extension=COPY_EXTENSION, size_bytes=size
        )
        destination = settings.cache_dir / derivative.rel_cache_path
        await asyncio.to_thread(_place, built.path, destination)

    log.info("heif.readable_copy", asset_id=asset.id, width=built.width, height=built.height)
    return destination


def _place(built: Path, destination: Path) -> None:
    os.makedirs(system_path(destination.parent), exist_ok=True)
    shutil.move(  # nosemgrep: sift-no-file-removal-outside-delete-trash
        system_path(built), system_path(destination)
    )
