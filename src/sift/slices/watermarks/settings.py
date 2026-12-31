# SPDX-License-Identifier: AGPL-3.0-or-later
"""The watermark switches, global to the install; off by default, since it is a pass over every
file."""

from __future__ import annotations

from sift.kernel.ml.offers import Offer, register_offer
from sift.kernel.ml.runtime import (
    DEFAULT_DEVICE,
    DEFAULT_DEVICE_SINCE,
    DEVICE_DISCLOSURE,
    DEVICE_LABELS,
    DEVICE_NOTES,
    DEVICES,
    device_refusal,
)
from sift.kernel.settings_registry import register_setting
from sift.kernel.sizes import size_said
from sift.slices.watermarks.reader import FEATURE
from sift.slices.watermarks.weights import NAMESPACE, download_bytes, working_set

ENABLED_KEY = "watermarks.enabled"

#: Retired into the task's When; `ENABLED_KEY` decides whether the feature exists.
READ_ON_IMPORT_KEY = "watermarks.read_on_import"
DEVICE_KEY = "watermarks.device"

_DOWNLOAD = size_said(download_bytes())


def register() -> None:
    register_setting(
        key=ENABLED_KEY,
        scope="app",
        default=False,
        section="Watermarks",
        label="Use watermark recognition",
        help="Find Site watermarks in your files, and add each file to its Site.",
        # Summed from `weights.py`, so it cannot drift from what is fetched.
        disclosure=(
            "A watermark shows where a file came from, not who is in it. Sift doesn't include"
            " the watermark models, so click Download the models to download PP-OCRv4 mobile,"
            " published by Baidu as part of PaddleOCR, from Hugging Face. The download is"
            f" about {_DOWNLOAD}, and the models only recognize the Latin alphabet."
            " If the task runs as files are imported,"
            " turning this on also checks the files already in your library."
        ),
    )
    register_setting(
        key=DEVICE_KEY,
        scope="app",
        default=DEFAULT_DEVICE,
        default_since=DEFAULT_DEVICE_SINCE,
        section="Watermarks",
        label="Run watermark recognition on",
        choices=DEVICES,
        choice_labels=DEVICE_LABELS,
        choice_notes=DEVICE_NOTES,
        # Refused when picked, not inside a job; a validator would also rewrite the stored value.
        refuse=device_refusal(FEATURE),
        help=("Choose whether to use the GPU or the CPU. The GPU is up to 20% faster."),
        disclosure=DEVICE_DISCLOSURE,
    )
    register_offer(
        Offer(
            key="watermarks",
            feature="Watermarks",
            purpose="Uses watermark recognition to find out which Site a file came from.",
            namespace=NAMESPACE,
            weights=working_set(),
            switch=ENABLED_KEY,
            device_key=DEVICE_KEY,
        )
    )
