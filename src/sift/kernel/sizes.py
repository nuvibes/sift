# SPDX-License-Identifier: AGPL-3.0-or-later
"""A size in bytes, in the words the screen writes one in."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

_UNITS = ("B", "kB", "MB", "GB", "TB")
_WHOLE = Decimal(1)
_TENTH = Decimal("0.1")


def size_said(size: int) -> str:
    """5.9 MB, 23 GB: thousands, one decimal under ten, as `facts.ts` `size` says the same bytes.

    A half rounds up, as it does there; `round` would take it to the even figure.
    """
    amount, step = float(max(0, size)), 0
    while amount >= 1000 and step < len(_UNITS) - 1:
        amount /= 1000
        step += 1
    places = _WHOLE if step == 0 or amount >= 10 else _TENTH
    return f"{Decimal(amount).quantize(places, ROUND_HALF_UP)} {_UNITS[step]}"
