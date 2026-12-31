# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a run counts as it goes: its files of one kind, and the time of one stage."""

from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple


class Timed(NamedTuple):
    """What one job took: a worker's seconds, the frames it read, and of how many files."""

    seconds: float
    frames: float
    files: int


@dataclass
class FileCount:
    n: int = 0
    #: The frames read of them: one a picture (`frames_read`).
    frames: float = 0
    bytes: int = 0
    ms: float = 0.0

    @property
    def read(self) -> float:
        """Those frames, or a file each where nobody counted them."""
        return self.frames or self.n


@dataclass
class StageCount:
    n: int = 0
    ms: float = 0.0
