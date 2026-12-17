# SPDX-License-Identifier: AGPL-3.0-or-later
"""The one import site of the inference runtime and of the vocabulary, used only in the model
process.

The server never imports this module, so a native library that crashes as it loads takes a child
with it and never the server.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sift.kernel.config import Settings
from sift.kernel.ml import accel, dml


def load_runtime(settings: Settings, device: str = "cpu") -> Any:
    """The runtime, with a card's build put in front first: the first one in wins for the life
    of the process. An AMD card takes the DirectML build and nothing else does; Automatic takes
    the NVIDIA build where it is installed, else the DirectML one where that is."""
    if device == "amd" or (device == "auto" and not accel.installed(settings)):
        dml.enable(settings)
    else:
        accel.enable(settings)
    import onnxruntime

    return onnxruntime


def load_vocabulary(path: Path) -> Any:
    """A sentencepiece vocabulary, read from its file."""
    import sentencepiece

    return sentencepiece.SentencePieceProcessor(model_file=str(path))


#: The DirectML build's backend, named where its build is not the one imported here.
_DML = "DmlExecutionProvider"


def providers(settings: Settings) -> tuple[str, ...]:
    """Which backends the runtime offers in this process, and DirectML where its build is
    installed: one process imports one build, so that one is known by its marker and proved
    when a model opens on it (a refusal there is a sentence, never a wrong answer)."""
    found = tuple(load_runtime(settings).get_available_providers())
    if _DML not in found and dml.installed(settings):
        return (_DML, *found)
    return found
