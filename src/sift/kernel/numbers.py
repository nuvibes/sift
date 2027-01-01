# SPDX-License-Identifier: AGPL-3.0-or-later
# quirk: Python's isdigit() says yes to characters int() refuses, such as superscript digits

from __future__ import annotations


def as_int(raw: str | None) -> int | None:
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def as_float(raw: str | None) -> float | None:
    if raw is None:
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if value != value or value in (float("inf"), float("-inf")):
        return None
    return value


__all__ = ["as_float", "as_int"]
