# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
import time
from collections.abc import Callable

LINEAR_PASSES = 1000

_ONE_PASS = re.compile(r"[a-z]")

_SAMPLE_CHARS = 64 * 1024


def _quickest(work: Callable[[str], object], text: str) -> float:
    took = []
    for _ in range(3):
        began = time.perf_counter()
        work(text)
        took.append(time.perf_counter() - began)
    return min(took)


def passes_over(work: Callable[[str], object], text: str) -> float:
    sample = text[:_SAMPLE_CHARS]
    one_pass = _quickest(lambda each: _ONE_PASS.sub("", each), sample) * len(text) / len(sample)
    return _quickest(work, text) / one_pass
