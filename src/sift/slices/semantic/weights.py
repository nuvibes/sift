# SPDX-License-Identifier: AGPL-3.0-or-later
"""The model sets that describe pictures and words, fetched by the user and never shipped."""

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

#: Its own corner, so deleting these models cannot reach another feature's.
NAMESPACE = "semantic"

#: Every file is pinned by digest, so a moved repository fails loudly; and the address names a
#: commit, so a file replaced upstream does not break every new download.
_BASE = (
    "https://huggingface.co/onnx-community/siglip2-base-patch16-224-ONNX/resolve/"
    "dedd1e35000301332db9d8d769b3c0f9d5af72ad"
)

#: The one set every device runs: the model in half precision.
STANDARD = "standard"

#: What a file's numbers were made by. The half-precision files agree with the full-precision
#: ones to a cosine of 0.9999 on real pictures, so they write under the same revision, and a
#: library described by `full` goes on as it is.
_REVISION = "siglip2-base-patch16-224"

#: What Sift always feeds the picture reader (a 224-pixel frame) and the word reader (one
#: sentence of 64 symbols), fixed for DirectML (`Weight.fixed_sizes`).
WORDS_LENGTH = 64
_PICTURE_SIZES = ("batch_size=1", "num_channels=3", "height=224", "width=224")
_WORD_SIZES = ("batch_size=1", f"sequence_length={WORDS_LENGTH}")

#: Both sets read the same vocabulary, fetched once and verified like everything else.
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
    # The two sets before it, kept so a library still described by one goes on searching until
    # a person has it described again, and so their files can be recognised and removed.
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

#: The int8 set made for processors. On 400 real pictures its numbers fell as far as a cosine of
#: 0.576 from the full model's; it found the known match first 83.6% of the time against 91.4%
#: for both `full` and `standard`, and shared 37% of the same first ten.
COMPACT = "compact"

#: The sets there have been.
SETS = (STANDARD, COMPACT, "full")

#: What a library on `compact` gains by describing its files again with `standard`, in figures:
#: how often each found the known match first, in percent, on the same pictures and words.
FOUND_FIRST = {COMPACT: 83.6, STANDARD: 91.4}


def revision_of(family: str) -> str:
    """What one set's numbers are written under."""
    return working_set(family)[0].revision


@waits_on_storage
def download_bytes(family: str, settings: Settings) -> int:
    """What fetching the files of one set not on this device yet would download."""
    held = store(settings)
    return sum(one.size_bytes for one in working_set(family) if not held.installed(one))


def working_set(family: str) -> tuple[Weight, Weight, Weight]:
    """The picture reader, the word reader and the vocabulary of one set, in that order."""
    try:
        return CATALOG[f"{family}.pictures"], CATALOG[f"{family}.words"], _VOCABULARY
    except KeyError:
        raise WeightError(f"there's no set of models called {family!r}") from None


def store(settings: Settings) -> WeightStore:
    """This feature's model files, and everything done to them."""
    return WeightStore(settings, NAMESPACE)
