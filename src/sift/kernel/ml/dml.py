# SPDX-License-Identifier: AGPL-3.0-or-later
"""The AMD runtime: a DirectML build of the model runtime, fetched on request and kept apart.

It is a whole second build of the runtime, at its own version, so it is never installed over the
one Sift carries. It is unpacked into a folder of its own beside the models and put first on the
import path only in a model process running for an AMD card (`session.load_runtime`); the server
never imports the runtime, and every other model process imports the build it always did. One
process imports one build: the first one in is the one it keeps.

DirectML is the AMD path with a Python package; its publisher keeps it for existing users. Each
session on it runs one input at a time, with no memory pattern (`runtime.Runner._open`), and the
model process answers one ask at a time, which is what DirectML asks of a caller.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from sift.kernel.config import Settings
from sift.kernel.fetch import Progress, SessionFactory
from sift.kernel.ml import accel
from sift.kernel.ml.accel import Wheel
from sift.kernel.ml.child import forget_devices

#: The runtime build, the interpreter, and the provider: every part is load-bearing.
PIN = "1.24.4-cp313-dml"

#: The one package: its runtime libraries and DirectML's own library travel inside it.
#: The digest and the size are the index's own; `install` refuses a package without them.
WHEELS: tuple[Wheel, ...] = (
    Wheel(
        "onnxruntime-directml",
        "1.24.4",
        "https://files.pythonhosted.org/packages/60/53/2bd2696fac19cf8ca55496a0bcfe431f3aff9579eabbb0e231dc238acf6f/onnxruntime_directml-1.24.4-cp313-cp313-win_amd64.whl",
        "2f1031cb2281e5b27cca9efe0b9399317c7286e4d226f7a79d4ab79bbd94d19e",
        25_112_253,
    ),
)

#: What a screen says comes down the wire before anybody agrees: about 25 MB.
ABOUT_BYTES = 25_100_000

#: The package and what it unpacks to, both on the disk while it unpacks.
PEAK_BYTES = ABOUT_BYTES + 80_000_000


def directory(settings: Settings) -> Path:
    """Where this exact build lives: once per device, beside the models and the NVIDIA one."""
    return settings.models_dir / accel.FOLDER / PIN


def installed(settings: Settings) -> bool:
    """Whether a complete installation is there; says nothing about whether the card works."""
    return (directory(settings) / "ready.json").is_file()


def pinned() -> bool:
    """Whether this version of Sift knows exactly what it would fetch."""
    return all(accel._pinned(wheel) for wheel in WHEELS)


def enable(settings: Settings) -> bool:
    """Put the installed build first, before the runtime is imported; False when there is none."""
    if not installed(settings):
        return False
    root = str(directory(settings))
    if root not in sys.path:
        sys.path.insert(0, root)
    # DirectML's own library sits beside the runtime's; found first there, not in the system's.
    beside = os.path.join(root, "onnxruntime", "capi")
    if accel._CAN_ADD_DLL_DIRECTORY and beside not in accel._dll_added:
        accel._dll_directories.append(os.add_dll_directory(beside))
        accel._dll_added.add(beside)
    return True


async def install(
    settings: Settings,
    *,
    progress: Progress | None = None,
    session_factory: SessionFactory | None = None,
) -> bool:
    """Fetch, check and unpack the build; True when done, False when stopped."""
    return await accel.install_set(
        directory(settings),
        WHEELS,
        pin=PIN,
        progress=progress,
        session_factory=session_factory,
    )


_PROOF = """
import json, os, sys
sys.path.insert(0, sys.argv[1])
os.add_dll_directory(os.path.join(sys.argv[1], "onnxruntime", "capi"))
import numpy, onnxruntime
from onnxruntime.datasets import get_example
options = onnxruntime.SessionOptions()
options.enable_mem_pattern = False
options.execution_mode = onnxruntime.ExecutionMode.ORT_SEQUENTIAL
session = onnxruntime.InferenceSession(
    get_example(sys.argv[2]), options,
    providers=[("DmlExecutionProvider", {"device_id": sys.argv[3]})],
)
if "DmlExecutionProvider" not in session.get_providers():
    raise SystemExit("the card was refused and the processor was used instead")
name = session.get_inputs()[0].name
session.run(None, {name: numpy.ones((3, 2), dtype=numpy.float32)})
print(json.dumps({"ok": True, "version": onnxruntime.__version__}))
"""


async def works(settings: Settings, device_id: int | None) -> str | None:
    """Prove the card runs a model, in a process of its own; None when it does, else a reason."""
    if not await asyncio.to_thread(installed, settings):
        return "GPU support isn't downloaded."
    if device_id is None:
        return (
            "Sift can't find a separate AMD GPU, one not built into the CPU, on the computer "
            "running Sift."
        )
    argv = [
        sys.executable,
        "-I",
        "-c",
        _PROOF,
        str(directory(settings)),
        accel._PROOF_MODEL,
        str(device_id),
    ]
    return await accel.prove(argv, pin=PIN)


def remove(settings: Settings) -> None:
    """Throw the build away; Sift made it and can fetch it again."""
    import shutil

    root = directory(settings)
    shutil.rmtree(root, ignore_errors=True)  # nosemgrep: sift-no-file-removal-outside-delete-trash
    forget_devices()
