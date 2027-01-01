# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class FolderFaces:
    looked_at: int = 0

    with_faces: int = 0

    piles: dict[str, int] = field(default_factory=dict)

    named: dict[str, int] = field(default_factory=dict)

    portraits: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class OddFilesOut:
    files: list[str] = field(default_factory=list)

    total: int = 0

    looked_at: int = 0

    leading: str | None = None

    portraits: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class FacesUnnamed:
    files: list[str] = field(default_factory=list)

    kept: list[dict[str, object]] = field(default_factory=list)
    starters: list[str] = field(default_factory=list)

    def keep(self, row: dict[str, object], asset_id: object, face: object) -> None:
        self.kept.append({**row, "asset": str(asset_id), "face": face})


@dataclass(frozen=True, slots=True)
class FolderStamp:
    tracks: int = 0
    looked_at: int = 0
    latest: int = 0

    def as_text(self) -> str:
        return f"{self.tracks}:{self.looked_at}:{self.latest}"
