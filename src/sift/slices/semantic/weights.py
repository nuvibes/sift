# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.config import Settings
from sift.kernel.ml.weights import Weight, WeightError, WeightStore
from sift.kernel.threads import waits_on_storage

__all__ = [
    "CATALOG",
    "COMPACT",
    "NAMESPACE",
    "SETS",
    "STANDARD",
    "Weight",
    "WeightError",
    "download_bytes",
    "revision_of",
    "store",
    "working_set",
]

NAMESPACE = "semantic"

_BASE = (
    "https://huggingface.co/onnx-community/siglip2-base-patch16-224-ONNX/resolve/"
    "dedd1e35000301332db9d8d769b3c0f9d5af72ad"
)

STANDARD = "standard"

_REVISION = "siglip2-base-patch16-224"

WORDS_LENGTH = 64
_PICTURE_SIZES = ("batch_size=1", "num_channels=3", "height=224", "width=224")
_WORD_SIZES = ("batch_size=1", f"sequence_length={WORDS_LENGTH}")

_VOCABULARY = Weight(
    id="vocabulary",
    role="vocabulary",
    family="shared",
    revision="siglip2-base-patch16-224",
    url=f"{_BASE}/tokenizer.model",
    digest="83e9cb746b1847bab2a6295b8024404ad6593b60968740ae3a7cccb53386d678",
    size_bytes=4241003,
    archive_member=None,
    licence="Apache-2.0",
    suffix=".model",
)

CATALOG: dict[str, Weight] = {
    "vocabulary": _VOCABULARY,
    "standard.pictures": Weight(
        id="standard.pictures",
        role="picture reader",
        family=STANDARD,
        revision=_REVISION,
        url=f"{_BASE}/onnx/vision_model_fp16.onnx",
        digest="733f732c19c2967e5797713f3bfce06353f35463304ba016ae4bc61f696cfe07",
        size_bytes=186039516,
        archive_member=None,
        licence="Apache-2.0",
        dimension=768,
        fixed_sizes=_PICTURE_SIZES,
    ),
    "standard.words": Weight(
        id="standard.words",
        role="word reader",
        family=STANDARD,
        revision=_REVISION,
        url=f"{_BASE}/onnx/text_model_fp16.onnx",
        digest="64cf06627e080c9dec01aaff881ac804184d2f6721a57c3c6af3fb0330f850be",
        size_bytes=564862230,
        archive_member=None,
        licence="Apache-2.0",
        dimension=768,
        fixed_sizes=_WORD_SIZES,
    ),
    "compact.pictures": Weight(
        id="compact.pictures",
        role="picture reader",
        family="compact",
        revision="siglip2-base-patch16-224-quantized",
        url=f"{_BASE}/onnx/vision_model_quantized.onnx",
        digest="b4bbf7e25fdeca342a1b72d77fb5fdba324d3065a3d1a2f6d0782e5a1c1652bb",
        size_bytes=94553333,
        archive_member=None,
        licence="Apache-2.0",
        dimension=768,
        fixed_sizes=_PICTURE_SIZES,
    ),
    "compact.words": Weight(
        id="compact.words",
        role="word reader",
        family="compact",
        revision="siglip2-base-patch16-224-quantized",
        url=f"{_BASE}/onnx/text_model_quantized.onnx",
        digest="a5c20b92a1217d4001c0f499e48e57c7f1f95eec59510dea87d62953b4008833",
        size_bytes=283438275,
        archive_member=None,
        licence="Apache-2.0",
        dimension=768,
        fixed_sizes=_WORD_SIZES,
    ),
    "full.pictures": Weight(
        id="full.pictures",
        role="picture reader",
        family="full",
        revision="siglip2-base-patch16-224",
        url=f"{_BASE}/onnx/vision_model.onnx",
        digest="2bc84d1b801ca6796f8a050445eb251a3c4c87a3231803342834250e6131856b",
        size_bytes=371807752,
        archive_member=None,
        licence="Apache-2.0",
        dimension=768,
        fixed_sizes=_PICTURE_SIZES,
    ),
    "full.words": Weight(
        id="full.words",
        role="word reader",
        family="full",
        revision="siglip2-base-patch16-224",
        url=f"{_BASE}/onnx/text_model.onnx",
        digest="e06ed429969c27fcf5ab8771e69949be340fe10e004c9eea9e2735d8d06ed1bc",
        size_bytes=1129469657,
        archive_member=None,
        licence="Apache-2.0",
        dimension=768,
        fixed_sizes=_WORD_SIZES,
    ),
}

COMPACT = "compact"

SETS = (STANDARD, COMPACT, "full")

FOUND_FIRST = {COMPACT: 83.6, STANDARD: 91.4}


def revision_of(family: str) -> str:
    return working_set(family)[0].revision


@waits_on_storage
def download_bytes(family: str, settings: Settings) -> int:
    held = store(settings)
    return sum(one.size_bytes for one in working_set(family) if not held.installed(one))


def working_set(family: str) -> tuple[Weight, Weight, Weight]:
    try:
        return CATALOG[f"{family}.pictures"], CATALOG[f"{family}.words"], _VOCABULARY
    except KeyError:
        raise WeightError(f"there's no set of models called {family!r}") from None


def store(settings: Settings) -> WeightStore:
    return WeightStore(settings, NAMESPACE)
