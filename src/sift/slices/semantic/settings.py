# SPDX-License-Identifier: AGPL-3.0-or-later
"""The switches, declared once at import; install-wide, and nothing runs until the first is on."""

from __future__ import annotations

from sift.kernel.ml.offers import Offer, register_offer
from sift.kernel.ml.runtime import (
    DEFAULT_DEVICE,
    DEFAULT_DEVICE_SINCE,
    DEVICE_DISCLOSURE,
    DEVICE_HELP,
    DEVICE_LABELS,
    DEVICE_NOTES,
    DEVICES,
    device_refusal,
)
from sift.kernel.settings_registry import register_setting, remove_setting
from sift.slices.semantic.embed import FEATURE
from sift.slices.semantic.weights import NAMESPACE, STANDARD, working_set

ENABLED_KEY = "semantic.enabled"

#: Retired into the task's When; without the check every import would queue a no-op job.
DESCRIBE_ON_IMPORT_KEY = "semantic.describe_on_import"
#: Removed: there is one set of models now, and a library's descriptions say which set it is on.
MODEL_KEY = "semantic.model"
DEVICE_KEY = "semantic.device"


def describes_together(*, workers: int, faces_together: int, faces_running: bool) -> int:
    """How many files may be described together: what recognition's share leaves, at least one."""
    if not faces_running:
        return max(1, workers)
    return max(1, workers - faces_together)


def register() -> None:
    register_setting(
        key=ENABLED_KEY,
        scope="app",
        default=False,
        section="Smart Search",
        label="Use Smart Search",
        help=(
            "Find files using natural language descriptions, such as a beach at sunset, and"
            " find similar files."
        ),
        # Names the download size, short: the breakdown and licence belong on the Smart Search pane.
        disclosure=(
            "Smart Search uses an AI model that runs on the computer running Sift, and Sift"
            " doesn't include the model. Click Download the models to download SigLIP 2"
            " (base, patch16-224) from the onnx-community repository on Hugging Face. The"
            " download is about 755 MB."
            " If the task runs as files are imported,"
            " turning this on also processes the files already in your library."
        ),
        # Off until somebody says yes on the Smart Search pane; there is no first-run question.
    )
    remove_setting(
        MODEL_KEY,
        label="Smart Search models",
        why=(
            "One set of models runs on every device now. Compact found the right answer less "
            "often, and Full gives the same answers as the one set."
        ),
    )
    register_setting(
        key=DEVICE_KEY,
        scope="app",
        default=DEFAULT_DEVICE,
        default_since=DEFAULT_DEVICE_SINCE,
        section="Smart Search",
        label="Run Smart Search on",
        choices=DEVICES,
        choice_labels=DEVICE_LABELS,
        choice_notes=DEVICE_NOTES,
        # Refused here, not hours later in the job: a validator would rewrite the stored value.
        refuse=device_refusal(FEATURE),
        help=DEVICE_HELP,
        disclosure=DEVICE_DISCLOSURE,
    )
    register_offer(
        Offer(
            key="semantic",
            feature="Smart Search",
            purpose="Find files using natural language descriptions, and find similar files.",
            namespace=NAMESPACE,
            weights=working_set(STANDARD),
            switch=ENABLED_KEY,
            device_key=DEVICE_KEY,
        )
    )
