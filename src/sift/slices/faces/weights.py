# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from sift.kernel.config import Settings
from sift.kernel.ml.weights import (
    Progress,
    SessionFactory,
    Weight,
    WeightError,
    WeightStore,
    digest_of,
)

__all__ = [
    "CATALOG",
    "Progress",
    "SessionFactory",
    "Weight",
    "WeightError",
    "digest_of",
    "directory",
    "fetch",
    "install_from_file",
    "installed",
    "pairing",
    "path_of",
    "store",
    "verify",
]

NAMESPACE = "faces"


CATALOG: dict[str, Weight] = {
    "accurate.detector": Weight(
        id="accurate.detector",
        role="detector",
        family="accurate",
        revision="scrfd-500m-bnkps",
        url="https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_s.zip",
        digest="395b30439ed1773f1fde53b7ffe1e9e5d13119811c89be0cfe3241305ea03604",
        size_bytes=2524817,
        archive_member="det_500m.onnx",
        archive_bytes=127607557,
        licence="Non-commercial research only",
    ),
    "accurate.recognizer": Weight(
        id="accurate.recognizer",
        role="recognizer",
        family="accurate",
        revision="w600k-r50",
        url="https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip",
        digest="c9cc033a308d5cbe0006b8f2d695f13fe716c985cc4b676ad5c0a20a497a07cc",
        size_bytes=174383860,
        archive_member="w600k_r50.onnx",
        archive_bytes=288621354,
        licence="Non-commercial research only",
        dimension=512,
        declared="0a03363833120f0a0d080112090a0208010a03088004",
        corrected="0a03363833120f0a0d080112090a0212000a03088004",
    ),
    "permissive.detector": Weight(
        id="permissive.detector",
        role="detector",
        family="permissive",
        revision="yunet-2026may",
        url=(
            "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/"
            "face_detection_yunet_2026may.onnx"
        ),
        digest="226e749f6dba5390a1b1415d8177c54d2d74328824b111cdc4a136416c6de365",
        size_bytes=229738,
        archive_member=None,
        licence="MIT",
    ),
    "permissive.recognizer": Weight(
        id="permissive.recognizer",
        role="recognizer",
        family="permissive",
        revision="arcface-resnet100-8",
        url=(
            "https://media.githubusercontent.com/media/onnx/models/main/validated/vision/"
            "body_analysis/arcface/model/arcfaceresnet100-8.onnx"
        ),
        digest="5e998cd7df2e911f9b170bb1b199af6bc9125bd1ac72f7c7fe95326d0adf00ac",
        size_bytes=261036388,
        archive_member=None,
        licence="Apache-2.0",
        dimension=512,
    ),
}


MISSPELT_RECOGNIZER = "accurate.recogniser"


def retire_misspelt(settings: Settings) -> bool:
    current = CATALOG["accurate.recognizer"]
    stale = store(settings).directory() / f"{MISSPELT_RECOGNIZER}{current.suffix}"
    if not stale.is_file():
        return False
    try:
        verify(settings, current)
    except WeightError:
        return False
    stale.unlink()  # nosemgrep: sift-no-file-removal-outside-delete-trash
    return True


def download_bytes(wanted: Iterable[Weight]) -> int:
    return sum(weight.archive_bytes or weight.size_bytes for weight in wanted)


def pairing(family: str) -> tuple[Weight, Weight]:
    try:
        return CATALOG[f"{family}.detector"], CATALOG[f"{family}.recognizer"]
    except KeyError:
        raise WeightError(f"there's no set of models called {family!r}") from None


def store(settings: Settings) -> WeightStore:
    return WeightStore(settings, NAMESPACE)


def directory(settings: Settings) -> Path:
    return store(settings).directory()


def path_of(settings: Settings, weight: Weight) -> Path:
    return store(settings).path_of(weight)


def installed(settings: Settings, weight: Weight) -> bool:
    return store(settings).installed(weight)


def verify(settings: Settings, weight: Weight) -> None:
    store(settings).verify(weight)


async def install_from_file(settings: Settings, weight: Weight, source: Path) -> None:
    await store(settings).install_from_file(weight, source)


async def fetch(
    settings: Settings,
    weight: Weight,
    *,
    session_factory: SessionFactory | None = None,
    progress: Progress | None = None,
    fresh: bool = False,
) -> None:
    await store(settings).fetch(
        weight, session_factory=session_factory, progress=progress, fresh=fresh
    )
