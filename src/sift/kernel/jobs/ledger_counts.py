# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a run counts as it goes: its files of one kind, and the time of one stage."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class FileCount:
    n: int = 0
    bytes: int = 0
    ms: float = 0.0


@dataclass
class StageCount:
    n: int = 0
    ms: float = 0.0
