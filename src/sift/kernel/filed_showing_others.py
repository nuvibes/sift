# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FiledShowingOthers:
    asset_id: str
    person_id: str
    waits: bool


@dataclass(frozen=True, slots=True)
class FilesAnswered:
    changed: int
    decision_id: str = ""
    running: bool = False
