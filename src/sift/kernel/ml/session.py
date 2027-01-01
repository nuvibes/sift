# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pathlib import Path
from typing import Any

from sift.kernel.config import Settings
from sift.kernel.ml import accel, dml


def load_runtime(settings: Settings, device: str = "cpu") -> Any:
    if device == "amd" or (device == "auto" and not accel.installed(settings)):
        dml.enable(settings)
    else:
        accel.enable(settings)
    import onnxruntime

    return onnxruntime


def load_vocabulary(path: Path) -> Any:
    import sentencepiece

    return sentencepiece.SentencePieceProcessor(model_file=str(path))


_DML = "DmlExecutionProvider"


def providers(settings: Settings) -> tuple[str, ...]:
    found = tuple(load_runtime(settings).get_available_providers())
    if _DML not in found and dml.installed(settings):
        return (_DML, *found)
    return found
