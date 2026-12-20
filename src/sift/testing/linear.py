# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whether reading a text takes time in step with its length, asked against one pass of the
pattern engine over the same text rather than against a clock: a busy machine slows both."""

from __future__ import annotations

import re
import time
from collections.abc import Callable

#: The most one-pass scans a read may cost: ten times what every redaction rule together takes,
#: and far below the thousands a pattern that backtracks over a long run costs.
LINEAR_PASSES = 1000

_ONE_PASS = re.compile(r"[a-z]")

#: The pass is timed over this much of the text and scaled to the whole: it costs the same per
#: character at any length.
_SAMPLE_CHARS = 64 * 1024


def _quickest(work: Callable[[str], object], text: str) -> float:
    """The quickest of three runs: a pause the machine took counts against none of them."""
    took = []
    for _ in range(3):
        began = time.perf_counter()
        work(text)
        took.append(time.perf_counter() - began)
    return min(took)


def passes_over(work: Callable[[str], object], text: str) -> float:
    """What `work(text)` costs, in one-pass scans of `text`."""
    sample = text[:_SAMPLE_CHARS]
    one_pass = _quickest(lambda each: _ONE_PASS.sub("", each), sample) * len(text) / len(sample)
    return _quickest(work, text) / one_pass
