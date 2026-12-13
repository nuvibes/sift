# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the text reader's answer says: its alphabet, and each strip's line with its confidence."""

from __future__ import annotations

import numpy as np

#: The publisher's order (`0` to `~`, then `!`); sorting it makes the reader return nonsense.
ALPHABET = (
    "0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_`abcdefghijklmnopqrstuvwxyz{|}~"
    "!\"#$%&'()*+,-./ "
)

#: Position zero is the decoder's separator; the last output is a space, as the publisher's.
SYMBOLS = ("", *ALPHABET, " ")


def decode(answer: np.ndarray) -> list[tuple[str, float]]:
    """What the reader said per strip, with its confidence; repeats collapse before gaps drop."""
    lines = []
    for row in answer:
        best = row.argmax(1)
        strength = row.max(1)
        symbols: list[str] = []
        sureness: list[float] = []
        previous = -1
        for at, score in zip(best.tolist(), strength.tolist(), strict=True):
            if at != 0 and at != previous:
                symbols.append(SYMBOLS[at])
                sureness.append(float(score))
            previous = at
        lines.append(("".join(symbols), float(np.mean(sureness)) if sureness else 0.0))
    return lines
