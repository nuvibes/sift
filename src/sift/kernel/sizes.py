# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

GIGABYTE = 1_000_000_000

_UNITS = ("B", "kB", "MB", "GB", "TB")
_WHOLE = Decimal(1)
_TENTH = Decimal("0.1")


def size_said(size: int) -> str:
    amount, step = float(max(0, size)), 0
    while amount >= 1000 and step < len(_UNITS) - 1:
        amount /= 1000
        step += 1
    places = _WHOLE if step == 0 or amount >= 10 else _TENTH
    return f"{Decimal(amount).quantize(places, ROUND_HALF_UP)} {_UNITS[step]}"


def megabytes(size: int | None) -> int | None:
    return None if size is None else (size + 500_000) // 1_000_000
