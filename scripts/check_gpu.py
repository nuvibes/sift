#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Prove an AMD GPU runs Sift's models, as fast as it says and with the processor's answers.

Run it with the installer's own interpreter on the machine with the card, after the models and
the GPU support are installed (the one press on Browse, or Settings > Performance):

    "<Sift's folder>\\python.exe" -I check_gpu.py [--data <Sift's data folder>] [--items 20]
                                                  [--adapter N]

It needs nothing but Sift's runtime and the models. It lists the adapters in DXGI's order (the
order DirectML numbers them in) and says which one Sift picks; `--adapter N` checks adapter N
instead, so a PC whose only AMD GPU is built into the processor, which Sift never picks by
itself, can still be measured. It then runs every installed model of the three features twice,
each in a process of its own: on the CPU with the runtime Sift ships, and on the GPU with the
DirectML build, exactly as Sift loads them (the recognizer and the reader read eight at a time).
For each it prints the time per item on each, and whether the GPU's numbers agree with the CPU's
within the bar below. Exit code 0 when every model agrees.

The bars, and why: a library is described partly on one device and partly on the other (a card
that fails leaves the rest to the CPU), so the two must not disagree where Sift compares them.

- Faces: a face's numbers agree to a cosine of 0.9999 or closer. Two descriptions that close move
  any similarity Sift computes by at most 0.014, under a third of the 0.05 between its face
  confidence bands (0.45, 0.55, 0.60), so no face changes band by where it was measured.
- Meaning (Smart Search): a cosine of 0.9995 or closer, which moves a similarity by at most 0.032
  and keeps a file's place in a ranking to within its neighbours' spacing on a typical page.
- Watermarks: the finder's map within 0.001 of the CPU's at every point, and the reader's letters
  the same at 99.9% of positions or more.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np

#: Each model the press installs: its feature's corner, the shape it is handed, and its bar.
#: The first size is how many items one run reads.
MODELS: dict[str, tuple[str, tuple[int, ...], str]] = {
    "accurate.detector": ("faces", (1, 3, 640, 640), "map"),
    "accurate.recognizer": ("faces", (8, 3, 112, 112), "faces"),
    "standard.pictures": ("semantic", (1, 3, 224, 224), "meaning"),
    "standard.words": ("semantic", (1, 64), "meaning"),
    "finder": ("watermarks", (1, 3, 640, 640), "map"),
    "reader": ("watermarks", (8, 3, 48, 320), "letters"),
}

BARS = {"faces": 0.9999, "meaning": 0.9995, "map": 0.001, "letters": 0.999}


def _settings(data: str | None) -> Any:
    from sift.kernel.config import Settings

    return Settings(data_dir=Path(data)) if data else Settings()


def _catalog() -> dict[str, Any]:
    from sift.slices.faces.weights import CATALOG as FACES
    from sift.slices.semantic.weights import CATALOG as MEANING
    from sift.slices.watermarks.weights import CATALOG as MARKS

    return {**FACES, **MEANING, **MARKS}


def _plain(error: BaseException) -> str:
    """A runtime's failure as one short line a console can show: its own message is pages of
    diagnostics, sometimes in characters the console cannot print."""
    first = next((line for line in str(error).splitlines() if line.strip()), type(error).__name__)
    text = first.encode("ascii", "replace").decode("ascii")
    return text if len(text) <= 200 else text[:197] + "..."


def _adapter(index: int | None) -> Any:
    from sift.kernel import hardware

    adapters = hardware.windows_adapters()
    if index is None:
        return hardware.dml_choice(adapters)
    return next((one for one in adapters if one.index == index), None)


def child(device: str, data: str | None, items: int, out: Path, adapter: int | None) -> int:
    """Run every installed model on one device and keep the outputs and the times."""
    from sift.kernel import hardware
    from sift.kernel.ml import runtime, session
    from sift.kernel.ml.weights import WeightStore

    runtime.loader = session
    settings = _settings(data)
    chosen = _adapter(adapter)
    report = hardware.HardwareReport(
        cpu_count=os.cpu_count() or 1, total_ram_bytes=None, worker_concurrency=1, cuda=False,
        rocm=False, transcode_encoders=(), warnings=(),
        dml_device=None if chosen is None else chosen.index,
        dml_card=None if chosen is None else chosen.name,
    )  # fmt: skip
    catalog = _catalog()
    found: dict[str, Any] = {}
    arrays: dict[str, np.ndarray] = {}
    for weight_id, (namespace, shape, _bar) in MODELS.items():
        store = WeightStore(settings, namespace)
        weight = catalog[weight_id]
        if not store.installed(weight):
            continue
        try:
            runner = runtime.Runner(store, report, device=device, feature=weight_id)
            loaded = runner.load(weight)
            declared = loaded.session.get_inputs()[0]
            # The model's own fixed sizes win; a size it leaves open takes the one above.
            sized = tuple(
                size if isinstance(size, int) and size > 0 else (shape[i] if i < len(shape) else 1)
                for i, size in enumerate(declared.shape)
            )
            generator = np.random.default_rng(7)
            if "int64" in declared.type:
                blob = generator.integers(1, 1000, size=sized, dtype=np.int64)
            else:
                blob = generator.standard_normal(sized).astype(np.float32)
            runner.run(loaded, blob)  # the first run compiles; not timed
            started = time.perf_counter()
            for _ in range(items):
                outputs = runner.run(loaded, blob)
            seconds = (time.perf_counter() - started) / items / sized[0]
        except Exception as error:  # said in words, and the next model is tried
            found[weight_id] = {"failed": _plain(error)}
            continue
        found[weight_id] = {
            "seconds": seconds,
            "opened_on": loaded.session.get_providers()[0],
            "version": session.load_runtime(settings, device).__version__,
        }
        for index, one in enumerate(outputs):
            arrays[f"{weight_id}|{index}"] = np.asarray(one)
    save: Any = np.savez
    save(out, **arrays)
    out.with_suffix(".json").write_text(json.dumps(found), encoding="utf-8", newline="\n")
    return 0


def _agree(bar: str, cpu: np.ndarray, gpu: np.ndarray) -> tuple[bool, str]:
    if bar in ("faces", "meaning"):
        a = cpu.reshape(cpu.shape[0], -1).astype(np.float64)
        b = gpu.reshape(gpu.shape[0], -1).astype(np.float64)
        cos = (a * b).sum(1) / (np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1) + 1e-12)
        worst = float(cos.min())
        return worst >= BARS[bar], f"lowest cosine {worst:.6f} (bar {BARS[bar]})"
    if bar == "letters":
        same = float((cpu.argmax(-1) == gpu.argmax(-1)).mean())
        return same >= BARS[bar], f"same letter at {same:.4%} of positions (bar 99.9%)"
    gap = float(np.abs(cpu.astype(np.float64) - gpu.astype(np.float64)).max())
    return gap <= BARS[bar], f"largest difference {gap:.6f} (bar {BARS[bar]})"


def _run(device: str, args: argparse.Namespace, folder: str) -> tuple[dict[str, Any], Any]:
    """One device's pass, in a process of its own; its own output is kept, never printed."""
    out = Path(folder) / f"{device}.npz"
    argv = [sys.executable, "-I", __file__, "--items", str(args.items)]
    argv += ["--data", args.data] if args.data else []
    argv += ["--adapter", str(args.adapter)] if args.adapter is not None else []
    finished = subprocess.run(
        [*argv, "--child", device, str(out)], capture_output=True, timeout=1800, check=False
    )
    if finished.returncode != 0 or not out.with_suffix(".json").exists():
        said = finished.stderr.decode("utf-8", "replace").strip().splitlines() or ["no message"]
        raise SystemExit(f"The {device} pass stopped: {_plain(RuntimeError(said[-1]))}")
    return json.loads(out.with_suffix(".json").read_text(encoding="utf-8")), dict(np.load(out))


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--data", help="Sift's data folder, where the models are kept")
    parser.add_argument("--items", type=int, default=20)
    parser.add_argument("--adapter", type=int, help="DXGI's number of the adapter to check")
    parser.add_argument("--child", nargs=2, metavar=("DEVICE", "OUT"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.child:
        return child(args.child[0], args.data, args.items, Path(args.child[1]), args.adapter)

    from sift.kernel import hardware
    from sift.kernel.ml import dml

    print("Adapters, in DXGI's order (DirectML's device numbers):")
    for one in hardware.windows_adapters():
        kind = {True: "built in", False: "a card of its own", None: "not known"}[one.integrated]
        kind = "software, never used" if one.software else kind
        print(f"  {one.index}: {one.name}, {one.dedicated_bytes / 2**30:.1f} GB, {kind}")
    chosen = _adapter(args.adapter)
    if args.adapter is None:
        print(f"Sift picks: {chosen.name if chosen else 'no AMD card of its own'}")
    else:
        print(f"Checking adapter {args.adapter}: {chosen.name if chosen else 'there is none'}")
    settings = _settings(args.data)
    if chosen is None or not dml.installed(settings):
        print(f"No adapter to check, or no DirectML build in {dml.directory(settings)}.")
        return 2

    with tempfile.TemporaryDirectory() as folder:
        cpu_times, cpu_out = _run("cpu", args, folder)
        gpu_times, gpu_out = _run("amd", args, folder)

    failed = 0
    for weight_id, (_namespace, _shape, bar) in MODELS.items():
        cpu, gpu = cpu_times.get(weight_id), gpu_times.get(weight_id)
        if cpu is None:
            print(f"{weight_id}: not installed, skipped")
            continue
        if "failed" in cpu or gpu is None or "failed" in gpu:
            failed += 1
            where = "the CPU" if "failed" in cpu else "the GPU"
            why = (cpu if "failed" in cpu else gpu or {}).get("failed", "no answer")
            print(f"{weight_id}: FAILED on {where}: {why}")
            continue
        line = (
            f"{weight_id}: CPU {cpu['seconds'] * 1000:.1f} ms, GPU {gpu['seconds'] * 1000:.1f} ms "
            f"per item (opened on {gpu['opened_on']}, runtime {gpu['version']})"
        )
        for key in sorted(one for one in cpu_out if one.startswith(f"{weight_id}|")):
            if bar == "meaning" and not key.endswith("|1"):
                continue  # Smart Search reads the pooled output only
            ok, said = _agree(bar, cpu_out[key], gpu_out[key])
            failed += not ok
            line += f"\n    output {key.split('|')[1]}: {'agrees' if ok else 'DISAGREES'}, {said}"
        print(line)
    print("Every model agrees." if not failed else f"{failed} check(s) failed.")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
