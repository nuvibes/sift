# SPDX-License-Identifier: AGPL-3.0-or-later
"""The other end of `ChildRunner`'s pipe: the in-process runtime, in a process of its own.

Started as `python -m sift.kernel.ml.worker` by `ChildRunner`, or with `--steps` by the pool of
preparation steps (`ml.steps`), which has no model. It reads one frame saying what it is for,
then answers until its input ends, which is what happens the moment the parent lets go of it,
so a worker never outlives the backend.

Its standard output is the pipe and carries frames alone (a stray print would be read as a
frame's length), so `main` sends everything else to standard error, which the backend relays
into its own log, and logging is configured as the backend's is.

A device that dies underneath a session ends this process, deliberately: the parent is what
restarts it, and a fresh process is the only thing that gets a fresh context.
"""

from __future__ import annotations

# First: a crash as the runtime loads then leaves every thread's stack in the backend's log.
from sift.kernel import crash_record  # noqa: F401

# isort: split

import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sift.kernel.config import Settings
from sift.kernel.log import configure_logging
from sift.kernel.ml import runtime, session, shared, steps
from sift.kernel.ml.child import DEVICES_FLAG, receive, send
from sift.kernel.ml.runtime import DeviceUnavailable, Loaded, OutOfMemory, Runner
from sift.kernel.ml.shared import SharedArray, SharedBlock
from sift.kernel.ml.weights import WeightError, WeightStore

#: The exit code that says the device was lost, so a log reader can tell it from a crash.
DEVICE_LOST = 3


def configure_from(hello: dict[str, Any]) -> None:
    """The logging pipeline, as the parent has it. No file: the parent's rotating log is the
    parent's, and two processes rotating one file is how lines go missing."""
    configure_logging(
        str(hello.get("log_level", "INFO")),
        redact_personal=bool(hello.get("redact_personal", True)),
        warn_unredacted=False,
    )


def _answer(
    frame: dict[str, Any], runner: Runner, loaded: dict[str, Loaded], settings: Settings
) -> dict[str, Any]:
    op = frame.get("op")
    if op == "load":
        one = runner.load(frame["weight"])
        loaded[one.weight.id] = one
        return {"inputs": list(one.inputs), "outputs": list(one.outputs), "device": one.device}
    if op == "run":
        handle = loaded[str(frame["weight_id"])]
        blob = frame["blob"]
        if isinstance(blob, SharedArray):
            with SharedBlock.open(blob) as block:
                found = runner.run(handle, block.array, outputs=frame.get("outputs"))
        else:
            found = runner.run(handle, blob, outputs=frame.get("outputs"))
        if frame.get("share"):
            return {"outputs": [shared.share(one) for one in found]}
        return {"outputs": found}
    if op == "encode":
        ids, end = runner.encode(frame["weight"], str(frame["text"]))
        return {"ids": ids, "eos": end}
    if op == "step":

        def infer(weight: Any, blob: Any, outputs: Any = None) -> Any:
            return runner.run(runner.load(weight), blob, outputs=outputs)

        return steps.perform(frame, infer, passes=(WeightError, DeviceUnavailable, OutOfMemory))
    if op == "devices":
        return {"devices": list(session.providers(settings))}
    if op == "unload":
        runner.unload()
        loaded.clear()
        return {"ok": True}
    return {"error": f"unknown request {op!r}", "kind": "other"}


def serve(
    stdin: Any, stdout: Any, *, configure: Callable[[dict[str, Any]], None] = configure_from
) -> int:
    """Answer frames until the input ends. Returns the exit code."""
    hello = receive(stdin)
    if hello is None or hello.get("op") != "hello":
        return 2
    configure(hello)
    settings = Settings(data_dir=Path(hello["data_dir"]), cache_dir=Path(hello["cache_dir"]))
    runner = Runner(
        WeightStore(settings, str(hello["namespace"])),
        hello["hardware"],
        device=str(hello["device"]),
        feature=str(hello["feature"]),
    )
    loaded: dict[str, Loaded] = {}
    # Its own id: a launcher between it and the backend would otherwise be the one named.
    send(stdout, {"ok": True, "pid": os.getpid()})
    while True:
        frame = receive(stdin)
        if frame is None:
            return 0
        if frame.get("op") == "let_go":
            steps.let_go(frame)
            continue
        try:
            send(stdout, _answer(frame, runner, loaded, settings))
        except WeightError as error:
            send(stdout, {"error": str(error), "kind": "weight"})
        except DeviceUnavailable as error:
            send(stdout, {"error": str(error), "kind": "device"})
            return DEVICE_LOST
        except OutOfMemory as error:
            # The process and its card go on; the asker reads the rows again fewer at a time.
            send(stdout, {"error": str(error), "kind": "memory"})
        except Exception as error:
            send(stdout, {"error": f"{type(error).__name__}: {error}", "kind": "other"})


def serve_steps(
    stdin: Any, stdout: Any, *, configure: Callable[[dict[str, Any]], None] = configure_from
) -> int:
    """Answer preparation steps, with no model, until the input ends. Returns the exit code."""
    hello = receive(stdin)
    if hello is None or hello.get("op") != "hello":
        return 2
    configure(hello)
    steps.warm(hello.get("warm"))
    # Its own id: a launcher between it and the backend would otherwise be the one named.
    send(stdout, {"ok": True, "pid": os.getpid()})
    while True:
        frame = receive(stdin)
        if frame is None:
            return 0
        if frame.get("op") == "let_go":
            steps.let_go(frame)
            continue
        if frame.get("op") != "step":
            send(stdout, {"error": f"unknown request {frame.get('op')!r}", "kind": "other"})
            continue
        send(stdout, steps.perform(frame, None))


def answer_devices(stdout: Any, settings: Settings) -> int:
    """The device question alone, for a child started to answer it and exit."""
    try:
        found = session.providers(settings)
    except Exception as error:
        send(stdout, {"error": f"{type(error).__name__}: {error}"})
        return 1
    send(stdout, {"devices": list(found)})
    return 0


def main(argv: list[str] | None = None) -> int:
    frames = sys.stdout.buffer
    # From here on, whatever anything prints goes to standard error. See the module head.
    sys.stdout = sys.stderr
    runtime.loader = session
    args = sys.argv[1:] if argv is None else argv
    if args[:1] == [steps.STEPS_FLAG]:
        return serve_steps(sys.stdin.buffer, frames)
    if args[:1] == [DEVICES_FLAG]:
        return answer_devices(frames, Settings(data_dir=Path(args[1]), cache_dir=Path(args[2])))
    return serve(sys.stdin.buffer, frames)


if __name__ == "__main__":
    raise SystemExit(main())
