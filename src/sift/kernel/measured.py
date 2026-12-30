# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the benchmark measured for the numbers a person can leave on Automatic.

Installed for the whole process, as the storage lanes are: the benchmark's slice is the one writer,
and whatever resolves a setting on Automatic reads it here."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

_NUMBERS: dict[str, int] = {}


@dataclass(frozen=True, slots=True)
class Automatic:
    """What Automatic stands for now, for one setting, as the settings screen says it."""

    number: int
    highest: int | None = None
    """The largest of several, where each network share has its own; None where there is one."""
    measured: bool = False
    """Whether the benchmark measured it, rather than Sift estimating it from the hardware."""


def install(numbers: Mapping[str, int]) -> bool:
    """Put `numbers`, by setting key, in place of what was there. True when anything moved."""
    fresh = {key: number for key, number in numbers.items() if number > 0}
    if fresh == _NUMBERS:
        return False
    _NUMBERS.clear()
    _NUMBERS.update(fresh)
    return True


def number(key: str) -> int | None:
    """The number measured for `key`, or None where no benchmark measured it."""
    return _NUMBERS.get(key)
