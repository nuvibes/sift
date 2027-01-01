# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import numpy as np

ALPHABET = (
    "0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_`abcdefghijklmnopqrstuvwxyz{|}~"
    "!\"#$%&'()*+,-./ "
)

SYMBOLS = ("", *ALPHABET, " ")


def decode(answer: np.ndarray) -> list[tuple[str, float]]:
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
