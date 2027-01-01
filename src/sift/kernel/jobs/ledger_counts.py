# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple


class Timed(NamedTuple):
    seconds: float
    frames: float
    files: int


@dataclass
class FileCount:
    n: int = 0
    frames: float = 0
    bytes: int = 0
    ms: float = 0.0

    @property
    def read(self) -> float:
        return self.frames or self.n


@dataclass
class StageCount:
    n: int = 0
    ms: float = 0.0
