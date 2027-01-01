# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import numpy as np

from sift.kernel.ml.shared import SharedArray, share
from sift.kernel.ml.steps import Infer


def where(picture: Any, params: Mapping[str, Any], infer: Infer) -> dict[str, Any]:
    if isinstance(picture, Path):
        seen: Any = picture.read_bytes().decode()
    elif isinstance(picture, np.ndarray):
        seen = picture
    else:
        seen = None
    return {"pid": os.getpid(), "seen": seen, "params": dict(params)}


def doubled(picture: Any, params: Mapping[str, Any], infer: Infer) -> dict[str, Any]:
    blob = np.asarray(picture, dtype=np.float32) * 2
    (out, *_) = infer(params["weight"], blob)
    return {"out": out, "pid": os.getpid()}


def asleep(picture: Any, params: Mapping[str, Any], infer: Infer) -> dict[str, Any]:
    time.sleep(float(params["seconds"]))
    return {"pid": os.getpid()}


def refuses(picture: Any, params: Mapping[str, Any], infer: Infer) -> dict[str, Any]:
    raise ValueError("not this one")


def dies_once(picture: Any, params: Mapping[str, Any], infer: Infer) -> dict[str, Any]:
    mark = Path(str(params["mark"]))
    if not mark.exists():
        mark.write_text("died")
        os._exit(7)
    return {"pid": os.getpid()}


def always_dies(picture: Any, params: Mapping[str, Any], infer: Infer) -> dict[str, Any]:
    os._exit(9)


def answers_nonsense(picture: Any, params: Mapping[str, Any], infer: Infer) -> Any:
    return [1, 2]


def keeps_the_view(picture: Any, params: Mapping[str, Any], infer: Infer) -> dict[str, Any]:
    return {"picture": picture[:1]}


not_a_function = 3


def shares(picture: Any, params: Mapping[str, Any], infer: Infer) -> dict[str, Any]:
    return {"blob": share(np.asarray(picture, dtype=np.float32) * 2), "pid": os.getpid()}


def sums(picture: Any, params: Mapping[str, Any], infer: Infer) -> dict[str, Any]:
    seen = 0.0 if picture is None else float(np.asarray(picture).sum())
    return {"blob": float(np.asarray(params["blob"]).sum()), "picture": seen}


def shares_then_fails(picture: Any, params: Mapping[str, Any], infer: Infer) -> dict[str, Any]:
    name = share(np.ones(4)).name
    Path(str(params["mark"])).write_text(name)
    if params["how"] == "die":
        os._exit(5)
    if params["how"] == "sleep":
        time.sleep(30)
    raise ValueError("after sharing")


def shares_a_name_that_is_gone(picture: Any, params: Mapping[str, Any], infer: Infer) -> Any:
    return {"blob": SharedArray("sift-no-such-block", "<f4", (2,))}
