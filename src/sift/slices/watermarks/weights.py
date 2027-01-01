# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.config import Settings
from sift.kernel.ml.weights import Weight, WeightError, WeightStore

__all__ = [
    "CATALOG",
    "NAMESPACE",
    "REVISION",
    "Weight",
    "WeightError",
    "download_bytes",
    "store",
    "working_set",
]

NAMESPACE = "watermarks"

REVISION = "pp-ocrv4-mobile-en"

_BASE = "https://huggingface.co"

_FINDER_AT = "5cd2cac1bd4243c43ea2e3742b1b4bbef0a28aed"
_READER_AT = "08c153163242809c0668c72ecb50d1652874011c"

CATALOG: dict[str, Weight] = {
    "finder": Weight(
        id="finder",
        role="text finder",
        family="mobile",
        revision=REVISION,
        url=f"{_BASE}/tobiichioriguchi/PP-OCRv4_mobile_det_onnx/resolve/{_FINDER_AT}/inference.onnx",
        digest="d7815a6fad714407a52965555fd2f608e2430df01bff2296bcf0dea1fbf2641b",
        size_bytes=4767934,
        archive_member=None,
        licence="Apache-2.0",
        fixed_sizes=("DynamicDimension.0=1",),
    ),
    "reader": Weight(
        id="reader",
        role="text reader",
        family="mobile",
        revision=REVISION,
        url=f"{_BASE}/tobiichioriguchi/en_PP-OCRv4_mobile_rec_onnx/resolve/{_READER_AT}/inference.onnx",
        digest="34b4b0b2eb7466076575eab5bb5ebb66db3387cd589063ec208c402e74324f58",
        size_bytes=7685668,
        archive_member=None,
        licence="Apache-2.0",
    ),
}


def download_bytes() -> int:
    return sum(weight.size_bytes for weight in CATALOG.values())


def working_set() -> tuple[Weight, Weight]:
    try:
        return CATALOG["finder"], CATALOG["reader"]
    except KeyError:  # pragma: no cover
        raise WeightError("the watermark models aren't declared") from None


def store(settings: Settings) -> WeightStore:
    return WeightStore(settings, NAMESPACE)
