# SPDX-License-Identifier: AGPL-3.0-or-later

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

PIN = "1.24.4-cp313-dml"

WHEELS: tuple[Wheel, ...] = (
    Wheel(
        "onnxruntime-directml",
        "1.24.4",
        "https://files.pythonhosted.org/packages/60/53/2bd2696fac19cf8ca55496a0bcfe431f3aff9579eabbb0e231dc238acf6f/onnxruntime_directml-1.24.4-cp313-cp313-win_amd64.whl",
        "2f1031cb2281e5b27cca9efe0b9399317c7286e4d226f7a79d4ab79bbd94d19e",
        25_112_253,
    ),
)

ABOUT_BYTES = 25_100_000

PEAK_BYTES = ABOUT_BYTES + 80_000_000


def directory(settings: Settings) -> Path:
    return settings.models_dir / accel.FOLDER / PIN


def installed(settings: Settings) -> bool:
    return (directory(settings) / "ready.json").is_file()


def pinned() -> bool:
    return all(accel._pinned(wheel) for wheel in WHEELS)


def enable(settings: Settings) -> bool:
    if not installed(settings):
        return False
    root = str(directory(settings))
    if root not in sys.path:
        sys.path.insert(0, root)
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
    if not await asyncio.to_thread(installed, settings):
        return "You haven't downloaded GPU support yet."
    if device_id is None:
        return "Sift can't find a dedicated AMD GPU on the computer running Sift."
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
    import shutil

    root = directory(settings)
    shutil.rmtree(root, ignore_errors=True)  # nosemgrep: sift-no-file-removal-outside-delete-trash
    forget_devices()
