# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

_NUMBERS: dict[str, int] = {}


@dataclass(frozen=True, slots=True)
class Automatic:
    number: int
    highest: int | None = None
    measured: bool = False


def install(numbers: Mapping[str, int]) -> bool:
    fresh = {key: number for key, number in numbers.items() if number > 0}
    if fresh == _NUMBERS:
        return False
    _NUMBERS.clear()
    _NUMBERS.update(fresh)
    return True


def number(key: str) -> int | None:
    return _NUMBERS.get(key)
